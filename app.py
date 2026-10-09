"""Run the analytical dashboard: python3 app.py (Python 3.10+, no packages)."""
import argparse
import bisect
import csv
import io
import json
import mimetypes
import math
import hashlib
from threading import RLock
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from src.episodes import build_episodes, split_intervals
from src.events import counts, data_gaps
from src.prepare import MOSCOW, load_project, load_csv
from src.parser import write_records_csv
from src.ai import AIError, connection_status, load_config, rule_report
from src.facts import extract, RULES_VERSION
from src.reconstruction import build_reconstruction
from src.ai_jobs import AIJobs

ROOT = Path(__file__).resolve().parent


def public_row(row):
    return {key: value for key, value in row.items() if key not in {'raw', 'evidence'}}


class Dashboard:
    def __init__(self, root=ROOT):
        self.root = Path(root)
        self.csv_lock = RLock()
        self.rule_reports = {}
        datasets, self.diagnostics = load_project(root)
        self.datasets = {dataset["id"]: dataset for dataset in datasets}
        for dataset in datasets:
            dataset["times"] = [row["t"] for row in dataset["rows"]]
            dataset["episodes"] = build_episodes(dataset["rows"])
            dataset["gaps"] = data_gaps(dataset["rows"])
            dataset['rules'] = extract(self.evidence_rows(dataset))
        self.ai_config = load_config(self.root if (self.root / 'config/ai.json').exists() else ROOT)
        signatures = {d['id']: self.signature(d) for d in datasets}
        self.ai = AIJobs(self.root, self.ai_config, self.prepare_ai_csv, signatures)
        for dataset in datasets:
            if dataset['format'] == 'CSV':
                self.ai.start_batch(dataset['id'], split_intervals(dataset['rows'], dataset['times'][0], dataset['times'][-1]))

    def signature(self, dataset):
        return hashlib.sha256((RULES_VERSION + json.dumps([(name, (self.root / 'data/raw' / name).stat().st_size, (self.root / 'data/raw' / name).stat().st_mtime_ns) for name in dataset['sources']])).encode()).hexdigest()

    def evidence_rows(self, dataset, start=None, end=None):
        rows = dataset['rows']
        if start is not None:
            times = dataset['times']
            rows = rows[bisect.bisect_left(times, start):bisect.bisect_right(times, end)]
        return [{**r.get('evidence', {}), 'source_row_id': r['id'], '_t': r['t'], 'event_type': r['event']} for r in rows]

    def catalog(self):
        return {"datasets": [{"id": d["id"], "format": d["format"], "display_name": d.get("display_name", ""), "sources": d["sources"], "loco": sorted({r["loco"] for r in d["rows"]}),
                              "start": d["times"][0], "end": d["times"][-1], "records": len(d["rows"]), "counts": counts(d["rows"]), "episodes": len(d["episodes"])} for d in self.datasets.values()],
                "diagnostics": self.diagnostics, "timezone": "Europe/Moscow"}

    def selected(self, params):
        dataset = self.datasets[params["trip"][0]]
        start = float(params.get("start", [dataset["times"][0]])[0])
        end = float(params.get("end", [dataset["times"][-1]])[0])
        if not math.isfinite(start) or not math.isfinite(end) or start > end:
            raise ValueError("Начало диапазона должно быть раньше окончания")
        types = set(params.get("types", ["Brake,Warn,OverSpeed,Gap"])[0].split(","))
        return dataset, start, end, types

    def analysis_episodes(self, d, start, end, types, params):
        if params.get('view', ['events'])[0] == 'intervals':
            return split_intervals(d['rows'], start, end, float(params.get('segment_seconds', ['1800'])[0]))
        return [e for e in d['episodes'] if e['type'] in types and e['end'] >= start and e['start'] <= end]

    def overview(self, params):
        d, start, end, types = self.selected(params)
        lo, hi = bisect.bisect_left(d["times"], start), bisect.bisect_right(d["times"], end)
        rows = d["rows"][lo:hi]
        episodes = self.analysis_episodes(d, start, end, types, params)
        episodes = [{**e, 'status': 'rules_ready' if self.ai.get(d['id'], e['id'])['status'] == 'pending' else self.ai.get(d['id'], e['id'])['status']} for e in episodes]
        return {"episodes": episodes, "counts": counts(rows), "records": len(rows),
                "gaps": [g for g in d["gaps"] if g["end"] >= start and g["start"] <= end] if "Gap" in types else [], "start": start, "end": end,
                'marks': [e for e in d['episodes'] if e['type'] in types and e['end'] >= start and e['start'] <= end],
                'analysis': {'processed_rows': d['rules']['meta']['processed_rows'], 'total_rows': len(d['rows']), 'facts': len(d['rules']['facts']),
                             'rules_version': RULES_VERSION, 'batch': self.ai.batch_status(d['id'], episodes)}}

    def window(self, params):
        d, start, end, _ = self.selected(params)
        lo, hi = bisect.bisect_left(d["times"], start), bisect.bisect_right(d["times"], end)
        # Include neighbours for line continuity and reliable state lookup.
        rows = d["rows"][max(0, lo - 1):min(len(d["rows"]), hi + 1)]
        return {"rows": [public_row(row) for row in rows], "gaps": [g for g in d["gaps"] if g["end"] >= start and g["start"] <= end]}

    def raw(self, params):
        d, _, _, _ = self.selected(params)
        index = int(params["record"][0])
        if not 0 <= index < len(d["rows"]):
            raise ValueError("Запись не найдена")
        row = d["rows"][index]
        if "raw" in row:
            raw = row["raw"]
        else:
            with (d["path"].parent / row["ref"]["file"]).open("rb") as stream:
                stream.seek(row["ref"]["offset"])
                raw = json.loads(stream.read(row["ref"]["length"]))
                if row["ref"].get("eventIndex") is not None:
                    raw = raw["events"][row["ref"]["eventIndex"]]
        return {"ref": row["ref"], "raw": raw}

    def export(self, params):
        d, _, _, _ = self.selected(params)
        items = []
        for e in self.overview(params)['episodes']:
            job = self.ai_result({'trip': [d['id']], 'episode': [str(e['id'])]})
            report = job.get('report')
            ref = d['rows'][e['firstRecord']]['ref'] if e.get('firstRecord') is not None else {}
            items.append({'episode_id': e['id'], 'trip': d['id'], 'event_type': e['type'],
                          'start': datetime.fromtimestamp(e['start'] / 1000, MOSCOW).isoformat(),
                          'end': datetime.fromtimestamp(e['end'] / 1000, MOSCOW).isoformat(),
                          'record_count': e['records'], 'source_file': ref.get('file', ''),
                          'source_record': ref.get('record'), 'source_event_index': ref.get('eventIndex'),
                          'status': job['status'], 'ai_summary': report.get('summary', '') if report else '',
                          'analysis_mode': report.get('mode', '') if report else '', 'ai_report': report})
        if params.get('format', ['csv'])[0] == 'json':
            return json.dumps({'schema_version': 2, 'ai_enabled': True, 'model': self.ai_config['model'], 'rules_version': RULES_VERSION,
                               'items': items}, ensure_ascii=False, indent=2).encode(), 'application/json; charset=utf-8', 'episodes-for-ai.json'
        stream = io.StringIO(newline='')
        writer = csv.DictWriter(stream, fieldnames=['episode_id', 'trip', 'event_type', 'start', 'end', 'record_count', 'source_file',
                                                   'source_record', 'source_event_index', 'status', 'analysis_mode', 'ai_summary'],
                                delimiter=';', extrasaction='ignore')
        writer.writeheader()
        writer.writerows(items)
        return stream.getvalue().encode('utf-8-sig'), 'text/csv; charset=utf-8', 'episodes-for-ai.csv'

    def ai_episode(self, params):
        d, _, _, _ = self.selected(params)
        value = str(params['episode'][0])
        if value.startswith('interval:'):
            _, a, b, inclusive = value.split(':')
            start, end = int(a), int(b)
            if start < d['times'][0] or end > d['times'][-1] or end < start or end - start > 10800000:
                raise ValueError('Интервал выходит за поездку или превышает 3 часа')
            if end - start < 30000 and d['times'][-1] - d['times'][0] >= 30000:
                raise ValueError('Минимальная длительность эпизода — 30 секунд')
            if inclusive not in {'0', '1'}:
                raise ValueError('Некорректная граница интервала')
            lo = bisect.bisect_left(d['times'], start)
            hi = bisect.bisect_right(d['times'], end) if inclusive == '1' else bisect.bisect_left(d['times'], end)
            return d, {'id': value, 'type': 'Interval', 'label': 'Интервал', 'start': start, 'end': end,
                       'records': hi - lo, 'firstRecord': lo if hi > lo else None, 'include_end': inclusive == '1'}
        episode_id = int(value)
        episode = next((e for e in d['episodes'] if e['id'] == episode_id), None)
        if episode is None:
            raise ValueError('Эпизод не найден')
        return d, episode

    def prepare_ai_csv(self, trip, episode, settings):
        d = self.datasets[trip]
        if episode.get('records') == 0:
            raise ValueError('В выбранном интервале нет записей')
        start = max(d['times'][0], episode['start'] - settings['context_before_seconds'] * 1000)
        end = min(d['times'][-1], episode['end'] + settings['context_after_seconds'] * 1000)
        lo, hi = bisect.bisect_left(d['times'], start), bisect.bisect_right(d['times'], end)
        selected_rows = d['rows'][lo:hi]
        if not selected_rows:
            raise ValueError('Нет записей для ИИ-разбора')
        records = []
        for row in selected_rows:
            source = self.raw({'trip': [trip], 'record': [str(row['id'])]})
            records.append({**source['raw'], 'source_row_id': row['id'], 'source_file': row['ref']['file'],
                            'source_record': row['ref']['record'], 'source_event_index': row['ref'].get('eventIndex'),
                            'timestamp': datetime.fromtimestamp(row['t'] / 1000, MOSCOW).isoformat(), 'event_type': row['event']})
        name = hashlib.sha256(f"{trip}:{episode['id']}:{start}:{end}".encode()).hexdigest() + '.csv'
        path = self.root / 'data/processed/ai_inputs' / name
        with self.csv_lock:
            write_records_csv(records, path)
        limitations = ['Нет записей за пределами переданного окна; дальнейший результат неизвестен.']
        if d['format'] == 'CSV':
            limitations.append('Набор параметров определяется исходным CSV; отсутствующие поля не восстанавливаются.')
        gaps = [g for g in d['gaps'] if g['start'] < end and g['end'] > start]
        if gaps:
            limitations.append('В окне есть разрывы записей более 10 с; непрерывность наблюдений не подтверждена.')
        return path, {'records': len(records), 'times': {r['id']: r['t'] for r in selected_rows}, 'limitations': limitations}

    def reconstruction(self, params):
        d, episode = self.ai_episode(params)
        lo = bisect.bisect_left(d['times'], episode['start'])
        hi = bisect.bisect_right(d['times'], episode['end']) if episode.get('include_end', True) else bisect.bisect_left(d['times'], episode['end'])
        result = build_reconstruction(d['rows'][lo:hi], episode)
        report = self.ai_result(params).get('report', {})
        result['moments'] = [{'t': item['time_ms'], 'label': item['text'], 'facts': item.get('facts', [])}
                             for item in report.get('observations', []) if episode['start'] <= item['time_ms'] and (item['time_ms'] <= episode['end'] if episode.get('include_end', True) else item['time_ms'] < episode['end'])]
        if not result['moments']:
            result['moments'] = result['events']
        return result

    def ai_input(self, params):
        d, episode = self.ai_episode(params)
        path, _ = self.prepare_ai_csv(d['id'], episode, self.ai_config)
        return path.read_bytes()

    def ai_result(self, params):
        d, episode = self.ai_episode(params)
        job = self.ai.get(d['id'], episode['id'])
        if job['status'] == 'pending':
            if episode.get('records') == 0:
                return {**job, 'status': 'rules_ready', 'empty': True, 'message': 'В этом интервале нет записей.'}
            key = (d['id'], episode['id'])
            if key not in self.rule_reports:
                start = max(d['times'][0], episode['start'] - 30000)
                end = min(d['times'][-1], episode['end'] + 30000)
                facts = extract(self.evidence_rows(d, start, end), episode['start'], episode['end'])
                if not facts['facts']:
                    return {**job, 'status': 'rules_ready', 'empty': True, 'message': 'В этом интервале нет записей.'}
                self.rule_reports[key] = rule_report(facts, episode)
            return {**job, 'status': 'rules_ready', 'report': self.rule_reports[key]}
        return job

    def analyze_all(self, params):
        d, start, end, types = self.selected(params)
        episodes = self.analysis_episodes(d, start, end, types, {**params, 'view': ['intervals']})
        return self.ai.start_batch(d['id'], episodes)

    def upload_csv(self, body, name):
        if not name.lower().endswith('.csv'):
            raise ValueError('Можно загрузить только .csv')
        filename = 'upload-' + hashlib.sha256(body).hexdigest()[:24] + '.csv'
        path = self.root / 'data/raw' / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        with self.csv_lock:
            temporary.write_bytes(body)
            try:
                d, invalid = load_csv(temporary)
                if invalid:
                    raise ValueError(f'В CSV {invalid} некорректных строк. Исправьте их перед загрузкой: строки не будут молча пропущены.')
                if not d['rows']:
                    raise ValueError('CSV не содержит корректных записей')
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        d.update(id=path.stem + '-csv', path=path, sources=[filename], display_name=Path(name).name)
        for row in d['rows']:
            row['ref']['file'] = filename
        d['times'] = [r['t'] for r in d['rows']]
        d['episodes'] = build_episodes(d['rows'])
        d['gaps'] = data_gaps(d['rows'])
        d['rules'] = extract(self.evidence_rows(d))
        self.datasets[d['id']] = d
        self.ai.signatures[d['id']] = self.signature(d)
        self.ai.start_batch(d['id'], split_intervals(d['rows'], d['times'][0], d['times'][-1]))
        return {'trip': d['id'], 'name': d['display_name'], 'records': len(d['rows']),
                'analysis': {'processed_rows': d['rules']['meta']['processed_rows'], 'facts': len(d['rules']['facts'])}}

    def ai_start(self, payload):
        d, episode = self.ai_episode({'trip': [payload['trip']], 'episode': [str(payload['episode'])]})
        settings = payload.get('settings', {})
        if not isinstance(settings, dict) or not isinstance(payload.get('regenerate', False), bool):
            raise ValueError('Некорректные настройки ИИ-разбора')
        return self.ai.start(d['id'], episode, settings, payload.get('regenerate', False))

    def ai_status(self):
        return {**connection_status(self.ai_config), 'settings': {key: self.ai_config[key] for key in ['temperature', 'top_p', 'top_k', 'num_predict', 'num_ctx', 'think']}}


