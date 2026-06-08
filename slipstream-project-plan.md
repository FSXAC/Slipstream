# Slipstream — Project Plan
### Implementation Phases & Component Checklist

---

## Overview

Slipstream is built in four phases, each independently usable and testable before
moving to the next. The guiding principle: **get paper on the fridge as fast as
possible**, then layer intelligence on top.

```
Phase 1 — Foundation       SQLite + printer working, static slip output
Phase 2 — Telegram Bot     Capture, carry-over, and config via bot
Phase 3 — Intelligence     Triage agent, decomposition, constraint lookup
Phase 4 — Habits & Stacks  Quota tracking, habit stacking, pace nudges
```

Each phase has a clear "done" definition and a smoke test so you know when to
move on.

---

## Phase 1 — Foundation
**Goal: paper on the fridge from a hardcoded task list.**
Everything else depends on the printer working and SQLite holding state.
No AI, no Telegram. Just the core loop.

### 1.1 Hardware Setup
- [x] Purchase thermal receipt printer — Rongta RP820 with autocutter
- [ ] Assign static IP to Rongta RP820 on home router (reserve by MAC address) _(deferred — no Ethernet switch yet)_
- [ ] Confirm printer is reachable at static IP from mac mini (`ping <printer-ip>`) _(deferred)_
- [ ] Install `python-escpos` and confirm TCP connection on port 9100 _(network deferred; USB working)_
- [x] Print a test page via `python-escpos` USB driver
- [x] Measure printable width in characters at target font size — confirmed 42 chars at 80mm
- [x] Test autocutter trigger via ESC/POS `cut()` command

### 1.2 Mac Mini Setup (Daily Driver + Server)
- [x] Enable SSH remote login — port 22 confirmed listening
- [ ] Set sleep to Never — run `sudo pmset -a sleep 0` _(requires user: sudo password)_
- [x] Create project directory structure with `db/`, `agents/`, `bot/handlers/`, `config/`, `launchd/`, `tests/`, `logs/`
- [x] Create `.gitignore`, `requirements.txt`, `config/settings.py`; install all deps into `.venv/`
- [x] Initialise git repo, push to private remote
- [ ] Confirm launchd daemons survive reboot _(requires user: reboot + verify)_

### 1.3 SQLite Database ✓ Complete
- [x] Create `db/schema.sql` with all tables:
  - `tasks` (id, title, description, status, print_type, parent_id, source, created_at,
    due_date, last_printed, carryover_count, constraints, priority_score,
    **energy_score INTEGER 1–5**, **estimated_minutes INTEGER**)
  - `habits` (id, name, prints_as, quota, window, preferred_days, rest_days,
    nudge_threshold, show_progress, notes, active)
  - `habit_completions` (id, habit_id, completed_at, window_start)
  - `habit_stacks` (id, anchor_type, anchor_id, steps, active)
  - `recurring` (id, name, prints_as, due_date, recurrence, advance_days,
    priority, constraints, last_completed, active)
  - `print_log` (id, task_id, printed_at, slip_text, print_type, outcome)
  - `shopping_items` (id, title, added_at, purchased_at)
- [x] Write `db/init.py` — initialises DB if not present, runs migrations
- [x] Write `db/models.py` — typed data classes for each table
- [x] Write `db/queries.py` — CRUD helpers for all entities (48 tests passing)
- [x] **Migration:** add `energy_score` and `estimated_minutes` columns to existing `tasks` table
      (Phase 3 triage will populate these; Phase 1 can leave them NULL)
- [x] Seed DB with 3–5 hardcoded test tasks for formatter/printer smoke test (`db/init.py::seed_test_data`)

**Tests:** ✓ All passing (74 tests across `tests/`)
- [x] Insert a task, read it back, update status, delete it
- [x] Verify schema migrations run cleanly on fresh DB
- [x] Verify schema migrations are idempotent (safe to re-run)

### 1.3A Web Debug UI ✓ Complete
A minimal Flask app (`web/app.py`) for browsing and editing the SQLite database during development.
Run with: `source .venv/bin/activate && python web/app.py` — serves at `http://127.0.0.1:5001`.

