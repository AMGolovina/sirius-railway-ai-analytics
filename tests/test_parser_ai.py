import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.ai import AIError, analyze_csv, facts_from_csv, generation_settings, load_config
from src.parser import convert_to_csv, write_records_csv

ROOT = Path(__file__).resolve().parents[1]


class ConverterTests(unittest.TestCase):
    def test_preamble_events_late_fields_urls_and_nested_values(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'log.jsonseq'
            records = [{'timestamp': str(i), 'url': 'https://example.org/a//b'} for i in range(60)]
            records[-1].update({'late': 123, 'nested': {'a': {'b': 4}}, 'items': [1, 2]})
            source.write_text('{"example": true} // docs\n\x1e'+json.dumps({'events': records})+'\n')
            result = convert_to_csv(source, root / 'out.csv')
            self.assertEqual(result['records'], 60)
            with (root / 'out.csv').open(encoding='utf-8-sig', newline='') as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(rows[0]['url'], 'https://example.org/a//b')
            self.assertEqual(rows[-1]['late'], '123')
            self.assertEqual(rows[-1]['nested.a.b'], '4')
            self.assertEqual(json.loads(rows[-1]['items']), [1, 2])
            self.assertNotIn('example', rows[0])

    def test_concatenated_json_with_comments_and_incomplete_record(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'log.json'
            source.write_text('{"a": 1} // {comment}\n {"a": 2}')
            self.assertEqual(convert_to_csv(source, root / 'out.csv')['records'], 2)
            source.write_text('{"a": 1}\x1e{"a":')
            with self.assertRaises(ValueError):
                convert_to_csv(source, root / 'out.csv')


class AnalystTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'episode.csv'
        self.config = load_config(ROOT)
        self.episode = {'id': 1, 'type': 'Brake', 'start': 0, 'end': 1}
        records = [{'source_row_id': i, 'timestamp': f'2026-10-01T15:58:{i % 60:02d}+03:00', 'event_type': 'Brake',
                    'm_speed_mode': -15 if i == 97 else -4, 'm_warn_level': 255 if i == 91 else 0,
                    'is_emergency_brake_fb': 'true' if i == 22 else 'false',
                    'source_file': 'log.jsonseq', 'source_record': i + 1} for i in range(200)]
        write_records_csv(records, self.path)

    def test_all_csv_rows_become_facts_and_valid_model_report(self):
        from src.writer_template import write
        _, facts = facts_from_csv(self.path, self.episode)
        content = write(facts)
        with patch('src.ai.request_json', return_value={'message': {'content': json.dumps(content)}, 'done_reason': 'stop'}) as request:
            report = analyze_csv(self.path, self.episode, self.config)
        payload = request.call_args.args[1]
        self.assertEqual(payload['model'], 'qwen3:4b')
        self.assertFalse(payload['think'])
        self.assertIn('Факты из CSV', payload['messages'][1]['content'])
        self.assertEqual(report['coverage']['processed_rows'], 200)
        self.assertFalse(report['sampling']['sampled'])
        self.assertEqual(report['mode'], 'model')
        self.assertTrue(report['validation']['ok'])

    def test_hallucinated_reference_and_truncated_output_use_valid_fallback(self):
        from src.writer_template import write
        _, facts = facts_from_csv(self.path, self.episode)
        content = write(facts)
        content['statements'][0]['facts'] = ['F999999']
        for response in [{'message': {'content': json.dumps(content)}}, {'done_reason': 'length'}]:
            with patch('src.ai.request_json', return_value=response) as request:
                report = analyze_csv(self.path, self.episode, self.config)
            self.assertEqual(report['mode'], 'template')
            self.assertTrue(report['validation']['ok'])
            self.assertNotIn('F999999', json.dumps(report))
            self.assertEqual(request.call_count, 3)

    def test_all_fact_pages_are_sent_without_loss(self):
        from src.writer_template import write
        _, facts = facts_from_csv(self.path, self.episode)
        seen = set()
        def respond(url, payload, timeout):
            scope = json.loads(payload['messages'][1]['content'].split('):\n', 1)[1].split('\n/no_think')[0])
            seen.update(f['id'] for f in scope['facts'])
            return {'message': {'content': json.dumps(write(scope))}, 'done_reason': 'stop'}
        with patch('src.ai.request_json', side_effect=respond):
            report = analyze_csv(self.path, self.episode, {**self.config, 'max_fact_chars': 1})
        self.assertEqual(seen, {f['id'] for f in facts['facts']})
        self.assertGreater(len(report['parts']), 1)
        self.assertEqual(report['mode'], 'model')

    def test_settings_have_numeric_limits(self):
        for settings in [{'temperature': float('nan')}, {'num_predict': 9000}, {'top_k': 2.5}, {'base_url': 'https://example.com'}, {'temperature': True}]:
            with self.assertRaises(ValueError):
                generation_settings(self.config, settings)


if __name__ == '__main__':
    unittest.main()
