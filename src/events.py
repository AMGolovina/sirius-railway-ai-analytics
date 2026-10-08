"""Observed events and missing-record intervals; no inferred AI claims."""
from collections import Counter

EVENT_TYPES = {"Brake": "Торможение", "Warn": "Предупреждение", "OverSpeed": "Превышение", "Gap": "Разрыв записей"}
GAP_MS = 10_000


def data_gaps(rows):
    return [{"start": a["t"], "end": b["t"], "seconds": (b["t"] - a["t"]) / 1000} for a, b in zip(rows, rows[1:]) if b["t"] - a["t"] > GAP_MS]


def counts(rows):
    return dict(Counter(row["event"] for row in rows))


def nearby(rows, timestamp, tolerance=800):
    return [row for row in rows if abs(row["t"] - timestamp) <= tolerance]
