"""agent.py - the orchestrator: Triage -> Recall -> Diagnose (Learn happens in backend.py)."""
from llm import ask_json
from memory import recall_similar
from prompts import TRIAGE_SYSTEM, DIAGNOSE_SYSTEM, RELEVANCE_SYSTEM


def _s(value, default="Not provided"):
    text = str(value).strip() if value not in (None, "") else ""
    return text or default


def _list(value, limit=6):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if str(v).strip()][:limit]


def format_report(report):
    return (
        f"Service: {report['service']}\n"
        f"Title: {report['title']}\n"
        f"Severity: {report['severity']}\n"
        f"Environment: {report['environment']}\n"
        f"Description: {report['description'][:2000]}\n"
        f"Tags: {', '.join(report.get('tags') or []) or 'none'}\n"
        f"Error logs:\n{report['logs'][:6000]}"
    )


def triage(report):
    """Step 1: read the incident."""
    data = ask_json(TRIAGE_SYSTEM, format_report(report))
    return {
        "summary": _s(data.get("summary"), report["description"][:200]),
        "confirmed_facts": _list(data.get("confirmed_facts")),
        "error_explanation": _s(data.get("error_explanation")),
        "error_type": _s(data.get("error_type"), "unknown"),
    }


def recall(report, tri):
    """Step 2: ask memory for similar past incidents."""
    query = f"{report['service']} {tri['error_type']}: {tri['summary']} {report['logs'][:300]}"
    return recall_similar(query)


def filter_relevant(report, tri, candidates):
    if not candidates:
        return []
    import json
    payload = json.dumps({"report": format_report(report), "error_type": tri["error_type"],
                          "candidates": [{"index": i, "text": t} for i, t in enumerate(candidates)]})
    result = ask_json(RELEVANCE_SYSTEM, payload)
    indices = result.get("relevant_indices", [])
    if not isinstance(indices, list):
        return []
    return [t for i, t in enumerate(candidates) if any(type(j) is int and j == i for j in indices)]


def _match(item, number):
    if not isinstance(item, dict):
        return None
    return {
        "incident_id": _s(item.get("incident_id"), f"Memory item {number}"),
        "description": _s(item.get("description"), "Not recorded"),
        "root_cause": _s(item.get("root_cause"), "Not recorded"),
        "resolution": _s(item.get("resolution"), "Not recorded"),
        "outcome": _s(item.get("outcome"), "Unknown"),
        "worked": _s(item.get("worked"), "Not recorded"),
        "failed": _s(item.get("failed"), "Not recorded"),
        "relevance": _s(item.get("relevance"), "Not recorded"),
    }


def diagnose(report, tri, past):
    """Step 3: suggest a fix, using the recalled cases."""
    if past:
        memory_block = "\n\n".join(f"Past incident {i + 1}:\n{text}" for i, text in enumerate(past))
    else:
        memory_block = "No similar past incidents found."
    user_message = (
        f"INCIDENT REPORT:\n{format_report(report)}\n\n"
        f"TRIAGE SUMMARY: {tri['summary']}\nERROR TYPE: {tri['error_type']}\n\n"
        f"PAST SIMILAR INCIDENTS:\n{memory_block}"
    )
    data = ask_json(DIAGNOSE_SYSTEM, user_message)
    res = data.get("resolution") if isinstance(data.get("resolution"), dict) else {}
    matches = []
    if past:  # never show memory matches that were not actually recalled
        raw = data.get("memory_matches") if isinstance(data.get("memory_matches"), list) else []
        matches = [m for m in (_match(x, n) for n, x in enumerate(raw, 1)) if m][:3]
    return {
        "root_cause": _s(data.get("root_cause")),
        "steps": _list(data.get("steps")),
        "memory_matches": matches,
        "resolution": {
            "solution": _s(res.get("solution"), "Investigate manually using the troubleshooting steps."),
            "steps": _list(res.get("steps")),
            "expected_outcome": _s(res.get("expected_outcome")),
            "risks": _s(res.get("risks")),
        },
    }


def run_diagnosis(report, use_memory=True):
    """Run steps 1-3. Returns everything the backend needs."""
    tri = triage(report)
    past, memory_error = [], None
    retrieved_count = 0
    if use_memory:
        try:
            candidates = recall(report, tri)
            retrieved_count = len(candidates)
            past = filter_relevant(report, tri, candidates)
        except Exception as e:  # Hindsight down or bad key: keep going without memory
            memory_error = str(e)
    return {
        "triage": tri,
        "past": past,
        "retrieved_count": retrieved_count,
        "memory_error": memory_error,
        "diagnosis": diagnose(report, tri, past),
    }
