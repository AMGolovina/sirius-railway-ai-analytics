"""A single model queue, durable completed reports, and retryable failures."""
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from uuid import uuid4

from .ai import AIError, analyze_csv, generation_settings, connection_status
from .facts import RULES_VERSION


class AIJobs:
    def __init__(self, root, config, prepare_csv, signatures):
        self.root, self.config, self.prepare_csv = Path(root), config, prepare_csv
        self.signatures = signatures
        self.lock = RLock()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='qwen-csv')
        self.jobs, self.latest, self.batches = {}, {}, {}
        for path in (self.root / 'data/processed/ai_reports').glob('*.json'):
            try:
                job = json.loads(path.read_text(encoding='utf-8'))
                if job['status'] == 'completed' and job['source_signature'] == signatures.get(job['trip']) and job.get('report', {}).get('rules_version') == RULES_VERSION:
                    self.jobs[job['id']] = job
                    self.latest[(job['trip'], job['episode'])] = job['id']
            except (ValueError, KeyError, OSError, TypeError):
                continue

    def get(self, trip, episode):
        with self.lock:
            job = self.jobs.get(self.latest.get((trip, episode)))
            return dict(job) if job else {'status': 'pending', 'trip': trip, 'episode': episode}

    def start(self, trip, episode, overrides=None, regenerate=False):
        settings = generation_settings(self.config, overrides)
        with self.lock:
            previous = self.get(trip, episode['id'])
            if previous['status'] in {'queued', 'running'}:
                return previous
            if previous['status'] == 'completed' and not regenerate:
                return previous
            if sum(job['status'] in {'queued', 'running'} for job in self.jobs.values()) >= 4:
                raise AIError('Очередь занята. Дождитесь завершения текущих разборов.')
            job = {'id': uuid4().hex, 'trip': trip, 'episode': episode['id'], 'status': 'queued',
                   'model': settings['model'], 'created_at': datetime.now(timezone.utc).isoformat(),
                   'source_signature': self.signatures[trip]}
            self.jobs[job['id']] = job
            self.latest[(trip, episode['id'])] = job['id']
            self.executor.submit(self._run, job['id'], trip, dict(episode), settings)
            return dict(job)

    def _run(self, job_id, trip, episode, settings):
        with self.lock:
            self.jobs[job_id]['status'] = 'running'
        try:
            csv_path, metadata = self.prepare_csv(trip, episode, settings)
            report = analyze_csv(csv_path, episode, settings)
            # All model evidence IDs are mapped back to the original timestamps.
            for observation in report['observations']:
                observation['time_ms'] = metadata['times'][observation['source_row_id']]
            report['limitations'].extend(metadata['limitations'])
            with self.lock:
                completed = {**self.jobs[job_id], 'status': 'completed', 'report': report,
                             'input_csv': csv_path.name, 'input_records': metadata['records']}
                path = self.root / 'data/processed/ai_reports' / (hashlib.sha256(f'{trip}:{episode["id"]}'.encode()).hexdigest() + '.json')
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary = path.with_suffix('.tmp')
                temporary.write_text(json.dumps(completed, ensure_ascii=False, indent=2), encoding='utf-8')
                temporary.replace(path)
                self.jobs[job_id] = completed
        except Exception as error:
            # Errors become visible in the dashboard; they are never fake reports.
            message = str(error) if isinstance(error, (AIError, ValueError, OSError)) else 'Не удалось выполнить разбор. Проверьте настройки модели и CSV.'
            with self.lock:
                self.jobs[job_id] = {**self.jobs[job_id], 'status': 'error', 'error': message}

    def close(self):
        self.executor.shutdown(wait=False, cancel_futures=True)

    def start_batch(self, trip, episodes):
        key = (trip, tuple(e['id'] for e in episodes))
        with self.lock:
            previous = self.batches.get(key)
            if previous and previous['status'] in {'queued', 'running', 'completed'}:
                return dict(previous)
            batch = {'trip': trip, 'status': 'queued', 'total': len(episodes), 'processed': 0, 'model_reports': 0}
            self.batches[key] = batch
            self.executor.submit(self._run_batch, key, list(episodes))
            return dict(batch)

    def _run_batch(self, key, episodes):
        batch = self.batches[key]
        status = connection_status(self.config)
        if not status['ready']:
            with self.lock:
                batch.update(status='rules_ready', message=status['message'])
            return
        with self.lock:
            batch['status'] = 'running'
        for episode in episodes:
            if episode.get('records') == 0:
                with self.lock:
                    batch['processed'] += 1
                continue
            trip = batch['trip']
            previous = self.get(trip, episode['id'])
            if previous['status'] != 'completed':
                with self.lock:
                    job = {'id': uuid4().hex, 'trip': trip, 'episode': episode['id'], 'status': 'queued',
                           'model': self.config['model'], 'created_at': datetime.now(timezone.utc).isoformat(), 'source_signature': self.signatures[trip]}
                    self.jobs[job['id']] = job
                    self.latest[(trip, episode['id'])] = job['id']
                self._run(job['id'], trip, episode, self.config)
            result = self.get(trip, episode['id'])
            with self.lock:
                batch['processed'] += 1
                if result.get('report', {}).get('mode') in {'model', 'model+template'}:
                    batch['model_reports'] += 1
            if result.get('report', {}).get('model_error'):
                with self.lock:
                    batch.update(status='rules_ready', message=result['report']['model_error'])
                return
        with self.lock:
            batch['status'] = 'completed'

    def batch_status(self, trip, episodes):
        key = (trip, tuple(e['id'] for e in episodes))
        with self.lock:
            return dict(self.batches.get(key, {'status': 'rules_ready', 'total': len(episodes), 'processed': 0, 'model_reports': 0}))
