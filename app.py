"""RecallOps: frontend for an AI incident response agent.

Run with:  streamlit run app.py
This file only draws the UI and calls the backend. Hindsight and Groq live in the backend.
"""
import html
import json
import os
import socket
import threading
from pathlib import Path

import pandas as pd
import plotly.express as px
import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv()
st.set_page_config(page_title="RecallOps", layout="wide")


@st.cache_resource
def start_embedded_backend():
    """Run backend.py inside this app so one command (or one deployment) is enough.
    Skipped when RECALLOPS_API_URL points at a backend you run yourself."""
    if os.getenv("RECALLOPS_API_URL"):
        return "external backend"
    with socket.socket() as probe:
        probe.settimeout(0.3)
        if probe.connect_ex(("127.0.0.1", 8000)) == 0:
            return "backend already running"
    try:
        import uvicorn
        from backend import app as backend_app
    except Exception as error:  # missing packages: the app still works in demo mode
        return f"backend not started: {error}"
    server = uvicorn.Server(uvicorn.Config(backend_app, host="127.0.0.1", port=8000, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    return "backend started"


start_embedded_backend()

SEVERITIES = ["Critical", "High", "Medium", "Low"]
ENVIRONMENTS = ["Development", "Staging", "Production"]
COLORS = {"Critical": "#C05248", "High": "#C47F3A", "Medium": "#B5A04B", "Low": "#4F83B8"}
PAGES = ["Dashboard", "New Incident", "Incident History", "Memory Insights", "Settings"]
INFO_PAGES = ["Privacy Policy", "Terms", "Refund Policy", "Contact"]
TIMELINE = [
    "Incident received", "Error logs analyzed", "Previous incidents retrieved",
    "Root cause identified or proposed", "Resolution recommended", "Engineer approval",
    "Remediation executed", "Service recovery verified", "Incident outcome remembered",
]

st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&display=swap');
html, body, .stApp, .stApp p, .stApp h1, .stApp h2, .stApp h3, .stApp label {font-family:'IBM Plex Sans',sans-serif;}
.block-container {padding-top:3.5rem; max-width:1200px;}
.panel {background:#162235; border:1px solid #263850; border-radius:10px; padding:14px 18px; margin-bottom:12px;}
.panel small {color:#93A6BF; display:block; margin-bottom:4px;}
.stat {border:1px solid #263850; border-radius:4px; padding:12px 16px; background:#111D30;}
.stat b {font-size:28px; font-weight:600; display:block;}
.stat span {color:#93A6BF; font-size:13px;}
.badge {display:inline-block; padding:4px 10px; border-radius:3px; background:#3A3018; color:#E5C477; font-size:12px; font-weight:600; letter-spacing:.06em;}
.stButton button, .stFormSubmitButton button {border-radius:6px;}
</style>""", unsafe_allow_html=True)


# ---------------------------------------------------------------- state and data
def init_state():
    defaults = {
        "page": "Dashboard", "demo": not (os.getenv("GROQ_API_KEY") and os.getenv("HINDSIGHT_API_KEY")), "analysis": None, "result": None,
        "decision": None, "incidents": None,
        "base_url": os.getenv("RECALLOPS_API_URL", "http://localhost:8000"),
        "engineer_saved": "", "team_saved": "",
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


@st.cache_data
def load_samples():
    path = Path(__file__).parent / "data" / "sample_incidents.json"
    return json.loads(path.read_text())["incidents"]


def api(method, endpoint, payload=None):
    """The only place that talks to the backend. Returns (data, error_message)."""
    url = st.session_state.base_url.rstrip("/") + endpoint
    try:
        response = requests.request(method, url, json=payload, timeout=(5, 60))
        response.raise_for_status()
        data = response.json()
    except requests.exceptions.Timeout:
        return None, "The backend took too long to respond."
    except requests.exceptions.ConnectionError:
        return None, f"Cannot reach the backend at {st.session_state.base_url}. Is it running?"
    except requests.exceptions.HTTPError:
        try:
            detail = response.json().get("detail")
        except Exception:
            detail = None
        suffix = f": {detail}" if isinstance(detail, str) else "."
        return None, f"The backend returned an error (HTTP {response.status_code}){suffix}"
    except (ValueError, requests.exceptions.RequestException):
        return None, "The backend sent an invalid response."
    if not isinstance(data, (dict, list)):
        return None, "The backend sent an unexpected response format."
    return data, None


def get_incidents(refresh=False):
    if st.session_state.demo:
        return load_samples()
    if st.session_state.incidents is None or refresh:
        data, error = api("GET", "/api/incidents")
        if error:
            st.error(error)
            return []
        rows = data.get("incidents", []) if isinstance(data, dict) else data
        if not isinstance(rows, list):
            st.error("Expected a list of incidents from the backend.")
            return []
        st.session_state.incidents = [r for r in rows if isinstance(r, dict)]
    return st.session_state.incidents


# ---------------------------------------------------------------- reusable UI
def esc(value):
    return html.escape(str(value if value not in (None, "") else "Not provided"))


def panel(label, value):
    st.markdown(f'<div class="panel"><small>{esc(label)}</small>{esc(value)}</div>', unsafe_allow_html=True)


def stats(items):
    for column, (label, value) in zip(st.columns(len(items)), items):
        column.markdown(f'<div class="stat"><b>{esc(value)}</b><span>{esc(label)}</span></div>', unsafe_allow_html=True)


def bullet_list(items, numbered=False):
    if not isinstance(items, list) or not items:
        st.caption("Not provided")
        return
    tag = "ol" if numbered else "ul"
    body = "".join(f"<li>{esc(i)}</li>" for i in items)
    st.markdown(f"<{tag}>{body}</{tag}>", unsafe_allow_html=True)


def demo_badge():
    if st.session_state.demo:
        st.markdown('<span class="badge">DEMO MODE: sample data, nothing is real or executed</span>', unsafe_allow_html=True)


def go(page):
    if page == "New Incident":
        st.session_state.update(analysis=None, result=None, decision=None)
        st.session_state["incident_form_version"] = st.session_state.get("incident_form_version", 0) + 1
    st.session_state.page = page


# ---------------------------------------------------------------- pages
def dashboard():
    st.title("Dashboard")
    rows = get_incidents()
    if not rows:
        st.info("No incidents to show yet.")
        return
    df = pd.DataFrame(rows).reindex(columns=["incident_id", "service", "title", "severity", "status", "created_at"])
    resolved = df.status.str.lower().eq("resolved")
    stats([("Total incidents", len(df)), ("Resolved", int(resolved.sum())),
           ("Open", int((~resolved).sum())), ("Critical", int(df.severity.eq("Critical").sum()))])
    st.write("")
    left, right = st.columns([3, 2])
    with left:
        st.subheader("Recent incident activity")
        st.dataframe(df.sort_values("created_at", ascending=False), hide_index=True, width="stretch")
        st.subheader("Recent resolution history")
        st.dataframe(df[resolved], hide_index=True, width="stretch")
    with right:
        st.subheader("Severity distribution")
        counts = df.severity.value_counts().reset_index()
        fig = px.bar(counts, x="count", y="severity", color="severity", color_discrete_map=COLORS, orientation="h")
        fig.update_layout(showlegend=False, height=230, margin=dict(l=0, r=0, t=10, b=0),
                          paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig)
        st.subheader("Service health")
        st.caption("Based on unresolved incidents in this list")
        for service, group in df.groupby("service"):
            count = int((~group.status.str.lower().eq("resolved")).sum())
            panel(service, f"{count} unresolved" if count else "No unresolved incidents")


def new_incident():
    st.title("New incident")
    samples = load_samples()
    options = samples if st.session_state.demo else [{}] + samples
    version = st.session_state.get("incident_form_version", 0)
    choice = st.selectbox("Sample incident" if st.session_state.demo else "Start from a sample (optional)",
                          options, format_func=lambda s: s.get("title", "Start blank"), key=f"sample_choice_{version}")
    with st.form("incident"):
        a, b = st.columns(2)
        sample = choice
        k = f"{sample.get('incident_id', 'live')}_{version}"
        service = a.text_input("Service name *", sample.get("service", ""), key=f"service{k}")
        title = b.text_input("Incident title *", sample.get("title", ""), key=f"title{k}")
        description = st.text_area("Description *", sample.get("description", ""), key=f"desc{k}")
        severity = a.selectbox("Severity", SEVERITIES, index=SEVERITIES.index(sample.get("severity", "High")), key=f"sev{k}")
        environment = b.selectbox("Environment", ENVIRONMENTS, index=ENVIRONMENTS.index(sample.get("environment", st.session_state.get("environment", "Development"))), key=f"env{k}")
        logs = st.text_area("Error logs *", sample.get("logs", ""), height=180, key=f"logs{k}")
        tags = st.text_input("Tags (optional, separated by commas)", key=f"tags{k}")
        use_memory = st.toggle("Use Hindsight memory", value=True, key=f"use_memory{k}")
        submitted = st.form_submit_button("Analyze Incident", type="primary")
    if not submitted:
        return
    required = {"Service name": service, "Incident title": title, "Description": description, "Error logs": logs}
    missing = [name for name, value in required.items() if not value.strip()]
    if missing:
        st.error("Please fill in: " + ", ".join(missing))
        return
    if st.session_state.demo:
        data = dict(sample)
        if not use_memory:
            data.update(memory_used=False, memory_matches=[])
    else:
        payload = {"service": service.strip(), "title": title.strip(), "description": description.strip(),
                   "severity": severity, "environment": environment, "logs": logs,
                   "tags": [t.strip() for t in tags.split(",") if t.strip()], "use_memory": use_memory,
                   "engineer": st.session_state.engineer_saved, "team": st.session_state.team_saved}
        with st.spinner("Analyzing incident..."):
            data, error = api("POST", "/api/diagnose", payload)
        if error:
            st.error(error)
            return
        if not isinstance(data, dict) or not data.get("incident_id"):
            st.error("The backend response has no incident_id.")
            return
        st.session_state.incidents = None
    st.session_state.update(analysis=data, result=None, decision=None)
    show_analysis()


def show_analysis():
    data = st.session_state.analysis
    st.divider()
    st.header("Sample diagnosis (pre-written)" if st.session_state.demo else "AI diagnosis")
    items = [("Incident ID", data.get("incident_id")), ("Severity", data.get("severity")),
             ("Affected service", data.get("service")), ("Memory used", "Yes" if data.get("memory_used") else "No")]
    if data.get("confidence") is not None:
        items.append(("Confidence", data["confidence"]))
    stats(items)
    st.write("")
    if data.get("memory_error"):
        st.warning("The memory lookup failed, so this diagnosis did not use past incidents. Details: " + str(data["memory_error"]))
    panel("Summary", data.get("summary"))
    a, b = st.columns(2)
    with a:
        st.subheader("Confirmed facts")
        bullet_list(data.get("confirmed_facts"))
    with b:
        st.subheader("Possible root cause (unconfirmed)")
        panel("Hypothesis", data.get("root_cause"))
    panel("Error explanation", data.get("error_explanation"))
    st.subheader("Troubleshooting steps")
    bullet_list(data.get("steps"), numbered=True)

    st.header("How RecallOps Learned From Previous Incidents")
    matches = data.get("memory_matches") or []
    if not matches:
        st.info("No memory matches were returned for this incident.")
    for match in matches if isinstance(matches, list) else []:
        if not isinstance(match, dict):
            continue
        with st.expander(f"{match.get('incident_id', 'Unknown ID')}: {match.get('description', 'Previous incident')}", expanded=True):
            x, y = st.columns(2)
            with x:
                panel("What happened previously", match.get("description"))
                panel("Root cause", match.get("root_cause"))
                panel("Previous resolution", match.get("resolution"))
                panel("Outcome", match.get("outcome"))
            with y:
                panel("What worked", match.get("worked"))
                panel("What failed", match.get("failed"))
                panel("Why it is relevant", match.get("relevance"))
                if match.get("similarity") is not None:
                    panel("Similarity score", match["similarity"])
    show_resolution(data)
    show_timeline(data)


@st.dialog("Confirm remediation")
def confirm_dialog(data, action_id):
    st.write(f"You are approving action `{action_id}` for incident `{data.get('incident_id')}`.")
    if st.session_state.demo:
        st.warning("Demo mode: no request will be sent and nothing will be executed.")
    if not st.session_state.demo:
        st.caption("No changes are made to your systems. You apply the fix yourself, then report whether it worked so the agent can learn.")
    if st.button("Confirm approval" if not st.session_state.demo else "Confirm and execute", type="primary"):
        if st.session_state.demo:
            st.session_state.result = {"demo": True}
        else:
            payload = {"incident_id": data["incident_id"], "action_id": action_id,
                       "decision": "approve", "engineer": st.session_state.engineer_saved}
            with st.spinner("Waiting for the backend to execute and verify..."):
                response, error = api("POST", "/api/resolve", payload)
            if error:
                response = {"error": error}
            elif not isinstance(response, dict):
                response = {"error": "The backend sent an unexpected response format."}
            st.session_state.result = response
            st.session_state.incidents = None
        st.session_state.decision = "approved"
        st.rerun()


def show_resolution(data):
    st.header("Recommended resolution")
    plan = data.get("resolution")
    if not isinstance(plan, dict):
        st.info("The backend did not return a resolution plan.")
        return
    panel("Recommended solution", plan.get("solution"))
    bullet_list(plan.get("steps"), numbered=True)
    a, b, c = st.columns(3)
    with a: panel("Expected outcome", plan.get("expected_outcome"))
    with b: panel("Potential risks", plan.get("risks"))
    with c: panel("Human approval", "Required (always enforced by this app)")

    decision, result = st.session_state.decision, st.session_state.result
    if decision == "rejected":
        st.warning("Resolution rejected. No action was executed.")
    elif decision == "approved":
        show_result(result or {})
    else:
        action_id = plan.get("action_id")
        if not action_id:
            st.info("No backend-approved action is attached to this plan, so it cannot be executed from here.")
        x, y, _ = st.columns([1, 1, 3])
        if x.button("Approve & Execute" if st.session_state.demo else "Approve fix", type="primary", disabled=not action_id):
            confirm_dialog(data, action_id)
        if y.button("Reject Resolution"):
            st.session_state.decision = "rejected"
            st.rerun()


def record_outcome(data, decision, note):
    plan = data.get("resolution") if isinstance(data.get("resolution"), dict) else {}
    payload = {"incident_id": data["incident_id"], "action_id": plan.get("action_id", ""),
               "decision": decision, "engineer": st.session_state.engineer_saved, "note": note}
    with st.spinner("Saving the outcome to memory..."):
        response, error = api("POST", "/api/resolve", payload)
    st.session_state.result = {"error": error} if error else response
    st.session_state.incidents = None
    st.rerun()


def show_result(result):
    if result.get("demo"):
        st.info("Demo mode: approval recorded in this browser session only. Nothing was executed or verified.")
    elif result.get("error"):
        st.error(f"{result['error']} Execution status is unknown. Check the backend before trying again.")
    else:
        verification = result.get("verification") if isinstance(result.get("verification"), dict) else {}
        panel("Status", result.get("status"))
        panel("Message", result.get("message"))
        panel("Verification status", verification.get("status"))
        if result.get("status") == "approved":
            note = st.text_input("What did you actually do? (optional)", key="outcome_note")
            x, y, _ = st.columns([1, 1, 3])
            if x.button("The fix worked", type="primary"):
                record_outcome(st.session_state.analysis, "worked", note)
            if y.button("The fix did not work"):
                record_outcome(st.session_state.analysis, "failed", note)
        elif result.get("status") == "success" and verification.get("status") == "passed":
            st.success("The engineer confirmed the fix worked. The outcome is saved to Hindsight memory so future incidents can learn from it.")
        else:
            st.warning("This incident is not confirmed as resolved.")
        if result.get("memory_saved") is False:
            st.warning("The outcome could not be saved to memory. See the message above.")


def show_timeline(data):
    st.header("Resolution timeline")
    events = data.get("timeline")
    result = st.session_state.result or {}
    if isinstance(result.get("timeline"), list):
        events = result["timeline"]
    known = {e.get("step"): e for e in events or [] if isinstance(e, dict)} if isinstance(events, list) else {}
    if st.session_state.demo:
        st.caption("Demo mode has no real timestamps.")
    for number, step in enumerate(TIMELINE, 1):
        event = known.get(step)
        detail = f"{event.get('status', 'reported')}  {event.get('timestamp', '')}" if event else "No backend update"
        a, b = st.columns([2, 3])
        a.write(f"{number}. {step}")
        b.caption(detail)


def history():
    st.title("Incident history")
    refresh = st.button("Refresh")
    rows = get_incidents(refresh)
    if not rows:
        st.info("No incidents to show.")
        return
    columns = ["incident_id", "service", "title", "severity", "root_cause", "status", "created_at"]
    df = pd.DataFrame(rows).reindex(columns=columns).fillna("Not provided")
    a, b, c = st.columns([2, 1, 1])
    query = a.text_input("Search")
    severity = b.multiselect("Severity", SEVERITIES)
    status = c.multiselect("Status", sorted(df.status.unique()))
    if query:
        df = df[df.astype(str).apply(lambda r: query.lower() in " ".join(r).lower(), axis=1)]
    if severity:
        df = df[df.severity.isin(severity)]
    if status:
        df = df[df.status.isin(status)]
    labels = ["Incident ID", "Service", "Title", "Severity", "Root cause", "Status", "Created"]
    st.dataframe(df.set_axis(labels, axis=1), hide_index=True, width="stretch")
    if df.empty:
        st.info("No incidents match these filters.")
        return
    selected = st.selectbox("Incident details", df.incident_id.tolist())
    record = next(r for r in rows if r.get("incident_id", "Not provided") == selected)
    for label, key in [("Description", "description"), ("Root cause", "root_cause"), ("Summary", "summary")]:
        panel(label, record.get(key))
    if record.get("logs"):
        st.code(record["logs"], language=None)


def memory_insights():
    st.title("Memory insights")
    if st.session_state.demo:
        matches = [m for r in load_samples() for m in r["memory_matches"]]
        info = {"remembered": len(matches), "retrieved": len(matches),
                "successful_solutions": [m["worked"] for m in matches],
                "failed_solutions": [m["failed"] for m in matches]}
        st.caption("All figures on this page are counted from the demo data file.")
    else:
        data, error = api("GET", "/api/incidents")
        if error:
            st.error(error)
            return
        info = data.get("memory_stats") if isinstance(data, dict) else None
        if not isinstance(info, dict):
            st.info("The backend has not returned memory_stats yet. No numbers are shown until it does.")
            return
    stats([("Incidents remembered", info.get("remembered", "Not provided")),
           ("Similar incidents retrieved", info.get("retrieved", "Not provided"))])
    a, b = st.columns(2)
    with a:
        st.subheader("Previously successful")
        bullet_list(info.get("successful_solutions"))
    with b:
        st.subheader("Previously failed")
        bullet_list(info.get("failed_solutions"))
    if info.get("usage"):
        st.subheader("Memory usage")
        st.json(info["usage"])
    st.subheader("Before and after memory")
    a, b = st.columns(2)
    with a: panel("Without memory", "The agent sees only the current error log and suggests general troubleshooting.")
    with b: panel("With memory", "The agent also sees similar past incidents, including which fixes worked and which failed.")


def settings():
    st.title("Settings")
    url = st.text_input("Backend base URL", st.session_state.base_url)
    demo = st.toggle("Demo mode", value=st.session_state.demo)
    if url != st.session_state.base_url or demo != st.session_state.demo:
        st.session_state.update(base_url=url, demo=demo, incidents=None, analysis=None, result=None, decision=None)
        st.rerun()
    if st.button("Test connection"):
        _, error = api("GET", "/api/incidents")
        if error:
            st.error(error)
        else:
            st.success("The backend responded.")
    if not st.session_state.demo:
        st.subheader("Memory")
        st.caption("Loads 7 past incidents (what worked and what failed) into Hindsight so the agent has history to recall.")
        if st.button("Load sample history into memory"):
            with st.spinner("Saving to Hindsight..."):
                seeded, seed_error = api("POST", "/api/seed")
            if seed_error:
                st.error(seed_error)
            else:
                st.success(seeded.get("message", "Done."))
                st.session_state.incidents = None


def info_page(name):
    st.title(name)
    st.caption("Draft. Review and complete the [placeholders] before a public launch.")
    text = {
        "Privacy Policy": "RecallOps sends the incident details and error logs you submit to our backend, which uses Hindsight (memory) and Groq (language model) to process them. Do not submit passwords, API keys or personal data. Retention period: [placeholder]. Deletion requests: [contact email].",
        "Terms": "RecallOps is a prototype provided as is. AI suggestions can be wrong. An engineer must review every recommendation before acting on it. Governing terms: [placeholder].",
        "Refund Policy": "RecallOps is currently free, so no payments are taken and no refunds apply. This policy will be updated before any paid plan launches.",
        "Contact": "Team: [team name]. Email: [contact email]. GitHub: [repository link].",
    }
    st.write(text[name])


# ---------------------------------------------------------------- layout
init_state()
with st.sidebar:
    st.title("RecallOps")
    st.caption("AI-powered incident response")
    for name in PAGES:
        st.button(name, on_click=go, args=(name,), width="stretch",
                  type="primary" if st.session_state.page == name else "secondary")
    st.divider()
    st.session_state.engineer_saved = st.text_input("Engineer name", st.session_state.engineer_saved)
    st.session_state.team_saved = st.text_input("Team name", st.session_state.team_saved)
    st.selectbox("Environment", ENVIRONMENTS, key="environment")
    st.caption("Backend: demo mode, not connected" if st.session_state.demo
               else "Backend: live mode. Use Settings to test the connection.")

demo_badge()
page = st.session_state.page
routes = {"Dashboard": dashboard, "New Incident": new_incident, "Incident History": history,
          "Memory Insights": memory_insights, "Settings": settings}
if page in routes:
    routes[page]()
    # Keep the last analysis on screen when Streamlit reruns (for example after Approve).
    if page == "New Incident" and st.session_state.analysis and not st.session_state.get("FormSubmitter:incident-Analyze Incident"):
        show_analysis()
else:
    info_page(page)

st.divider()
for column, name in zip(st.columns(4), INFO_PAGES):
    column.button(name, on_click=go, args=(name,), type="tertiary")