- [x] `web/app.py` — Flask app, generic table introspection via `PRAGMA table_info`
- [x] `web/templates/base.html` — nav with all table links, flash messages
- [x] `web/templates/index.html` — table overview cards with row counts + danger zone
- [x] `web/templates/table.html` — paginated row list with Edit / Delete per row
- [x] `web/templates/form.html` — generic Add / Edit form, pre-fills current values
- [x] **Clear** — `DELETE FROM` all data tables (`PRAGMA foreign_keys=OFF`); schema and `schema_version` preserved
- [x] **Reset** — deletes `slipstream.db` + WAL/SHM files, then calls `db.init.init_db()`; both actions require browser confirmation
- [x] Table/column names whitelisted against `ALLOWED_TABLES` / `PRAGMA table_info`; all values parameterized
- [x] `flask>=3.0` added to `requirements.txt` and installed into `.venv`

### 1.4 Slip Formatter ✅ Complete
- [x] Write `agents/formatter.py` — renders a task/habit/chain as thermal slip text
- [x] Implement all slip variants:
  - [x] One-off task (with optional due date and constraint warning)
  - [x] Carried-over task (with day count)
  - [x] Decomposed subtask (with parent reference)
  - [x] Habit slip with quota progress bar (`[####----]`)
  - [x] Habit chain slip (with `[+]` continuation markers)
  - [x] Recurring maintenance slip (with due date and priority)
  - [x] Shopping list slip (consolidated multi-item)
  - [x] On-demand `IF TIME` slip
  - [x] Morning batch header slip
- [x] Enforce 80mm width (42-char line limit — paper is 80mm not 58mm)
- [x] Box-drawing borders with min-height padding (8 lines)
- [x] Handle long titles gracefully (word-wrap to 2 lines; hard truncate with `…`)

**Tests (97 passing):**
- [x] Render each slip variant and eyeball output (`/tmp/slipstream_preview.txt`)
- [x] Width invariant: every line in every slip asserted at exactly 42 cols
- [x] Emoji `prints_as` fields hold 42-col invariant
- [x] Title truncation at boundary lengths
- [x] `DummyPrinter` mock in `tests/helpers.py` for file-based visual verification

### 1.5 Print Agent (Static) ✅ Complete
- [x] Write `agents/printer.py` — USB via `Usb(0x0FE6, 0x811E)`; `PRINTER_CONNECTION` config flag swaps to `Network(ip, 9100)`
- [x] Implement `print_slip(text)` — prints single slip and triggers autocutter
- [x] Implement `print_batch(slips)` — one connection for the whole batch, cut between each slip
- [x] `check_reachable()` — USB: probe device open; Network: TCP socket test
- [x] Write `agents/morning_static.py` — hardcoded 4-task morning batch; logs to DB; exits non-zero on failure
- [x] Print job error detection — returns False, logs `outcome='error'` to `print_log`
- [x] Log each print job to `print_log` (`print_type`, `task_id`, `outcome='pending'`)

**Tests (19 passing):**
- [x] Simulate printer offline — `FailPrinter` fixture confirms error caught, `outcome='error'` logged
- [x] Verify `print_log` entry created after each slip in `print_slip` and `print_batch`
- [x] `task_ids` paired correctly with log entries
- [x] Formatter + printer integration round-trip with `DummyPrinter`

### 1.6 launchd Scheduling ✅ Installed and tested
- [x] Write `launchd/com.slipstream.morning.plist` — triggers `morning_static.py` at 7am daily
- [x] Write `launchd/com.slipstream.evening.plist` — triggers `evening.py` at 9pm (stub until Phase 2.5)
- [x] Install both plists to `~/Library/LaunchAgents/`
- [x] Morning agent manually triggered and confirmed print — "4 tasks, 8 energy pts" in log
- [x] Add logging to `/tmp/slipstream-morning.log` and `/tmp/slipstream-evening.log`

**Tests:**
- [x] Manually triggered `launchctl start com.slipstream.morning` — printed successfully
- [ ] Confirm agent survives mac mini restart _(requires user: `sudo reboot` then `launchctl list | grep slipstream`)_
- [x] Logs capture output and errors

### Phase 1 Smoke Test
> Hardcoded list of 4 tasks prints cleanly at 7am. Slips look right on paper.
> Mac mini survives a reboot and prints again the next morning without intervention.
>
> **Status:** All code complete. Two manual steps remaining:
> 1. `sudo pmset -a sleep 0` — prevent sleep
> 2. Reboot + verify: `launchctl list | grep slipstream` shows both daemons

