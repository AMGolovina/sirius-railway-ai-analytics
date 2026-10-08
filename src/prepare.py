"""Load the supplied logs without third-party dependencies.

JSONSEQ files start with a commented documentation example. Only records after
the first RFC 7464 record separator are telemetry. Identical log bodies are
deduplicated; CSV fragments remain separate datasets rather than being joined
to a log with different clocks or sampling frequencies.
"""
import csv
import hashlib
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

MOSCOW = timezone(timedelta(hours=3))
NUMBERS = {
    "speed": "speed", "goal_speed": "goalSpeed", "m_speed_mode": "system",
    "m_speed_mode_driver_fb": "driver", "m_warn_level": "warn",
    "m_mains_voltage": "voltage", "path_pos": "position",
    "m_speeds_values_1": "sensor1", "m_speeds_values_2": "sensor2",
}
FLAGS = {
    "is_mechanical_brake_fb": "mechanical", "is_rail_brake_fb": "rail",
    "is_crash_brake_fb": "crash", "is_emergency_brake_fb": "emergency",
    "as_is_skid": "skid", "is_adas_button_on": "adas",
}
COMPONENTS = {
    "ubloxGps": "GPS", "gps_with_rtk": "RTK", "is_loc_converged": "Локализация",
    "t25Front": "Камера T25", "leftImage": "Левая камера",
    "tramSlaveVisor": "Вспом. камера", "minsEth": "Инерциальная система",
    "tramPlannerService": "Планировщик", "dbwFbTram": "Обратная связь ЭУ",
    "odoFbTram": "Одометрия", "roadModel": "Модель пути",
}
SUBSYSTEMS = {"m_danger_obj": "Препятствия", "m_trafficlight": "Светофор", "m_speed_limit": "Ограничитель скорости"}


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (ValueError, TypeError):
        return None


def flag(value):
    if value is None or value == "":
        return None
    return str(value).lower() in {"true", "1"}


def normalize_json(raw, ref):
    timestamp = datetime.fromisoformat(raw["timestamp"])
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=MOSCOW)
    row = {
        "t": timestamp.timestamp() * 1000, "event": raw.get("event_type", "Unknown"),
        "loco": raw.get("loco_number", "Неизвестен"),
        "route": raw.get("m_current_route_name", raw.get("route_id", "")),
        "mode": raw.get("fsm_state"), "controller": raw.get("handle"),
        "object": raw.get("goal_obj_type"), "ref": ref,
        "components": {label: flag(raw.get(key)) for key, label in COMPONENTS.items()},
        "subsystems": {label: {"status": raw.get(prefix + "_status"), "state": raw.get(prefix + "_fsm_state"), "act": raw.get(prefix + "_act")} for prefix, label in SUBSYSTEMS.items()},
    }
    row.update({label: number(raw.get(key)) for key, label in NUMBERS.items()})
    row.update({label: flag(raw.get(key)) for key, label in FLAGS.items()})
    return row


def json_records(path):
    """Yield records and byte offsets, permitting exact source inspection later."""
    with path.open("rb") as stream:
        parts, start, started = [], 0, False
        while True:
            offset = stream.tell()
            line = stream.readline()
            if not line:
                if started and parts:
                    yield b"".join(parts), start
                break
            if line.startswith(b"\x1e"):
                if started and parts:
                    yield b"".join(parts), start
                parts, start, started = [line[1:]], offset + 1, True
            elif started:
                parts.append(line)


