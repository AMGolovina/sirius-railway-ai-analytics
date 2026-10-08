import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.ai import AIError, analyze_csv, compact_csv, generation_settings, load_config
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

    def test_csv_budget_keeps_extrema_and_brake_confirmation(self):
        text, evidence, metadata = compact_csv(self.path, self.config, self.episode)
        self.assertLessEqual(len(text), self.config['max_csv_chars'])
        self.assertLessEqual(len(evidence), self.config['max_csv_rows'])
        self.assertTrue(metadata['sampled'])
        self.assertTrue({0, 199, 97, 91, 22}.issubset(evidence))
        self.assertEqual(len(list(csv.DictReader(io.StringIO(text)))), metadata['sent_rows'])

    def test_real_csv_sent_to_ollama_and_references_validated(self):
        content = {'summary': '15:58:00: наблюдается событие Brake.', 'observations': [{'source_row_id': 0, 'text': 'Зарегистрировано Brake.'}], 'limitations': []}
        with patch('src.ai.request_json', return_value={'message': {'content': json.dumps(content)}, 'done_reason': 'stop'}) as request:
            report = analyze_csv(self.path, self.episode, self.config)
        payload = request.call_args.args[1]
        self.assertEqual(payload['model'], 'qwen3:4b')
        self.assertFalse(payload['think'])
        self.assertIn('<telemetry_csv>', payload['messages'][1]['content'])
        self.assertIn('source_row_id,timestamp,event_type', payload['messages'][1]['content'])
        self.assertNotIn('"events":', payload['messages'][1]['content'])
        self.assertEqual(report['observations'][0]['source_file'], 'log.jsonseq')
        self.assertTrue(report['limitations'])

    def test_hallucinated_reference_and_truncated_output_are_rejected(self):
        content = {'summary': 'Наблюдение', 'observations': [{'source_row_id': 999999, 'text': 'Несуществующая запись'}], 'limitations': []}
        with patch('src.ai.request_json', return_value={'message': {'content': json.dumps(content)}}):
            with self.assertRaises(AIError):
                analyze_csv(self.path, self.episode, self.config)
        with patch('src.ai.request_json', return_value={'done_reason': 'length'}):
            with self.assertRaises(AIError):
                analyze_csv(self.path, self.episode, self.config)

    def test_settings_have_numeric_limits(self):
        for settings in [{'temperature': float('nan')}, {'num_predict': 9000}, {'top_k': 2.5}, {'base_url': 'https://example.com'}, {'temperature': True}]:
            with self.assertRaises(ValueError):
                generation_settings(self.config, settings)


if __name__ == '__main__':
    unittest.main()
