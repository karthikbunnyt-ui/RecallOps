# Demo script (about 2 minutes)

## Before recording
1. Fill in `.env`, run `python test_memory.py` (must print RECALL WORKS), then `streamlit run app.py`.
2. Settings → make sure **Demo mode is OFF** → **Load sample history into memory**. Wait about 30 seconds.
3. Rehearse the whole flow 3 times. Hindsight needs a few seconds to process new memories, so pause briefly before the "second time" step.

## Script

**0:00 The problem (10s)**
"It's 2 AM, production is down, and the fix is buried in someone's old chat thread. RecallOps is an on-call agent that remembers every incident."

**0:10 Dashboard (10s)**
Show the Dashboard: "Here's our team's incident history, already in the agent's memory."

**0:20 Before memory (20s)**
New Incident → pick **Database connection timeout** (orders-api). Turn **Use Hindsight memory OFF** → Analyze.
"Without memory it gives generic troubleshooting."

**0:40 After memory (30s)**
Turn memory ON → Analyze.
"Now it recalls a past orders-api incident: raising the pool from 20 to 50 worked, and restarting the service failed. It tells us what to do and what to avoid."

**1:10 Teach it something new (25s)**
Pick **Payment gateway timeout** (no history) → Analyze. Point out "Memory used: No".
Click **Approve fix**, confirm, then **The fix worked** with a note like "Enabled the circuit breaker".
"The engineer decides, and the outcome goes into memory."

**1:35 The learning moment (20s)**
Wait ~15 seconds. Submit a similar payment timeout (edit the log to 12000ms) → Analyze.
"Same kind of incident, and now it recalls our own fix."

**1:55 Close (10s)**
Open Memory Insights: "Hindsight memory is the core: retain, recall, and an agent that improves with every incident."
