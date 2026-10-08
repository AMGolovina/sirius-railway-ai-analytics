"""Simple deterministic grouping for dashboard navigation, not AI analysis."""
from .events import EVENT_TYPES


def build_episodes(rows, merge_ms=2000):
    episodes, current = [], {}
    for row in rows:
        kind = row["event"]
        if kind not in EVENT_TYPES or kind == "Gap":
            continue
        episode = current.get(kind)
        pause = 15000 if kind == 'Brake' else merge_ms
        if episode is None or row["t"] - episode["end"] > pause:
            episode = {"id": len(episodes) + 1, "type": kind, "label": EVENT_TYPES[kind], "start": row["t"], "end": row["t"], "records": 0,
                       "firstRecord": row["id"], "object": row.get("object"), "minCommand": row.get("system"), "status": "pending", "ai_summary": ""}
            episodes.append(episode)
            current[kind] = episode
        episode["end"] = row["t"]
        episode["records"] += 1
        if row.get("system") is not None:
            episode["minCommand"] = min(episode["minCommand"] if episode["minCommand"] is not None else row["system"], row["system"])
    return sorted(episodes, key=lambda item: (item["start"], item["id"]))


def split_intervals(rows, start, end, seconds=1800):
    """Partition all records exactly once, balancing a short final remainder."""
    import bisect
    import math
    if not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or not 30 <= seconds <= 10800:
        raise ValueError('Длительность эпизода должна быть от 30 секунд до 3 часов')
    if end < start:
        raise ValueError('Некорректный интервал')
    duration = max(0, end - start)
    count = max(1, math.ceil(duration / (seconds * 1000)))
    if duration / count < 30000:
        count = max(1, math.floor(duration / 30000))
    times = [r['t'] for r in rows]
    result = []
    for index in range(count):
        a = round(start + duration * index / count)
        b = round(start + duration * (index + 1) / count)
        lo = bisect.bisect_left(times, a)
        hi = bisect.bisect_right(times, b) if index == count - 1 else bisect.bisect_left(times, b)
        key = f'interval:{a}:{b}:{int(index == count - 1)}'
        result.append({'id': key, 'type': 'Interval', 'label': 'Интервал', 'start': a, 'end': b,
                       'records': hi - lo, 'firstRecord': lo if hi > lo else None, 'include_end': index == count - 1,
                       'sequence': index + 1, 'status': 'pending', 'ai_summary': ''})
    return result
