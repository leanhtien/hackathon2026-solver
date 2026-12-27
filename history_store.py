"""Server-side persistence for /solve run history, so results survive across
browser profiles/devices (the old approach kept history in the browser's own
localStorage, which is per-profile and per-browser - a new Chrome profile or
incognito window saw an empty history)."""
import json
import os
import threading

_HISTORY_PATH = os.path.join(os.path.dirname(__file__), "history.jsonl")
_lock = threading.Lock()


def append(record: dict) -> None:
    with _lock:
        with open(_HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_all(limit: int = 200) -> list:
    if not os.path.exists(_HISTORY_PATH):
        return []
    with _lock:
        with open(_HISTORY_PATH, encoding="utf-8") as f:
            lines = f.readlines()
    records = [json.loads(line) for line in lines if line.strip()]
    records.reverse()  # newest first
    return records[:limit]


def get_many(ids: list) -> list:
    """Records with the given ids, in the order the ids were given
    (unknown ids are skipped)."""
    if not os.path.exists(_HISTORY_PATH):
        return []
    wanted = set(ids)
    found = {}
    with _lock:
        with open(_HISTORY_PATH, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                rec = json.loads(line)
                if rec.get("id") in wanted:
                    found[rec["id"]] = rec
    return [found[i] for i in ids if i in found]


def clear() -> None:
    with _lock:
        if os.path.exists(_HISTORY_PATH):
            os.remove(_HISTORY_PATH)
