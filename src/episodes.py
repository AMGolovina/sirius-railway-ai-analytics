"""Simple deterministic grouping for dashboard navigation, not AI analysis."""
from .events import EVENT_TYPES


def build_episodes(rows, merge_ms=2000):
    episodes, current = [], {}
    for row in rows:
        kind = row["event"]
        if kind not in EVENT_TYPES or kind == "Gap":
            continue
        episode = current.get(kind)
        if episode is None or row["t"] - episode["end"] > merge_ms:
            episode = {"id": len(episodes) + 1, "type": kind, "label": EVENT_TYPES[kind], "start": row["t"], "end": row["t"], "records": 0,
                       "firstRecord": row["id"], "object": row.get("object"), "minCommand": row.get("system"), "status": "pending", "ai_summary": ""}
            episodes.append(episode)
            current[kind] = episode
        episode["end"] = row["t"]
        episode["records"] += 1
        if row.get("system") is not None:
            episode["minCommand"] = min(episode["minCommand"] if episode["minCommand"] is not None else row["system"], row["system"])
    return sorted(episodes, key=lambda item: (item["start"], item["id"]))