def make_handler(dashboard):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query, keep_blank_values=True)
            try:
                if parsed.path == "/api/reconstruction":
                    return self.send_json(dashboard.reconstruction(params))
                if parsed.path == "/api/catalog":
                    return self.send_json(dashboard.catalog())
                if parsed.path == '/api/ai/status':
                    return self.send_json(dashboard.ai_status())
                if parsed.path == '/api/ai/result':
                    return self.send_json(dashboard.ai_result(params))
                if parsed.path == '/api/ai/input':
                    return self.send_body(dashboard.ai_input(params), 'text/csv; charset=utf-8', attachment='episode-input.csv')
                if parsed.path in {"/api/overview", "/api/window", "/api/raw"}:
                    return self.send_json(getattr(dashboard, parsed.path.rsplit("/", 1)[1])(params))
                if parsed.path == "/api/export":
                    body, content_type, name = dashboard.export(params)
                    return self.send_body(body, content_type, attachment=name)
                files = {"/vendor/openlayers/ol.js": "vendor/openlayers/ol.js", "/": "index.html", "/index.html": "index.html", "/dashboard.css": "dashboard.css", "/dashboard.js": "dashboard.js", "/reconstruction.js": "reconstruction.js", "/reconstruction-map.js": "reconstruction-map.js", "/reconstruction.css": "reconstruction.css"}
                if parsed.path in files:
                    path = ROOT / "static" / files[parsed.path]
                    return self.send_body(path.read_bytes(), (mimetypes.guess_type(path.name)[0] or "text/plain") + "; charset=utf-8")
                self.send_json({"error": "Не найдено"}, 404)
            except (KeyError, ValueError, OverflowError, TypeError) as error:
                self.send_json({"error": str(error)}, 400)

        def do_POST(self):
            route = urlparse(self.path)
            if route.path not in {'/api/ai/analyze', '/api/ai/analyze-all', '/api/upload'}:
                return self.send_json({'error': 'Не найдено'}, 404)
            # Local pages may start a generation; external origins may not.
            origin = self.headers.get('Origin')
            if origin and origin != 'http://' + self.headers.get('Host', ''):
                return self.send_json({'error': 'Недопустимый источник запроса'}, 403)
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if route.path == '/api/upload':
                    if not 0 < length <= 100 * 1024 * 1024:
                        raise ValueError('CSV должен быть не больше 100 МБ')
                    name = parse_qs(route.query).get('name', ['upload.csv'])[0]
                    return self.send_json(dashboard.upload_csv(self.rfile.read(length), name), 201)
                if not 0 < length <= 16384:
                    raise ValueError('Некорректный размер запроса')
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError('Ожидался JSON-объект')
                if route.path == '/api/ai/analyze-all':
                    params = {key: [str(value)] for key, value in payload.items()}
                    return self.send_json(dashboard.analyze_all(params), 202)
                return self.send_json(dashboard.ai_start(payload), 202)
            except (KeyError, ValueError, TypeError, AIError, UnicodeError) as error:
                self.send_json({'error': str(error)}, 400)

        def send_json(self, payload, status=200):
            self.send_body(json.dumps(payload, ensure_ascii=False, allow_nan=False).encode(), "application/json; charset=utf-8", status)

        def send_body(self, body, content_type, status=200, attachment=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if attachment:
                self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
            self.end_headers()
            self.wfile.write(body)

    return Handler


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Аналитический дашборд АБПВ")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    print("Загрузка и проверка журналов…", flush=True)
    dashboard = Dashboard()
    if not dashboard.datasets:
        raise SystemExit("Нет данных в data/raw")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(dashboard))
    print(f"Дашборд: http://127.0.0.1:{args.port} · Ctrl+C для остановки", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
        dashboard.ai.close()
