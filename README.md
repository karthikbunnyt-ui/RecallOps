# RecallOps: an incident response agent that remembers

Built for **Hack With Hyderabad 4.0** (Hindsight memory challenge).

RecallOps is an AI on-call assistant. An engineer submits a production incident,
and the agent diagnoses it using **what the team learned from past incidents**:
which fixes worked, and which ones failed. After each incident the engineer
reports the outcome, and the agent remembers it for next time.

**Stack:** Hindsight (memory) · Groq `openai/gpt-oss-120b` (LLM) · FastAPI (backend) · Streamlit (frontend)

## How it works

```
Engineer ──► Streamlit UI (app.py) ──► FastAPI backend (backend.py)
                                              │
                                        agent.py (orchestrator)
                       ┌───────────┬──────────┴───────────┬───────────┐
                  1 Triage     2 Recall              3 Diagnose     4 Learn
                  Groq LLM   Hindsight recall         Groq LLM    Hindsight retain
```

1. **Triage:** the LLM reads the incident and extracts confirmed facts and an error type.
2. **Recall:** the agent asks Hindsight for similar past incidents.
3. **Diagnose:** the LLM proposes a root cause (always labelled a hypothesis) and a fix, preferring past fixes that worked and warning about ones that failed.
4. **Learn:** the engineer approves the fix, applies it, and reports whether it worked. The outcome is saved to Hindsight.

## How Hindsight memory is used

| Step | Hindsight call | Code |
|------|----------------|------|
| Recall | `client.recall(bank_id, query)` | `memory.py → recall_similar` |
| Learn | `client.retain(bank_id, content, context)` | `memory.py → remember_incident` |

Every incident is saved as a short written record: service, environment, error
logs, root cause, **what worked** and **what failed**. Recall is based on the
triage summary and error type, so a new error on a *different service* can still
find past incidents with the same root cause.

**Before vs after memory:** the "Use Hindsight memory" toggle on the New Incident
page lets you show the generic answer and then the memory-backed answer for the
same incident. The Memory Insights page shows what the agent has learned.

## Safety choices

- **Human approval is always required.** The agent proposes; the engineer decides.
- **This prototype never changes real systems.** Approving a fix records the decision. The engineer applies the fix and then reports the outcome, so the memory only learns from outcomes a human confirmed.
- The backend only accepts the `action_id` it generated for that incident (an allowlist). It never runs text sent by the client.
- Logs and memories are treated as untrusted data in the prompts.
- If Hindsight is unreachable, diagnosis still works and the UI says memory was not used.

## Run it locally

You need Python 3.10+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill in GROQ_API_KEY, HINDSIGHT_API_KEY, HINDSIGHT_BASE_URL
python test_memory.py       # should print RECALL WORKS
streamlit run app.py
```

`streamlit run app.py` also starts the backend (on port 8000) inside the same
process. With both keys set, the app starts in **live mode**; without them it
starts in **demo mode** with pre-written sample data. You can switch in Settings.

First time in live mode: open **Settings → Load sample history into memory**
(loads 7 past incidents), wait a few seconds, then try the New Incident page.

To run the backend separately: `uvicorn backend:app --port 8000`, then set
`RECALLOPS_API_URL=http://localhost:8000` before starting Streamlit.

## Deploy (Streamlit Community Cloud)

1. Push this repo to GitHub (check that `.env` is not included).
2. On share.streamlit.io create an app from the repo with `app.py` as the main file.
3. In the app's **Secrets**, add:
   ```toml
   GROQ_API_KEY = "..."
   HINDSIGHT_API_KEY = "..."
   HINDSIGHT_BASE_URL = "..."
   HINDSIGHT_BANK_ID = "recallops-incidents"
   ```
4. Open the live link in a private window, go to Settings and load the sample history.

Note: the incident list is saved in a local file that resets when the host restarts;
the agent's memory itself lives in Hindsight and is not affected.

## API

| Endpoint | Purpose |
|---|---|
| `POST /api/diagnose` | Triage, recall, diagnose. Returns the diagnosis, memory matches and a resolution plan |
| `POST /api/resolve` | `decision`: `approve`, `reject`, `worked` or `failed`. `worked`/`failed` saves the outcome to memory |
| `GET /api/incidents` | Incident history and memory statistics |
| `POST /api/seed` | Load sample past incidents into memory |

## Project structure

```
app.py            Streamlit frontend (dashboard, new incident, history, memory insights, settings)
backend.py        FastAPI endpoints
agent.py          Orchestrator: triage -> recall -> diagnose
memory.py         Hindsight retain / recall
llm.py            Groq client with retries and JSON parsing
prompts.py        LLM prompts
store.py          Small JSON file for incident history and statistics
test_memory.py    Save + recall smoke test
data/             sample_incidents.json (demo mode), memory_seed.json (sample history)
```

## Team
- Member 1: Backend 
- Member 2: Frontend + demo (RecallOps UI)
- member 3: AI (agent, memory, API)

## Roadmap
Connect real remediation runners behind the allowlist, add DNS/WAF/API gateway and rate limiting, and pull incidents from monitoring tools automatically.
