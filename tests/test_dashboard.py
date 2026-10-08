"""Regression checks for source integrity and the future AI export contract."""
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

from app import Dashboard
from src.prepare import normalize_json


def record(timestamp, event="Track", **extra):
    return {"timestamp": timestamp, "loco_number": "trm7826", "event_type": event, "speed": "33.9", **extra}


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        raw = self.root / "data/raw"
        raw.mkdir(parents=True)
        self.track = record("2026-10-01T15:58:40+03:00")
        self.brake = record("2026-10-01T15:58:44.100+03:00", "Brake", m_speed_mode="-13", is_emergency_brake_fb="false")
        packets = [self.track, {"events": [self.brake, record("2026-10-01T15:58:44.300+03:00", "Warn"), record("2026-10-01T15:58:45+03:00", "Brake")]}, record("2026-10-01T15:59:00+03:00")]
        body = ''.join('\x1e' + json.dumps(packet) + '\n' for packet in packets)
        (raw / "a.jsonseq").write_text('{"timestamp":"2026-09-27"} // documentation\n' + body)
        (raw / "b.jsonseq").write_text('// another header\n' + body)
        # A body with one different packet tests deduplication by event too.
        (raw / "c.jsonseq").write_text('// header\n' + body + '\x1e' + json.dumps(record("2026-10-01T15:59:05+03:00")) + '\n')
        self.dashboard = Dashboard(self.root)
        self.trip = next(iter(self.dashboard.datasets))
        self.params = {"trip": [self.trip]}

    def tearDown(self):
        self.temp.cleanup()

    def test_packets_and_cross_file_deduplication(self):
        dataset = self.dashboard.datasets[self.trip]
        self.assertEqual(len(dataset["rows"]), 6)
        self.assertEqual(len(dataset["sources"]), 3)
        self.assertEqual(self.dashboard.overview(self.params)["counts"], {"Track": 3, "Brake": 2, "Warn": 1})

    def test_raw_record_inside_events_packet_is_exact(self):
        row = next(r for r in self.dashboard.datasets[self.trip]["rows"] if r["event"] == "Brake")
        source = self.dashboard.raw({**self.params, "record": [str(row["id"])]})
        self.assertEqual(source["raw"], self.brake)
        self.assertEqual(source["ref"]["eventIndex"], 0)

    def test_grouping_filtering_and_gaps(self):
        overview = self.dashboard.overview({**self.params, "types": ["Brake,Gap"]})
        self.assertEqual(len(overview["episodes"]), 1)
        self.assertEqual(overview["episodes"][0]["records"], 2)
        self.assertEqual(overview["gaps"][0]["seconds"], 15)
        self.assertEqual(self.dashboard.overview({**self.params, "types": [""]})["episodes"], [])

    def test_future_ai_export_is_empty_and_traceable(self):
        body, _, _ = self.dashboard.export({**self.params, "types": ["Brake"], "format": ["json"]})
        payload = json.loads(body)
        self.assertFalse(payload["ai_enabled"])
        self.assertEqual(len(payload["items"]), 1)
        item = payload["items"][0]
        self.assertEqual(item["status"], "pending")
        self.assertEqual(item["ai_summary"], "")
        self.assertEqual(item["source_file"], "a.jsonseq")
        self.assertTrue(item["start"].endswith("+03:00"))
        body, _, _ = self.dashboard.export({**self.params, "types": [""]})
        self.assertEqual(list(csv.DictReader(io.StringIO(body.decode("utf-8-sig")), delimiter=";")), [])

    def test_missing_and_nonfinite_fields_are_not_zero(self):
        r = normalize_json(record("2026-10-01T15:58:44+03:00", speed="NaN"), {})
        self.assertIsNone(r["speed"])
        self.assertIsNone(r["goalSpeed"])
        self.assertIsNone(r["emergency"])

    def test_bad_ranges_and_source_indexes_are_rejected(self):
        with self.assertRaises(ValueError):
            self.dashboard.overview({**self.params, "start": ["2"], "end": ["1"]})
        with self.assertRaises(ValueError):
            self.dashboard.raw({**self.params, "record": ["-1"]})


if __name__ == "__main__":
    unittest.main()
