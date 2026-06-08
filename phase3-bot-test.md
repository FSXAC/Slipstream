# Phase 3 — Bot Interaction Tests

Run these after the bot is live. Each test is self-contained.
Use the DB verification commands to confirm state independently of what the bot replies.

**DB inspection shortcut:**
```bash
sqlite3 slipstream.db "SELECT title, status, energy_score, estimated_minutes, constraints FROM tasks ORDER BY created_at DESC LIMIT 10;"
```

---

## Before each test: clear state

```bash
sqlite3 slipstream.db "DELETE FROM tasks;"
```

---

## 3.2 — Energy Scoring

### Test A: Low-effort task
Send to bot:
```
Pay Mastercard
```
**Expected reply:** `Got it: *Pay Mastercard*` with `⚡ energy 1` (or 2 at most) and an estimated minutes.

**Verify:**
```bash
sqlite3 slipstream.db "SELECT title, status, energy_score, estimated_minutes FROM tasks WHERE title='Pay Mastercard';"
```
Pass: `energy_score` is 1 or 2, `status` is `backlog`.

---

### Test B: High-effort task
Send to bot:
```
Gym session
```
**Expected reply:** `Got it: *Gym session*` with `⚡ energy 5`.

**Verify:**
```bash
sqlite3 slipstream.db "SELECT title, energy_score, estimated_minutes FROM tasks WHERE title='Gym session';"
```
Pass: `energy_score` is 5.

---

### Test C: API fallback (task still captured when API key is bad)
This tests that the bot captures tasks even when the Claude API is unavailable.

1. Edit `.env`: change `ANTHROPIC_API_KEY` to `sk-ant-INVALID`
2. Restart the bot: kill the process and re-run `python -m bot.bot`
3. Send to bot:
   ```
   Buy milk
   ```
4. **Expected reply:** `Got it: *Buy milk*` with `⚡ energy TBD` (no score)
5. **Verify:** `sqlite3 slipstream.db "SELECT title, status, energy_score FROM tasks WHERE title='Buy milk';"` → `status=backlog`, `energy_score` is empty/NULL
6. Restore `ANTHROPIC_API_KEY` and restart the bot

Pass: task is saved and in backlog even with a broken API key. The "TBD" label shows graceful fallback.

> **What "still saved" means:** The task is written to SQLite on the Mac Mini the moment your Telegram message arrives, before any API call is made. The bot is running on your Mac Mini, not on Telegram's servers. If the Anthropic API is down, the task still lands in the database — you just don't get energy metadata.

---

## 3.3 — Task Decomposition

### Test A: Decomposable task
Send to bot:
```
breakdown: Clean the whole apartment
```
**Expected reply:**
```
Broken into N tasks:
1. Clean kitchen
2. Vacuum living room
3. Clean bathroom
...
```
(Exact subtasks vary; 2–5 is correct.)

**Verify:**
```bash
sqlite3 slipstream.db "SELECT title, status, energy_score, parent_id FROM tasks ORDER BY created_at DESC LIMIT 10;"
```
Pass:
- Parent task `Clean the whole apartment` has `status=cancelled`
- 2–5 subtask rows exist with `status=backlog`, each with `parent_id` matching the parent's ID
- Each subtask has a non-NULL `energy_score` (this is new — subtasks are now scored at capture time)



NOTE: Decomposition now requires explicit `breakdown:` prefix — this edge case is
resolved. Without the prefix the task is captured atomically and dedup runs normally.
If the user sends `breakdown:` for a task that duplicates an existing breakdown,
they'll get two sets of subtasks — acceptable since the intent was explicit.

---

### Test B: Atomic task is not decomposed
Send to bot:
```
Buy oat milk
```
**Expected reply:** `Got it: *Buy oat milk*` with energy score. No subtask list.

**Verify:**
```bash
sqlite3 slipstream.db "SELECT title, status, parent_id FROM tasks WHERE title='Buy oat milk';"
```
Pass: `status=backlog`, `parent_id` is empty/NULL.

---

