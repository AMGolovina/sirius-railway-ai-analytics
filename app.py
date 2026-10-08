"""Run the analytical dashboard: python3 app.py (Python 3.10+, no packages)."""
import argparse
import bisect
import csv
import io
import json
import mimetypes
import math
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from src.episodes import build_episodes
from src.events import counts, data_gaps
from src.prepare import MOSCOW, load_project

ROOT = Path(__file__).resolve().parent


def public_row(row):
    return {key: value for key, value in row.items() if key != "raw"}


class Dashboard:
    def __init__(self, root=ROOT):
        datasets, self.diagnostics = load_project(root)
        self.datasets = {dataset["id"]: dataset for dataset in datasets}
        for dataset in datasets:
            dataset["times"] = [row["t"] for row in dataset["rows"]]
            dataset["episodes"] = build_episodes(dataset["rows"])
            dataset["gaps"] = data_gaps(dataset["rows"])

    def catalog(self):
        return {"datasets": [{"id": d["id"], "format": d["format"], "sources": d["sources"], "loco": sorted({r["loco"] for r in d["rows"]}),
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

    def overview(self, params):
        d, start, end, types = self.selected(params)
        lo, hi = bisect.bisect_left(d["times"], start), bisect.bisect_right(d["times"], end)
        rows = d["rows"][lo:hi]
        episodes = [e for e in d["episodes"] if e["type"] in types and e["end"] >= start and e["start"] <= end]
        return {"episodes": episodes, "counts": counts(rows), "records": len(rows),
                "gaps": [g for g in d["gaps"] if g["end"] >= start and g["start"] <= end] if "Gap" in types else [], "start": start, "end": end}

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
        episodes = self.overview(params)["episodes"]
        items = [{"episode_id": e["id"], "trip": d["id"], "event_type": e["type"],
                  "start": datetime.fromtimestamp(e["start"] / 1000, MOSCOW).isoformat(),
                  "end": datetime.fromtimestamp(e["end"] / 1000, MOSCOW).isoformat(),
                  "record_count": e["records"], "source_file": d["rows"][e["firstRecord"]]["ref"]["file"],
                  "source_record": d["rows"][e["firstRecord"]]["ref"]["record"],
                  "source_event_index": d["rows"][e["firstRecord"]]["ref"].get("eventIndex"),
                  "status": "pending", "ai_summary": ""} for e in episodes]
        if params.get("format", ["csv"])[0] == "json":
            return json.dumps({"schema_version": 1, "ai_enabled": False, "items": items}, ensure_ascii=False, indent=2).encode(), "application/json; charset=utf-8", "episodes-for-ai.json"
        stream = io.StringIO(newline="")
        writer = csv.DictWriter(stream, fieldnames=["episode_id", "trip", "event_type", "start", "end", "record_count", "source_file", "source_record", "source_event_index", "status", "ai_summary"], delimiter=";")
        writer.writeheader()
        writer.writerows(items)
        return stream.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8", "episodes-for-ai.csv"


def make_handler(dashboard):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query, keep_blank_values=True)
            try:
                if parsed.path == "/api/catalog":
                    return self.send_json(dashboard.catalog())
                if parsed.path in {"/api/overview", "/api/window", "/api/raw"}:
                    return self.send_json(getattr(dashboard, parsed.path.rsplit("/", 1)[1])(params))
                if parsed.path == "/api/export":
                    body, content_type, name = dashboard.export(params)
                    return self.send_body(body, content_type, attachment=name)
                files = {"/": "index.html", "/index.html": "index.html", "/dashboard.css": "dashboard.css", "/dashboard.js": "dashboard.js"}
                if parsed.path in files:
                    path = ROOT / "static" / files[parsed.path]
                    return self.send_body(path.read_bytes(), (mimetypes.guess_type(path.name)[0] or "text/plain") + "; charset=utf-8")
                self.send_json({"error": "Не найдено"}, 404)
            except (KeyError, ValueError, OverflowError) as error:
                self.send_json({"error": str(error)}, 400)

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