def body_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while True:
            line = stream.readline()
            if not line:
                return None
            if line.startswith(b"\x1e"):
                digest.update(line)
                break
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_project(root):
    datasets, diagnostics, seen, records_seen, json_groups = [], [], {}, {}, {}
    for path in sorted((root / "data/raw").glob("*.jsonseq")):
        digest = body_digest(path)
        if digest is None:
            diagnostics.append(f"{path.name}: нет разделителей JSONSEQ; файл пропущен")
            continue
        if digest in seen:
            for group in json_groups.values():
                if seen[digest] in group["sources"]:
                    group["sources"].append(path.name)
            diagnostics.append(f"{path.name}: журнал совпадает с {seen[digest]}; дубликат исключён")
            continue
        invalid, duplicates = 0, 0
        for record_index, (body, offset) in enumerate(json_records(path), 1):
            try:
                packet = json.loads(body)
                records = packet.get("events", [packet])
                for event_index, raw in enumerate(records):
                    fingerprint = hashlib.sha256(json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()).digest()
                    if fingerprint in records_seen and records_seen[fingerprint] != path.name:
                        duplicates += 1
                        continue
                    row = normalize_json(raw, {"file": path.name, "record": record_index, "eventIndex": event_index if "events" in packet else None, "offset": offset, "length": len(body)})
                    day = (datetime.fromtimestamp(row["t"] / 1000, MOSCOW) - timedelta(hours=4)).date().isoformat()
                    key = (row["loco"], day)
                    if key not in json_groups:
                        json_groups[key] = {"id": f"{row['loco']}-{day}-json", "format": "JSONSEQ", "sources": [], "rows": [], "path": path}
                    group = json_groups[key]
                    if path.name not in group["sources"]:
                        group["sources"].append(path.name)
                    group["rows"].append(row)
                    records_seen[fingerprint] = path.name
            except (ValueError, KeyError, TypeError):
                invalid += 1
        if invalid:
            diagnostics.append(f"{path.name}: некорректных записей — {invalid}")
        diagnostics.append(f"{path.name}: поясняющий пример перед первым разделителем не включён в поездку")
        if duplicates:
            diagnostics.append(f"{path.name}: повторных записей из других журналов исключено — {duplicates}")
            for group in json_groups.values():
                if path.name not in group["sources"]:
                    group["sources"].append(path.name)
        seen[digest] = path.name

    datasets.extend(json_groups.values())

    for path in sorted((root / "data/raw").glob("*.csv")):
        dataset = {"id": path.stem + "-csv", "format": "CSV", "sources": [path.name], "rows": [], "path": path}
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for index, raw in enumerate(csv.DictReader(stream, delimiter=";"), 2):
                try:
                    # Source uses MM/DD/YYYY: 10/01/2026 agrees with Oct 1 ISO logs.
                    t = datetime.strptime(raw["date"], "%m/%d/%Y %H:%M:%S").replace(tzinfo=MOSCOW).timestamp() * 1000
                    active = any(flag(raw.get(k)) for k in ("dangObjRealAct", "trafLightRealAct", "speedLimitRealAct"))
                    row = {"t": t, "event": "Brake" if active else "Track", "loco": "trm" + raw["loco"], "route": raw.get("route"), "speed": number(raw.get("speed")), "goalSpeed": None, "sensor1": None, "sensor2": None,
                           "system": number(raw.get("accelAssistant")), "driver": number(raw.get("accelDriver")), "warn": None, "voltage": None,
                           "position": number(raw.get("pathPos")), "mode": None, "controller": raw.get("controller"), "object": None,
                           "adas": flag(raw.get("adas")), "skid": None, "components": {"Локализация": flag(raw.get("locConverged"))}, "subsystems": {},
                           "ref": {"file": path.name, "record": index}, "raw": raw}
                    row.update({label: flag(raw.get(key)) for key, label in {"brakeMech": "mechanical", "brakeRail": "rail", "brakeCrash": "crash", "brakeEmergency": "emergency"}.items()})
                    for prefix, label in {"dangObj": "Препятствия", "trafLight": "Светофор", "speedLimit": "Ограничитель скорости"}.items():
                        row["subsystems"][label] = {"status": "ProperlyWork" if flag(raw.get(prefix + "Work")) else "Unavailable", "state": None,
                                                    "act": "Brake" if flag(raw.get(prefix + "RealAct")) else "Active" if flag(raw.get(prefix + "Act")) else "No"}
                    dataset["rows"].append(row)
                except (ValueError, KeyError):
                    diagnostics.append(f"{path.name}: строка {index} пропущена")
        if dataset["rows"]:
            datasets.append(dataset)
    for dataset in datasets:
        dataset["rows"].sort(key=lambda row: row["t"])
        for index, row in enumerate(dataset["rows"]):
            row["id"] = index
    return datasets, diagnostics