---

## Phase 2 — Telegram Bot
**Goal: capture tasks via Telegram, carry-over via inline buttons.**
Replace hardcoded task list with live SQLite data. Add the evening loop.

### 2.1 Telegram Bot Setup
- [x] Create bot via @BotFather (`t.me/fsxac_mansur_bot`), save token to `.env`
- [x] Write `bot/bot.py` — main bot entrypoint using `python-telegram-bot`
- [x] Write `bot/security.py` — `@authorized` decorator, loads `TELEGRAM_ALLOWED_USER_IDS` from `.env`
- [x] Add `TELEGRAM_ALLOWED_USER_IDS` to `.env`
- [ ] Register as launchd daemon: `com.slipstream.bot.plist`
- [x] Confirm bot responds to a `/ping` command
- [x] Restrict bot to respond only to your Telegram user ID (allowlist via `bot/security.py`)

**Tests:**
- [x] Send `/ping` — bot replies `pong 🏓`
- [ ] Send a message from an unknown user — bot ignores it silently
- [ ] Bot survives mac mini restart and reconnects automatically

### 2.2 Task Capture (Basic)
- [x] Write `bot/handlers/capture.py` — free-text → task in DB; `shopping:` prefix → shopping list
- [x] Store source as `telegram`, status as `backlog`
- [x] Reply with confirmation: "Got it — added to backlog: *title*"
- [x] Write `bot/handlers/commands.py`:
  - `/list` — backlog with due date hints and ⚠️ for constrained tasks (truncated to 10)
  - `/shop` — show unpurchased shopping items
  - `/ping` — liveness check
  - `/help` — show available commands

**Tests:**
- [ ] Send "buy oat milk" — task appears in DB with status `backlog`
- [ ] Send `/list` — see the task in the reply
- [ ] Send 20 tasks — `/list` truncates cleanly
- [ ] Confirm task titles are stored exactly as entered

### 2.3 Siri Shortcut
- [ ] Create iOS Shortcut: prompt for text → POST to Telegram bot via HTTP action
- [ ] Shortcut appears in Siri as "add task" or "slipstream"
- [ ] Test shortcut sends message to bot and task lands in DB
- [ ] Add shortcut to home screen as widget (optional)

**Tests:**
- [ ] "Hey Siri, add task" — dictate task — confirm it appears in backlog
- [ ] Test shortcut while phone is locked (should still work)

### 2.4 Morning Agent (Live)
- [ ] Update `agents/morning.py` to pull tasks from SQLite instead of hardcoded list
- [ ] Select tasks by filling a **daily energy budget** (default 14 pts) from `config/settings.py`:
  - Fill from highest `priority_score` until budget is spent or `MAX_SLIPS` (default 8) is reached
  - Always include at least one task with `energy_score` ≤ 2 (quick win for momentum)
  - Never exceed two tasks with `energy_score` = 5 (burnout guard)
  - Tasks with NULL `energy_score` are treated as 3 (medium) until Phase 3 triage runs
- [ ] Read calendar via iMCP to adjust available budget — busy days reduce budget by up to 4 pts
- [ ] Mark selected tasks as `printed` in DB, set `last_printed`
- [ ] Log all selected tasks to `print_log`

**Tests:**
- [ ] Add 10 tasks of varied energy — confirm budget cap is respected
- [ ] Add only high-energy tasks — confirm at least one low-energy task is pulled if available
- [ ] Confirm `status` updates to `printed` after morning run
- [ ] Confirm `print_log` has correct entries

### 2.5 Evening Agent & Carry-over
- [ ] Write `agents/evening.py`:
  - Fetch all tasks printed today (status `printed`)
  - Send Telegram message with inline keyboard buttons (one per task + "Clear all")
- [ ] Write carry-over callback handler:
  - Tapped task → status back to `backlog`, `carryover_count` +1
  - "Clear all" or timeout at 10pm → status set to `done`
- [ ] Add 10pm timeout job that clears any remaining `printed` tasks

**Tests:**
- [ ] Print 3 tasks in morning — evening message shows all 3 as buttons
- [ ] Tap one button — that task reappears in backlog, others cleared
- [ ] Let timeout fire — confirm all tasks set to `done`
- [ ] Carry a task over 3 days — confirm `carryover_count` increments correctly

