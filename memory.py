"""memory.py - everything that talks to Hindsight lives here.

remember_incident -> RETAIN  (the Learn step)
recall_similar    -> RECALL  (the Recall step)
"""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from hindsight_client import Hindsight

load_dotenv(Path(__file__).with_name('.env'))

BANK_ID = os.getenv("HINDSIGHT_BANK_ID", "recallops-incidents")


def get_client():
    base_url = os.getenv("HINDSIGHT_BASE_URL", "http://localhost:8888")
    api_key = os.getenv("HINDSIGHT_API_KEY")
    if api_key:
        return Hindsight(base_url=base_url, api_key=api_key, timeout=90, max_attempts=1)
    return Hindsight(base_url=base_url, timeout=90, max_attempts=1)


def _narrative(inc):
    """Turn an incident into a plain-English paragraph that Hindsight can remember."""
    lines = [f"Incident {inc.get('incident_id', '')} on service {inc.get('service', 'unknown')} "
             f"({inc.get('environment', 'unknown')} environment)."]
    for label, key in [
        ("Title", "title"),
        ("Description", "description"),
        ("Error logs", "logs"),
        ("Root cause", "root_cause"),
        ("Original AI hypothesis (unconfirmed)", "suspected_root_cause"),
        ("Fix that WORKED", "worked"),
        ("Fix that FAILED", "failed"),
        ("Engineer notes", "note"),
    ]:
        value = str(inc.get(key) or "").strip()
        if value:
            lines.append(f"{label}: {value[:1500]}")
    lines.append(f"Outcome: {inc.get('outcome', 'Unknown')}.")
    return "\n".join(lines)


def remember_incident(inc):
    """LEARN step: store a finished incident so the agent can recall it later."""
    incident_id = str(inc.get('incident_id') or '').strip()
    if not incident_id:
        raise ValueError('An incident_id is required to save memory.')
    metadata = {key: str(inc.get(key) or '')[:2000] for key in
                ('incident_id', 'service', 'title', 'root_cause', 'worked', 'failed', 'outcome')}
    kind = inc.get('kind', 'incident')
    with get_client() as client:
        saved = client.retain(
            bank_id=BANK_ID, content=_narrative(inc),
            context='Synthetic setup probe' if kind == 'setup_probe' else 'Incident resolution reported by an engineer',
            document_id=incident_id, metadata=metadata,
            tags=['recallops', kind], retain_async=False,
        )
        if not getattr(saved, 'success', False) or getattr(saved, 'var_async', False):
            raise RuntimeError('Hindsight did not confirm completed memory ingestion. Please retry.')
    return incident_id


def remember_many(incidents, workers=4):
    """Save several incidents in parallel. Returns (saved_ids, errors)."""
    saved, errors = [], []

    def one(inc):
        remember_incident(inc)
        return inc["incident_id"]

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [(inc, pool.submit(one, inc)) for inc in incidents]
        for inc, future in futures:
            try:
                saved.append(future.result())
            except Exception as e:
                errors.append(f"{inc['incident_id']}: {type(e).__name__}. Check Hindsight connectivity and retry.")
    return saved, errors


def _to_text(item):
    """Turn one recall result into a plain string, whatever shape it has."""
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        return item.get("text") or item.get("content") or str(item)
    return getattr(item, "text", None) or getattr(item, "content", None) or str(item)


def recall_evidence(query, limit=5, kind='incident'):
    """Retrieve real source IDs and text; setup probes are isolated from incidents."""
    with get_client() as client:
        response = client.recall(bank_id=BANK_ID, query=query[:1200], budget='mid',
                                 max_tokens=3000, types=['world', 'experience'],
                                 tags=['recallops', kind], tags_match='all_strict')
    results = response.get("results", []) if isinstance(response, dict) else getattr(response, "results", response)
    evidence = []
    for item in results or []:
        def field(key, default=None):
            return item.get(key, default) if isinstance(item, dict) else getattr(item, key, default)
        text = _to_text(item).strip()
        if text:
            evidence.append({'memory_id': field('id', ''), 'document_id': field('document_id', ''),
                             'text': text, 'metadata': field('metadata', {}) or {}})
        if len(evidence) >= limit:
            break
    return evidence


def recall_similar(query, limit=5):
    """Compatibility helper for callers that only need the recalled text."""
    return [item['text'] for item in recall_evidence(query, limit)]
