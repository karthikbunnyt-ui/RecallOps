"""store.py - tiny JSON-file store for incident history and memory statistics.

Hindsight is the agent's MEMORY. This file is only a simple list of incidents
for the dashboard and history pages. If the file cannot be written (for example
on a read-only host) the app keeps working from memory for the current run.
"""
import json
import os
import threading
import uuid
from pathlib import Path

STORE_PATH = Path(os.getenv("RECALLOPS_STORE", Path(__file__).parent / "data" / "incidents_store.json"))
_lock = threading.RLock()
_state = None


def _empty():
    return {
        "incidents": [],
        "stats": {
            "remembered": 0,
            "retrieved": 0,
            "diagnoses": 0,
            "diagnoses_with_memory": 0,
            "successful_solutions": [],
            "failed_solutions": [],
            "seeded": False,
        },
    }


def _get():
    global _state
    if _state is None:
        base = _empty()
        try:
            saved = json.loads(STORE_PATH.read_text(encoding="utf-8"))
            base["incidents"] = saved.get("incidents", [])
            base["stats"].update(saved.get("stats", {}))
        except (OSError, ValueError):
            pass
        _state = base
    return _state


def _persist():
    try:
        STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = STORE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(_get(), indent=2), encoding="utf-8")
        tmp.replace(STORE_PATH)
    except OSError:
        pass


def all_incidents():
    with _lock:
        return [dict(i) for i in _get()["incidents"]]


def get_incident(incident_id):
    with _lock:
        for inc in _get()["incidents"]:
            if inc.get("incident_id") == incident_id:
                return dict(inc)
    return None


def create(builder):
    """Create a new incident. builder(incident_id) must return the record dict."""
    with _lock:
        # Hindsight outlives this local file, so IDs must remain unique after a restart.
        incident_id = f"INC-{uuid.uuid4().hex}"
        record = builder(incident_id)
        record["incident_id"] = incident_id
        _get()["incidents"].append(record)
        _persist()
        return dict(record)


def add_existing(record):
    """Add a record that already has an id (seed data). Returns False if it exists."""
    with _lock:
        if any(i.get("incident_id") == record["incident_id"] for i in _get()["incidents"]):
            return False
        _get()["incidents"].append(record)
        _persist()
        return True


def update(incident_id, **fields):
    with _lock:
        for inc in _get()["incidents"]:
            if inc.get("incident_id") == incident_id:
                inc.update(fields)
                _persist()
                return dict(inc)
    return None


def stats():
    with _lock:
        s = _get()["stats"]
        return {**s, "successful_solutions": list(s["successful_solutions"]), "failed_solutions": list(s["failed_solutions"])}


def bump(**counters):
    with _lock:
        s = _get()["stats"]
        for key, amount in counters.items():
            s[key] = s.get(key, 0) + amount
        _persist()


def add_solution(kind, text):
    """kind is 'successful' or 'failed'."""
    if not text or text == "Not recorded":
        return
    with _lock:
        key = f"{kind}_solutions"
        solutions = _get()["stats"][key]
        if text not in solutions:
            solutions.append(text)
            _persist()


def set_seeded(value=True):
    with _lock:
        _get()["stats"]["seeded"] = value
        _persist()