### 2.6 Shopping List Mode
- [x] Add `shopping_items` capture: messages prefixed with `shopping:` (handled in `capture.py`)
- [x] Write `/shop` command — shows unpurchased items in Telegram (print requires formatter, Phase 1.4)
- [ ] Print consolidated shopping slip via `/shop` (needs `agents/formatter.py` + printer)
- [ ] Mark items as `purchased` after shopping slip prints (or via bot confirmation)

**Tests:**
- [ ] Add 5 shopping items — `/shop` prints a single consolidated slip
- [ ] Confirm shopping items do not appear in morning task batch
- [ ] Purchase confirmation marks items correctly

### 2.7 On-Demand Print
- [ ] Write `agents/ondemand.py` — prints a single 〔IF TIME〕slip immediately on request
- [ ] Bot command: any message containing "print now" or "print [task]" triggers on-demand
- [ ] Slip rendered with `〔 IF TIME 〕` header and timestamp, no priority score, no triage
- [ ] Task simultaneously written to DB as `backlog` with `print_type = 'on_demand'`
- [ ] On-demand tasks included in evening carry-over check but default to `dropped` (not carried) if ignored
- [ ] Add `print_type` column to `print_log` to distinguish morning vs on-demand prints

**Tests:**
- [ ] "print model kit session" → slip prints immediately with 〔IF TIME〕header
- [ ] Task appears in DB backlog after on-demand print
- [ ] On-demand task appears in evening carry-over buttons
- [ ] Ignoring it at 10pm sets outcome to `dropped` (not `cleared`)
- [ ] On-demand slip visually distinct from morning slips on physical paper

### 2.8 Printer Failure Fallback
- [ ] Wrap all print jobs (morning + on-demand) in try/catch
- [ ] Check network reachability before print attempt
- [ ] On failure: send task list as formatted Telegram message
- [ ] Create "check printer / network" task in DB with high priority
- [ ] Log failure with reason (network unreachable vs printer error) to error log

**Tests:**
- [ ] Unplug printer from network — trigger morning agent — confirm Telegram fallback fires
- [ ] Confirm "check printer" task appears in DB
- [ ] Reconnect printer — confirm next morning run succeeds
- [ ] On-demand failure also falls back to Telegram message

### Phase 2 Smoke Test
> Add tasks throughout the day via Telegram and Siri. They print next morning.
> Trigger an on-demand print mid-afternoon — 〔IF TIME〕slip prints immediately.
> Evening message arrives at 9pm with inline buttons including on-demand tasks.
> Printer failure (network pull) sends Telegram fallback without crashing.

---

## Phase 3 — Intelligence Layer (Triage Agent)
**Goal: Claude API does the heavy lifting. Loose input becomes structured output.**

### Architecture note — how triage fits together

The triage "agent" is a Python module (`agents/triage.py`) called inline by the bot handler — not a separate process, not Claude Desktop. When a Telegram message arrives:

```
Telegram message
  → bot/bot.py (persistent launchd daemon)
  → bot/handlers/capture.py
      1. Stores task with status=inbox
      2. Calls agents/triage.py directly (same process)
         → agents/claude_client.py  (picks model per subtask)
         → updates task in SQLite
      3. Bot sends enriched confirmation to Telegram
  If triage fails → task stays as raw inbox entry, bot still confirms
```