## 3.4 — Deduplication

**Important:** Use tasks that are clearly atomic (won't be decomposed) and clearly synonymous. "Clean the apartment" is too broad and may decompose. Use the pairs below exactly.

### Test A: Merge (keep existing)

1. Clear the DB: `sqlite3 slipstream.db "DELETE FROM tasks;"`
2. Send to bot:
   ```
   Pay Mastercard bill
   ```
   Wait for the "Got it" reply and confirm it's in backlog:
   ```bash
   sqlite3 slipstream.db "SELECT title, status FROM tasks;"
   ```
3. Send to bot:
   ```
   Pay the Mastercard
   ```
4. **Expected reply:** A message saying it's similar to *Pay Mastercard bill* with three buttons:
   - `Merge (keep existing)`
   - `Keep both`
   - `Replace`


5. Tap **Merge (keep existing)**
6. **Expected:** Message updates to confirm merge.

**Verify:**
```bash
sqlite3 slipstream.db "SELECT title, status FROM tasks;"
```
Pass: `Pay Mastercard bill` has `status=backlog`. `Pay the Mastercard` has `status=cancelled`. Only one active task.

---

### Test B: Keep both

1. Clear: `sqlite3 slipstream.db "DELETE FROM tasks;"`
2. Send: `Pay Mastercard bill` → wait for "Got it"
3. Send: `Pay the Mastercard`
4. Tap **Keep both**

**Verify:**
```bash
sqlite3 slipstream.db "SELECT title, status FROM tasks;"
```
Pass: Both tasks have `status=backlog`.

---

### Test C: Replace

1. Clear: `sqlite3 slipstream.db "DELETE FROM tasks;"`
2. Send: `Pay Mastercard bill` → wait for "Got it"
3. Send: `Pay the Mastercard`
4. Tap **Replace**

**Verify:**
```bash
sqlite3 slipstream.db "SELECT title, status FROM tasks;"
```
Pass: `Pay Mastercard bill` has `status=cancelled`. `Pay the Mastercard` has `status=backlog`.

---

### Test D: No duplicate detected (different targets)

1. Clear: `sqlite3 slipstream.db "DELETE FROM tasks;"`
2. Send: `Call the dentist`
3. Send: `Call the doctor`
4. **Expected:** Both get normal "Got it" replies with no dedup keyboard.

**Verify:**
```bash
sqlite3 slipstream.db "SELECT title, status FROM tasks;"
```
Pass: Both have `status=backlog`.

---

### Troubleshooting: if dedup keyboard doesn't appear for tests A–C

Check the bot logs:
```bash
tail -50 logs/bot.log
```
Look for lines containing `triage.check_duplicate`. If the line says `→ unique` for a clearly synonymous pair, the model wasn't confident. Try the pair:
```
Call the dentist
Phone the dentist
```
These are the most unambiguous synonym pair. If dedup still doesn't trigger, there may be a prompt issue — report it with the exact log output.

---

## 3.5 — Constraint Enrichment

### Test A: Business-hours constraint via inline tag

1. Send to bot:
   ```
   Call the insurance company [biz]
   ```
2. **Expected reply:** `Got it: *Call the insurance company*` with `⚠️ Mon–Fri 9am–5pm`. Note the tag is stripped from the stored title.
3. **Verify the constraint was saved:**
   ```bash
   sqlite3 slipstream.db "SELECT title, constraints FROM tasks WHERE title='Call the insurance company';"
   ```
   Pass: `constraints` column contains `{"type": "business_hours", ...}` and `title` has no `[biz]`.

**Other tag examples to test:**
- `Call Vancouver office [biz: 8am-4pm PT]` → custom note
- `Groceries run [weekend]` → weekend_only
- `Call dentist [weekday]` → weekday_only
- `Call Tokyo team [hours: 7am-3pm PT]` → custom_window

---

### Test B: Personal task has no constraint

Send to bot:
```
Go for a run
```
**Verify:**
```bash
sqlite3 slipstream.db "SELECT title, constraints FROM tasks WHERE title='Go for a run';"
```
Pass: `constraints` is NULL/empty.

---

### Test C: Weekend deferral (simulate without waiting for Saturday)

Run this Python snippet directly to test the morning agent's weekend logic:
```bash
source .venv/bin/activate
python - <<'EOF'
from datetime import date
import sqlite3
from db.init import get_connection
from db.queries import create_task
from db.models import Task
from agents.morning import _run_with_conn

# Use a temp in-memory DB for this test
conn = get_connection()
biz = Task(title='Call bank', energy_score=1, status='backlog',
           constraints={"type": "business_hours", "note": "Mon–Fri 9am–5pm"})
plain = Task(title='Buy groceries', energy_score=1, status='backlog')

from db.queries import create_task
create_task(conn, biz)
create_task(conn, plain)
conn.commit()

class FakePrinter:
    def text(self, s): print(s)
    def cut(self): print("---CUT---")
    def close(self): pass

SATURDAY = date(2026, 6, 6)
print("=== Saturday run ===")
_run_with_conn(conn, _printer=FakePrinter(), today=SATURDAY)

from db.queries import list_tasks_by_status
printed = list_tasks_by_status(conn, 'printed')
print(f"Printed: {[t.title for t in printed]}")
print("Pass if 'Buy groceries' printed and 'Call bank' NOT printed")
conn.close()
EOF
```
Pass: output shows "Buy groceries" printed, "Call bank" not printed.

---

## 3.6 — Priority Scoring

### Test A: Urgent prefix scores high

```bash
sqlite3 slipstream.db "DELETE FROM tasks;"
```

Send to bot:
```
urgent: submit tax return
```
(No `breakdown:` prefix — this should be captured as a single atomic task.)
Wait for "Got it" reply. Then trigger the nightly rescore:
```bash
source .venv/bin/activate
python - <<'EOF'
from db.init import get_connection
from agents.evening import _run_timeout_with_conn
conn = get_connection()
_run_timeout_with_conn(conn)
conn.commit()
conn.close()
print("Rescore done")
EOF
```
**Verify:**
```bash
sqlite3 slipstream.db "SELECT title, priority_score FROM tasks WHERE status='backlog';"
```
Pass: `priority_score` ≥ 10.0 for the urgent task.

NOTE: Previously this decomposed unexpectedly. Fixed — decomposition now requires explicit `breakdown:` prefix, so `urgent:` tasks are always captured atomically.

---

### Test B: High-carryover task ranks above fresh task

1. Insert two tasks and simulate carryovers:
```bash
sqlite3 slipstream.db "DELETE FROM tasks;"
```
Send:
```
Buy dog food
```
Then manually set carryover count in DB:
```bash
sqlite3 slipstream.db "UPDATE tasks SET carryover_count=3 WHERE title='Buy dog food';"
```
Send:
```
Take out recycling
```
Trigger rescore (same script as Test A), then:
```bash
sqlite3 slipstream.db "SELECT title, carryover_count, priority_score FROM tasks WHERE status='backlog' ORDER BY priority_score DESC;"
```
Pass: `Buy dog food` has higher `priority_score` than `Take out recycling`.

---

## 3.7 — Stale Task Review

### Test A: Stale task surfaces in evening send

Insert a stale task (created 15 days ago):
```bash
sqlite3 slipstream.db "DELETE FROM tasks;"
sqlite3 slipstream.db "INSERT INTO tasks (id, title, status, source, created_at, carryover_count) VALUES (lower(hex(randomblob(4)))||'-'||lower(hex(randomblob(2)))||'-'||lower(hex(randomblob(2)))||'-'||lower(hex(randomblob(2)))||'-'||lower(hex(randomblob(6))), 'Old dentist reminder', 'backlog', 'test', datetime('now', '-15 days'), 0);"
```
Trigger the evening send manually:
```bash
source .venv/bin/activate
python - <<'EOF'
from agents.evening import run_send
from db.init import get_connection

received = []
run_send(_stale_sender=received.append, _conn=get_connection())
print(f"Stale tasks surfaced: {[t.title for t in received[0]]}" if received else "None surfaced")
EOF
```
Pass: output shows `Old dentist reminder` in the surfaced list.

To actually send the Telegram message, run the full evening agent:
```bash
python agents/evening.py
```
Pass: you receive a Telegram message with **Keep** and **Delete** buttons for `Old dentist reminder`.

---

### Test B: Keep resets age, task stops surfacing

1. Set up stale task as in Test A (or use the live bot trigger)
2. Tap **Keep** on the Telegram message
3. **Expected:** Message updates to "Kept: *Old dentist reminder* — age reset."
4. **Verify:**
   ```bash
   sqlite3 slipstream.db "SELECT title, created_at FROM tasks WHERE title='Old dentist reminder';"
   ```
   Pass: `created_at` is today's date (not 15 days ago).
5. Trigger evening send again:
   ```bash
   python agents/evening.py
   ```
   Pass: **no** stale review message appears (task was refreshed).

---

### Test C: Delete cancels the task

1. Set up stale task (repeat insertion command above)
2. Trigger evening send (run `python agents/evening.py`)
3. Tap **Delete**
4. **Expected:** Message updates to "Deleted: *Old dentist reminder*"
5. **Verify:**
   ```bash
   sqlite3 slipstream.db "SELECT title, status FROM tasks WHERE title='Old dentist reminder';"
   ```
   Pass: `status=cancelled`.

---

## Phase 3 Smoke Test

This is the end-to-end test for all of Phase 3 together.

1. Clear the DB: `sqlite3 slipstream.db "DELETE FROM tasks;"`

2. Send to bot:
   ```
   breakdown: Sort out finances and clean the whole apartment
   ```
   **Expected:** Reply lists 4–6 subtasks, each with a title. No "Got it" — just the subtask list.

3. **Verify subtasks have energy scores:**
   ```bash
   sqlite3 slipstream.db "SELECT title, status, energy_score FROM tasks ORDER BY created_at DESC LIMIT 10;"
   ```
   Pass: parent is `cancelled`; subtasks are `backlog` each with a non-NULL `energy_score`.

4. Send a business-hours task with inline tag:
   ```
   Call the accountant [biz]
   ```
   **Verify constraint saved:**
   ```bash
   sqlite3 slipstream.db "SELECT title, constraints FROM tasks WHERE title='Call the accountant';"
   ```
   Pass: `constraints` contains `business_hours`.

5. Simulate a Saturday morning run and confirm the accountant call is deferred:
   ```bash
   source .venv/bin/activate
   python - <<'EOF'
   from datetime import date
   from db.init import get_connection
   from db.queries import list_tasks_by_status
   from agents.morning import _run_with_conn

   class FakePrinter:
       def text(self, s): print(s)
       def cut(self): print("---")
       def close(self): pass

   conn = get_connection()
   SATURDAY = date(2026, 6, 6)
   _run_with_conn(conn, _printer=FakePrinter(), today=SATURDAY)
   printed = [t.title for t in list_tasks_by_status(conn, 'printed')]
   print("Printed:", printed)
   conn.close()
   EOF
   ```
   Pass: `Call the accountant` not in the printed list; finance/cleaning subtasks are.

6. Run the nightly rescore:
   ```bash
   python - <<'EOF'
   from db.init import get_connection
   from agents.evening import _run_timeout_with_conn
   conn = get_connection()
   _run_timeout_with_conn(conn)
   conn.commit()
   conn.close()
   EOF
   ```
   **Verify scores were written:**
   ```bash
   sqlite3 slipstream.db "SELECT title, priority_score FROM tasks WHERE status='backlog' ORDER BY priority_score DESC NULLS LAST;"
   ```
   Pass: all backlog tasks have a `priority_score`.

NOTE: 0.0 is correct for fresh tasks with no urgency prefix, due date, or carryover history. The morning agent treats equal-priority tasks as interchangeable and fills slots by energy budget. This is expected behavior.