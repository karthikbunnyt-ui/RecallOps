"""backend.py - the API that the RecallOps frontend talks to (FastAPI).

Endpoints
  POST /api/diagnose   Triage -> Recall (Hindsight) -> Diagnose (Groq)
  POST /api/resolve    Approve a fix, then record whether it worked (Learn -> Hindsight)
  GET  /api/incidents  Incident history and memory statistics
  POST /api/seed       Load sample past incidents into memory

Important: this prototype never changes real infrastructure. "approve" only
records the engineer's decision; the engineer applies the fix and then reports
whether it worked. That report is what gets saved to memory.
"""
import json
from datetime import datetime
from pathlib import Path
from typing import List, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

import agent
import memory
import store

SEED_PATH = Path(__file__).parent / "data" / "memory_seed.json"

app = FastAPI(title="RecallOps backend")


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _event(step, status="done"):
    return {"step": step, "status": status, "timestamp": _now()}


class DiagnoseRequest(BaseModel):
    service: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(min_length=1, max_length=5000)
    severity: str = "High"
    environment: str = "Development"
    logs: str = Field(min_length=1, max_length=20000)
    tags: List[str] = []
    use_memory: bool = True
    engineer: str = ""
    team: str = ""


class ResolveRequest(BaseModel):
    incident_id: str
    action_id: str = ""
    decision: Literal["approve", "reject", "worked", "failed"]
    engineer: str = ""
    note: str = Field(default="", max_length=2000)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/diagnose")
def diagnose(req: DiagnoseRequest):
    report = req.model_dump()
    try:
        result = agent.run_diagnosis(report, use_memory=req.use_memory)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Diagnosis failed: {e}")

    tri, past, diag = result["triage"], result["past"], result["diagnosis"]
    if not req.use_memory:
        retrieved = _event("Previous incidents retrieved", "skipped (memory off)")
    elif result["memory_error"]:
        retrieved = _event("Previous incidents retrieved", "failed (memory unavailable)")
    elif past:
        retrieved = _event("Previous incidents retrieved", f"done ({len(past)} relevant of {result['retrieved_count']} retrieved)")
    else:
        retrieved = _event("Previous incidents retrieved", "done (no relevant memories)")
    timeline = [
        _event("Incident received"),
        _event("Error logs analyzed"),
        retrieved,
        _event("Root cause identified or proposed"),
        _event("Resolution recommended"),
    ]

    def build(incident_id):
        plan = {**diag["resolution"], "action_id": f"act-{incident_id.lower()}"}
        return {
            "service": req.service.strip(), "title": req.title.strip(), "severity": req.severity,
            "environment": req.environment, "status": "Open", "created_at": _now(),
            "description": req.description.strip(), "logs": req.logs, "tags": req.tags,
            "summary": tri["summary"], "confirmed_facts": tri["confirmed_facts"],
            "error_explanation": tri["error_explanation"], "error_type": tri["error_type"],
            "root_cause": diag["root_cause"], "steps": diag["steps"], "resolution": plan,
            "memory_used": bool(diag["memory_matches"]), "engineer": req.engineer, "team": req.team,
            "timeline": timeline,
        }

    record = store.create(build)
    store.bump(diagnoses=1, diagnoses_with_memory=1 if diag["memory_matches"] else 0, retrieved=len(diag["memory_matches"]))
    return {
        "incident_id": record["incident_id"], "severity": record["severity"], "service": record["service"],
        "summary": record["summary"], "confirmed_facts": record["confirmed_facts"],
        "root_cause": record["root_cause"], "error_explanation": record["error_explanation"],
        "steps": record["steps"], "memory_used": bool(diag["memory_matches"]), "memory_matches": diag["memory_matches"],
        "resolution": record["resolution"], "timeline": timeline,
        "memory_error": result["memory_error"],
    }