Morning/evening agents are separate launchd-triggered scripts that import from `agents/` but never call the Telegram bot directly (they use `python-telegram-bot`'s async send methods).

**Model selection — pick the cheapest model that's sufficient:**

| Subtask | Model | Reason |
|---------|-------|--------|
| Energy scoring | `claude-haiku-4-5` | Simple 1–5 classification; runs on every task |
| Duplicate detection | `claude-haiku-4-5` | Semantic similarity; straightforward |
| Constraint detection | `claude-haiku-4-5` | Pattern recognition (business hours, deadlines) |
| Task decomposition | `claude-sonnet-4-5` | Needs real reasoning about subtask structure |
| Habit/recurring NL config (bot handlers) | `claude-sonnet-4-5` | User intent parsing; low volume |

`agents/claude_client.py` accepts a `model` parameter; each call site passes the right tier. Most triage is Haiku — fast enough to feel instant in the Telegram reply flow.

---

### 3.0 Early exploration ✓ Complete
- [x] Add `ANTHROPIC_API_KEY` to `.env`
- [x] Write `agents/claude_client.py` — thin wrapper:
  - `call(messages, *, system, model, max_tokens)` — single entry point
  - `model` param; `HAIKU = "claude-haiku-4-5"` default, `SONNET` constant for call sites
  - Automatic prompt caching via top-level `cache_control: {type: ephemeral}` — breakpoint advances automatically as conversation grows
  - Token usage logged per call (`in=`, `out=`, `cache_read=`, `cache_write=`)
  - Graceful fallback: exceptions propagate to caller; callers default on failure
- [x] Write `agents/triage.py` — `score_energy(title, description)` via Haiku:
  - Returns `(energy_score 1–5, estimated_minutes | None)` or `(None, None)` on failure
  - Falls back to `(None, None)` on any API or parse failure (DB stores NULL; morning agent treats NULL as 3)
  - Smoke tested against 7 real tasks — scores match expected difficulty
- [x] Run `python -m agents.triage` — confirmed live API calls and correct scores

### 3.1 Claude API Integration ✓ Complete
- [x] Add `ANTHROPIC_API_KEY` to `.env`
- [x] Write `agents/claude_client.py` (see 3.0 above)

**Tests:** ✓ All passing (`tests/test_claude_client.py`)
- [x] Simulate API timeout — exception propagates to caller (`call()` does not swallow; triage falls back)
- [x] Confirm token usage + model name is logged per call
- [x] Confirm Haiku is used by default; Sonnet only when explicitly specified

### 3.2 Energy Scoring ✓ Complete
- [x] Add energy scoring to `agents/triage.py` — first thing that runs on each new task
- [x] Call Claude (Haiku) with task title + description; return `energy_score` (1–5) and `estimated_minutes`
- [x] Store both on the task record; used by morning agent to fill energy budget
- [x] On API failure: `score_energy` returns `(None, None)`; capture handler skips `update_task_energy`, leaving `energy_score = NULL`; morning agent treats NULL as 3 (medium)
- [x] Energy scale reference for prompting:
  - 1 → ~5 min (quick admin: pay a bill, reply to email, short call)
  - 2 → ~15 min (light errand, quick tidy)
  - 3 → ~30 min (fold laundry, plant care, cooking)
  - 4 → ~45 min (deep clean, admin batch, longer errand)
  - 5 → ~60–75 min (gym session, a run, side project session)

**Tests:** ✓ All passing (`tests/test_triage.py`)
- [ ] "Pay Mastercard" → energy_score 1, estimated_minutes ~5 _(live API; deferred)_
- [ ] "Fold laundry" → energy_score 3, estimated_minutes ~30 _(live API; deferred)_
- [ ] "Gym session" → energy_score 5, estimated_minutes ~60 _(live API; deferred)_
- [x] API failure → `(None, None)` returned; energy_score NULL stored cleanly, no exception raised

### 3.3 Task Decomposition ✓ Complete
- [x] Add `decompose_task(title, description)` to `agents/triage.py`
- [x] Uses Sonnet (`claude-sonnet-4-6`) for reasoning quality
- [x] Returns list of subtask titles (2–5) if decomposable, else None
- [x] Atomic tasks: parent status → `backlog`
- [x] Decomposable tasks: parent status → `cancelled`; subtasks created with `parent_id`, status `backlog`
- [x] Confirmation message updated: "Broken into N tasks:\n1. X\n2. Y…"
- [x] On API failure: falls back to treating task as atomic (parent goes to backlog as usual)

**Tests:** ✓ All passing (`tests/test_triage.py`, `tests/test_db.py`)
- [ ] "Buy groceries" → atomic, goes straight to backlog _(live API; deferred)_
- [x] Decomposed tasks: subtasks linked via `parent_id`; parent in `cancelled`, not in morning backlog
- [ ] "Sort out finances" → decomposed, first subtask scheduled _(live API; deferred)_
- [ ] Decomposed tasks appear correctly in `/list` _(manual test)_
- [ ] Slip shows `part of: apt clean (1/3)` _(deferred to Phase 1.4 formatter)_

### 3.4 Deduplication
- [ ] Triage agent checks new task against existing backlog via Claude semantic similarity
- [ ] If likely duplicate found: send Telegram prompt "[Merge] [Keep both] [Replace]"
- [ ] Handle each user response appropriately
- [ ] Deduplication only runs if backlog has >5 items (skip for empty backlogs)

**Tests:**
- [ ] Add "book dentist" — then add "schedule dental appointment" — confirm duplicate detected
- [ ] Choose Merge — confirm single task remains
- [ ] Choose Keep both — confirm two tasks in backlog
- [ ] Genuinely different tasks pass through without false positives

### 3.5 Constraint Enrichment
- [ ] Triage agent detects time-constrained tasks (calls, errands, appointments)
- [ ] Add constraint metadata to task JSON field: `{"type": "business_hours", "note": "Mon–Fri 9am–5pm"}`
- [ ] Morning agent checks constraints before scheduling:
  - Business hours task on weekend → defer to Monday, log reason
  - Business hours task scheduled for afternoon → add time note to slip
- [ ] Constraint shown on slip as `⚠️` warning line

**Tests:**
- [ ] "Call dentist" added on Friday → deferred to Monday automatically
- [ ] "Call dentist" added on Wednesday → prints with `⚠️ Call before 5pm`
- [ ] "Pick up dry cleaning" → no constraint detected (open-ended errand)
- [ ] Constraint metadata stored correctly in DB

### 3.6 Priority Scoring
- [ ] Write `agents/scorer.py` — computes `priority_score` for each backlog task
- [ ] Score components:
  - Due date proximity (higher weight as deadline approaches)
  - Carryover count (each carry-over increases score)
  - Constraint alignment with today (business hours tasks score higher on weekdays)
  - Explicit priority flag from user ("urgent: ..." prefix)
- [ ] `energy_score` is **not** a priority factor — it's used by the morning agent for budget fitting, not for ranking
- [ ] Re-score all backlog tasks nightly (part of evening agent)
- [ ] Morning agent ranks by `priority_score`, then fills energy budget greedily from the top

**Tests:**
- [ ] Task with due date tomorrow scores higher than task with no due date
- [ ] Task carried over 3 times scores higher than fresh task
- [ ] "urgent: call Mike" scores highest regardless of other factors
- [ ] Score re-calculation runs without DB errors

### 3.7 Stale Task Review
- [ ] Evening agent checks for tasks with `last_printed` null and `created_at` >14 days ago
- [ ] Include in evening message: "⚠️ 'Fix bike tire' — queued 14 days. [Keep] [Delete]"
- [ ] Handle responses: Keep → reset age clock, Delete → status `cancelled`

**Tests:**
- [ ] Add task, don't print it for 14 days (manually set `created_at`) → surfaces in evening
- [ ] Tap Keep → task remains, created_at reset
- [ ] Tap Delete → task status set to `cancelled`, removed from backlog

### Phase 3 Smoke Test
> Add "sort out my finances and clean the whole apartment" in one message.
> Triage agent (Sonnet) decomposes both into atomic tasks; each gets an energy_score and estimated_minutes (Haiku).
> Morning agent fills energy budget — quick tasks and heavy tasks mix naturally.
> Weekend call tasks are deferred to Monday.
> Stale tasks surface after 14 days without manual tracking.

---

## Phase 4 — Habits & Stacks
**Goal: quota-based habits and habit chaining print as coherent daily chains.**

### 4.1 Habit Config (Bot Interface)
- [ ] Write `bot/handlers/habits.py` — natural language habit management
- [ ] Support commands via free text:
  - "add a habit — meditate 5x a week weekdays only"
  - "remove habit meditate"
  - "show my habits"
  - "pause gym habit this week"
- [ ] Claude API interprets intent and writes to `habits` table
- [ ] Confirmation message shows parsed config for user to verify

**Tests:**
- [ ] "Add habit gym 4x a week" → row in `habits` table with correct quota/window
- [ ] "Show my habits" → formatted list of all active habits
- [ ] "Pause run this week" → habit marked inactive until next window start
- [ ] Malformed input ("add habit") → bot asks clarifying question

### 4.2 Recurring Config (Bot Interface)
- [ ] Write `bot/handlers/recurring.py` — natural language recurring task management
- [ ] Support:
  - "add recurring — dentist every 6 months, next Aug 15"
  - "show recurring tasks"
  - "mark dentist done" → sets `last_completed`, computes next `due_date`
- [ ] Claude API interprets and writes to `recurring` table

**Tests:**
- [ ] "Add recurring pay mastercard monthly due July 13" → correct row in DB
- [ ] "Mark dentist done" → `last_completed` set, next due date computed correctly
- [ ] Recurring task surfaces 14 days before due date in morning batch
- [ ] Recurring task does not surface before advance window

### 4.3 Habit Quota Tracking
- [ ] Write `agents/habit_tracker.py`:
  - `log_completion(habit_id)` — inserts into `habit_completions`
  - `get_progress(habit_id)` — returns completions in current window vs quota
  - `is_quota_met(habit_id)` — boolean
  - `get_pace(habit_id)` — are they on track? behind? ahead?
- [ ] Habit completion logged via Telegram: "done: gym" or button tap in evening message
- [ ] Window boundary logic: week resets Monday 00:00, month resets 1st

**Tests:**
- [ ] Log 4 gym completions in one week → quota met, no more gym slips that week
- [ ] Log 2 gym completions by Wednesday → behind pace, nudge triggers
- [ ] Monday morning → completion count resets correctly for new window
- [ ] Month boundary → monthly habits reset on 1st

### 4.4 Habit Stack Builder
- [ ] Write `bot/handlers/stacks.py` — manage stacks via natural language
- [ ] Support:
  - "stack meditation after morning coffee"
  - "add protein shake after gym"
  - "show my stacks"
  - "remove step journal from morning stack"
- [ ] Write stack validation:
  - Max 3 steps per stack (warn if exceeded)
  - Anchor must exist as a habit or time anchor
  - Circular stack detection
- [ ] Store in `habit_stacks` table

**Tests:**
- [ ] "Stack meditation after morning coffee" → `habit_stacks` row created
- [ ] Add 4th step to a stack → bot warns and asks to confirm or split
- [ ] Circular stack attempt (A after B, B after A) → detected and rejected
- [ ] "Show my stacks" → formatted chain display

### 4.5 Morning Agent — Chain Assembly
- [ ] Update `agents/morning.py` to assemble chains before selecting standalone tasks:
  1. Resolve all active stacks for today
  2. Check if anchor habit should print today (preferred day, quota not met)
  3. If anchor prints → include full chain as single slip
  4. Fill remaining slots with scored one-off tasks and recurring items
- [ ] Enforce daily energy budget and `MAX_SLIPS` cap across chains and standalones (chains count as their total energy, not per-step)
- [ ] Chain slip rendered with `↓ then` arrows

**Tests:**
- [ ] Morning with gym on preferred day → gym + protein shake print as single chain slip
- [ ] Gym quota already met → chain suppressed, slot filled with standalone task
- [ ] 3 chains + 3 standalones → budget determines what prints, not a fixed slip count
- [ ] Chain slip renders correctly on physical printer

### 4.6 Habit Pace Nudges
- [ ] Write nudge logic in `agents/evening.py`:
  - Check each habit's pace vs quota
  - If below `nudge_threshold` → include in evening message
- [ ] Nudge format in evening message:
  ```
  habits this week:
  🏋️ gym: 1/4 — falling behind ⚠️
  🏃 run: 2/3 — on track ✓
  ```
- [ ] Separate urgent nudge: if it's the last day of window and quota impossible → inform user

**Tests:**
- [ ] Wednesday, 1/4 gym done → nudge appears in evening message
- [ ] Sunday, 2/4 gym done (quota now impossible) → "gym quota not reachable this week" message
- [ ] All habits on track → no nudge section in evening message (clean output)

### 4.7 Weekly Digest (Optional)
- [ ] Write `agents/digest.py` — runs Sunday evening
- [ ] Report:
  - Tasks completed vs printed (completion rate)
  - Average carryover count
  - Habit quota hit rate per habit
  - Longest streak per habit
- [ ] Send as Telegram message

**Tests:**
- [ ] Digest sends Sunday at 9pm
- [ ] Correctly counts completions from `print_log` and `habit_completions`
- [ ] Handles first week (sparse data) without errors

### Phase 4 Smoke Test
> Habits and recurring tasks configured entirely via Telegram — no file editing.
> Morning prints include chained slips with arrow formatting.
> Evening message shows habit progress and carry-over buttons in one clean message.
> Weekly digest arrives Sunday with accurate stats.

---

## Cross-Cutting Concerns

These apply across all phases and should be addressed as each phase is built.

### Error Handling & Resilience
- [ ] All agents catch and log exceptions without crashing launchd process
- [ ] Claude API failures fall back gracefully (store raw input, notify via Telegram)
- [ ] DB connection failures log and retry
- [ ] All errors visible in log files accessible via SSH

### Security
- [ ] `.env` file never committed to git (add to `.gitignore` on day 1)
- [ ] Telegram bot allowlist enforced (only your user ID accepted)
- [ ] API keys rotated if ever accidentally exposed
- [ ] SQLite DB file not world-readable (`chmod 600`)

### Logging
- [ ] Structured log format: `[timestamp] [agent] [level] message`
- [ ] Separate log files per agent: `morning.log`, `evening.log`, `bot.log`, `triage.log`
- [ ] Log rotation configured (max 10MB per file, keep 7 days)
- [ ] Claude API token usage logged per call for cost tracking

### Configuration
- [ ] `.env` holds all secrets and environment-specific values
- [x] `config/settings.py` holds non-secret tunables:
  - Morning print time (default 7am)
  - Evening check-in time (default 9pm)
  - `DAILY_ENERGY_BUDGET = 14` — total energy points available per morning
  - `MAX_SLIPS = 8` — hard cap on slip count even if budget allows more
  - `CALENDAR_BUDGET_REDUCTION = 4` — max pts subtracted on a busy calendar day
  - Stale task threshold (default 14 days)
  - Carry-over timeout (default 10pm)
  - Max stack length (default 3)
  - Default energy score for tasks with NULL `energy_score` (default 3)

---

## Directory Structure (Final)

```
~/slipstream/
├── .env                          # secrets — never committed
├── .gitignore
├── README.md
├── requirements.txt
│
├── db/
│   ├── schema.sql
│   ├── init.py
│   ├── models.py
│   └── queries.py
│
├── agents/
│   ├── claude_client.py          # Claude API wrapper
│   ├── triage.py                 # decompose, deduplicate, enrich
│   ├── scorer.py                 # priority scoring
│   ├── habit_tracker.py          # quota tracking
│   ├── formatter.py              # slip renderer (all variants incl. 〔IF TIME〕)
│   ├── printer.py                # Rongta RP820 Ethernet interface
│   ├── morning.py                # morning agent
│   ├── ondemand.py               # on-demand 〔IF TIME〕print agent
│   ├── evening.py                # evening agent + nudges
│   └── digest.py                 # weekly digest (phase 4)
│
├── bot/
│   ├── bot.py                    # main bot entrypoint
│   └── handlers/
│       ├── capture.py            # task capture
│       ├── commands.py           # /list /shop /help etc.
│       ├── carryover.py          # inline button callbacks
│       ├── habits.py             # habit management
│       ├── recurring.py          # recurring task management
│       └── stacks.py             # habit stack management
│
├── config/
│   └── settings.py               # non-secret tunables
│
├── launchd/
│   ├── com.slipstream.bot.plist
│   ├── com.slipstream.morning.plist
│   └── com.slipstream.evening.plist
│
├── tests/
│   ├── test_db.py
│   ├── test_formatter.py
│   ├── test_triage.py
│   ├── test_scorer.py
│   ├── test_habit_tracker.py
│   └── test_bot_handlers.py
│
└── logs/                         # gitignored
    ├── morning.log
    ├── evening.log
    ├── bot.log
    └── triage.log
```

---

## Dependency Stack

| Library | Purpose |
|---|---|
| `python-telegram-bot` | Telegram bot framework |
| `anthropic` | Claude API client |
| `python-escpos` | Thermal printer control via TCP/Ethernet |
| `sqlite3` | Built-in, no install needed |
| `apscheduler` | Backup scheduler if launchd is insufficient |
| `python-dotenv` | Load `.env` file |
| `pytest` | Test runner |
| `loguru` | Structured logging |

---

## Definition of Done (Per Phase)

| Phase | Done When |
|---|---|
| 1 — Foundation | Rongta RP820 reliably prints via Ethernet at 7am after mac mini reboot. Autocutter fires between slips. |
| 2 — Telegram Bot | Tasks captured via phone print next morning. On-demand 〔IF TIME〕slip prints immediately. Evening carry-over works. |
| 3 — Intelligence | "Clean the apartment" decomposes correctly. Weekend calls defer. Stale tasks surface. |
| 4 — Habits & Stacks | Habits configured via bot. Chains print as single slips. Weekly digest arrives. |