@app.post("/api/resolve")
def resolve(req: ResolveRequest):
    inc = store.get_incident(req.incident_id)
    if not inc:
        raise HTTPException(status_code=404, detail="Unknown incident_id.")
    plan = inc.get("resolution") or {}
    timeline = list(inc.get("timeline") or [])

    # Allowlist check: only the action this backend proposed for this incident is accepted.
    if req.decision != "reject" and (not plan.get("action_id") or req.action_id != plan["action_id"]):
        raise HTTPException(status_code=400, detail="action_id does not match the action proposed for this incident.")

    if req.decision == "reject":
        timeline.append(_event("Engineer approval", "rejected"))
        store.update(req.incident_id, timeline=timeline)
        return {"status": "rejected", "message": "Resolution rejected. Nothing was changed.",
                "verification": {"status": "not run"}, "timeline": timeline}

    if req.decision == "approve":
        if inc.get("status") != "Open":
            raise HTTPException(status_code=409, detail=f"This incident is already '{inc.get('status')}'.")
        timeline += [
            _event("Engineer approval", "approved"),
            _event("Remediation executed", "manual (this prototype changes no real systems)"),
            _event("Service recovery verified", "waiting for the engineer to confirm"),
        ]
        store.update(req.incident_id, status="Fix approved", timeline=timeline)
        return {
            "status": "approved",
            "message": ("Approved. This prototype does not change real systems. Apply the fix yourself, "
                        "then tell the agent whether it worked so it can remember the outcome."),
            "verification": {"status": "pending"},
            "timeline": timeline,
        }

    # decision is "worked" or "failed": record the outcome in memory (the Learn step)
    if inc.get("status") != "Fix approved":
        raise HTTPException(status_code=409, detail="Approve the fix first, then report the outcome (once).")
    worked = req.decision == "worked"
    solution = plan.get("solution", "")
    saved, memory_error = True, None
    try:
        memory.remember_incident({
            "incident_id": inc["incident_id"], "service": inc["service"], "environment": inc["environment"],
            "title": inc["title"], "description": inc["description"], "logs": inc["logs"],
            "root_cause": inc.get("root_cause", ""), "worked": solution if worked else "",
            "failed": "" if worked else solution, "note": req.note,
            "outcome": "Resolved" if worked else "Not resolved",
        })
    except Exception as e:
        saved, memory_error = False, str(e)
    if saved:
        store.bump(remembered=1)
    store.add_solution("successful" if worked else "failed", solution)
    timeline.append(_event("Incident outcome remembered", "done" if saved else "failed"))
    for event in timeline:
        if event["step"] == "Service recovery verified":
            event["status"] = "confirmed by engineer" if worked else "engineer reported the fix did not work"
    store.update(req.incident_id, status="Resolved" if worked else "Unresolved", timeline=timeline)
    return {
        "status": "success",
        "message": ("Outcome saved to memory. Hindsight can take a few seconds to process it."
                    if saved else f"Outcome recorded here, but it could not be saved to memory: {memory_error}"),
        "memory_saved": saved,
        "verification": {"status": "passed" if worked else "failed"},
        "timeline": timeline,
    }


@app.get("/api/incidents")
def incidents():
    s = store.stats()
    rows = sorted(store.all_incidents(), key=lambda i: i.get("created_at", ""), reverse=True)
    return {
        "incidents": rows,
        "memory_stats": {
            "remembered": s["remembered"], "retrieved": s["retrieved"],
            "successful_solutions": s["successful_solutions"], "failed_solutions": s["failed_solutions"],
            "usage": {"diagnoses": s["diagnoses"], "diagnoses_that_used_memory": s["diagnoses_with_memory"]},
        },
    }


@app.post("/api/seed")
def seed(force: bool = False):
    if store.stats()["seeded"] and not force:
        return {"status": "already_seeded", "saved": 0, "message": "Sample history was already loaded."}
    items = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    saved_ids, errors = memory.remember_many(items)
    if not saved_ids:
        raise HTTPException(status_code=502, detail=f"Could not save to memory: {errors[0] if errors else 'unknown error'}")
    for item in items:
        if item["incident_id"] in saved_ids:
            record = {**item, "summary": item["description"], "tags": []}
            if store.add_existing(record):
                store.bump(remembered=1)
                store.add_solution("successful", item.get("worked", ""))
                store.add_solution("failed", item.get("failed", ""))
    store.set_seeded(True)
    note = f" {len(errors)} failed." if errors else ""
    return {"status": "ok", "saved": len(saved_ids),
            "message": f"Saved {len(saved_ids)} past incidents to memory.{note} Give Hindsight a few seconds to process them."}
