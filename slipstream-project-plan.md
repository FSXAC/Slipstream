# Slipstream — Project Plan
### Implementation Phases & Component Checklist

---

## Overview

Slipstream is built in phases, each independently usable and testable before
moving to the next. The guiding principle: **get paper on the fridge as fast as
possible**, then layer intelligence on top.

```
Phase 1 — Foundation          SQLite + printer working, static slip output  ✅
Phase 2 — Telegram Bot        Capture, carry-over, and config via bot       ✅
Phase 3 — Intelligence        Triage agent, decomposition, constraint lookup ✅
Phase 4 — Habits & Stacks     Quota tracking, habit stacking, pace nudges   ✅
Phase 5 — Task Management     /task command, priority control via NL        ✅
Phase 6 — Habit Stages        Developing/maintaining stages, maintenance block  ✅
```

Each phase has a clear "done" definition and a smoke test so you know when to
move on.

---

## Phase 1 — Foundation ✅ Complete
**Goal: paper on the fridge from a hardcoded task list.**
Everything else depends on the printer working and SQLite holding state.
No AI, no Telegram. Just the core loop.

### 1.1 Hardware Setup
- [x] Purchase thermal receipt printer — Rongta RP820 with autocutter
- [x] Assign static IP to Rongta RP820 — printer configured with static IP 192.168.1.87 (MAC a8:01:57:51:64:39)
- [x] Confirm printer is reachable at static IP from mac mini — port 9100 open via TCP
- [x] Install `python-escpos` and confirm TCP connection on port 9100
- [x] Print a test page via `python-escpos` Network driver
- [x] Measure printable width in characters at target font size — confirmed 42 chars at 80mm
- [x] Test autocutter trigger via ESC/POS `cut()` command

### 1.2 Mac Mini Setup (Daily Driver + Server)
- [x] Enable SSH remote login — port 22 confirmed listening
- [x] Set sleep to Never
- [x] Create project directory structure with `db/`, `agents/`, `bot/handlers/`, `config/`, `launchd/`, `tests/`, `logs/`
- [x] Create `.gitignore`, `requirements.txt`, `config/settings.py`; install all deps into `.venv/`
- [x] Initialise git repo, push to private remote
- [x] Confirm launchd daemons survive reboot — verified post-reboot

### 1.3 SQLite Database ✅ Complete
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
- [x] Write `db/queries.py` — CRUD helpers for all entities
- [x] **Migration:** add `energy_score` and `estimated_minutes` columns to existing `tasks` table
- [x] Seed DB with sample tasks for formatter/printer smoke test (`db/init.py::seed_test_data`)

**Tests:** ✓ All passing
- [x] Insert a task, read it back, update status, delete it
- [x] Verify schema migrations run cleanly on fresh DB
- [x] Verify schema migrations are idempotent (safe to re-run)

### 1.3A Web Debug UI ✅ Complete
A minimal Flask app (`web/app.py`) for browsing and editing the SQLite database during development.
Run with: `source .venv/bin/activate && python web/app.py` — serves at `http://127.0.0.1:5001`.

- [x] `web/app.py` — Flask app, generic table introspection via `PRAGMA table_info`
- [x] `web/templates/base.html` — nav with all table links, flash messages
- [x] `web/templates/index.html` — table overview cards with row counts + danger zone
- [x] `web/templates/table.html` — paginated row list with Edit / Delete per row
- [x] `web/templates/form.html` — generic Add / Edit form, pre-fills current values
- [x] **Clear** — `DELETE FROM` all data tables; schema preserved
- [x] **Reset** — deletes `slipstream.db`, then calls `db.init.init_db()`; both actions require browser confirmation
- [x] Table/column names whitelisted against `ALLOWED_TABLES` / `PRAGMA table_info`; all values parameterized
- [x] `flask>=3.0` added to `requirements.txt` and installed into `.venv`

### 1.4 Slip Formatter ✅ Complete
- [x] Write `agents/formatter.py` — renders a task/habit/chain as thermal slip text
- [x] Implement all slip variants:
  - [x] One-off task (with optional constraint warning)
  - [x] Carried-over task (`CARRY(N)` header; `[<]` marker)
  - [x] Decomposed subtask (with `re:` parent reference)
  - [x] Habit slip with `(X X - - - - -)` progress slots and `N/7  Nd left`
  - [x] Habit chain slip (`[+]` continuation markers for chained habits)
  - [x] Recurring maintenance slip (with due date and `[!]` high-priority indicator)
  - [x] Shopping list slip (consolidated multi-item, `[ ]` checkboxes)
- [x] Enforce 80mm width (42-char line limit)
- [x] Dashed rule headers (`-- LABEL ---- YYYY-MM-DD`); no box-drawing borders
- [x] Energy shown as `E=N` (3 chars); time and energy right-floated together
- [x] Handle long titles gracefully (word-wrap to 2 lines; hard truncate with `…`)
- [x] Unicode-aware column counting (`_display_width`) handles emoji in `prints_as` fields
- [x] No checkbox on task/habit/chain slips — slips are discarded when done

**Tests:** ✓ All passing
- [x] Width invariant: header exactly 42 cols, all body lines ≤ 42 cols
- [x] Emoji `prints_as` fields hold width invariant
- [x] Title wrap and truncation at boundary lengths
- [x] All 7 slip variants rendered and checked

### 1.5 Print Agent ✅ Complete
- [x] Write `agents/printer.py` — `Network(192.168.1.87, 9100)` via `python-escpos`; `PRINTER_CONNECTION` flag supports USB fallback
- [x] `print_slip(text, ...)` — prints a single pre-formatted slip
- [x] `print_batch(slips, ...)` — one connection for the whole batch
- [x] `print_task(task, ...)` — high-level API: formats via `render_oneoff` and prints
- [x] `print_tasks(tasks, ...)` — batch version of `print_task`
- [x] QR code printed above each slip (native ESC/POS, size 2, left-aligned, encodes task title)
- [x] `check_reachable()` — USB: probe device open; Network: TCP socket test
- [x] Write `agents/morning_static.py` — 8 variety tasks; uses `print_tasks`; logs to DB
- [x] Print job error detection — returns `False`, logs `outcome='error'` to `print_log`
- [x] Log each print job to `print_log` (`print_type`, `task_id`, `outcome='pending'`)

**Tests:** ✓ All passing (211 total across test suite; 14 hardware tests skipped by default)
- [x] `print_task` / `print_tasks`: title in output, QR emitted, DB log created, task ID recorded
- [x] Simulate printer offline — `FailPrinter` confirms error caught, `outcome='error'` logged
- [x] `task_ids` paired correctly with log entries
- [x] Formatter + printer integration round-trip with `DummyPrinter`
- [x] Hardware tests (`--hardware` flag): every slip type printed on real paper

### 1.6 launchd Scheduling ✅ Installed and tested
- [x] Write `launchd/com.slipstream.morning.plist` — triggers `morning_static.py` at 7am daily
- [x] Write `launchd/com.slipstream.evening.plist` — triggers `evening.py` at 9pm (stub until Phase 2.5)
- [x] Install both plists to `~/Library/LaunchAgents/`
- [x] Morning agent manually triggered and confirmed print
- [x] Add logging to `/tmp/slipstream-morning.log` and `/tmp/slipstream-evening.log`

**Tests:**
- [x] Manually triggered `launchctl start com.slipstream.morning` — printed successfully
- [x] Confirm agent survives mac mini restart — both daemons present after reboot
- [x] Logs capture output and errors

### 1.7 Documentation ✅ Complete
- [x] Write `README.md` — setup guide, Python API, launchd install, web UI, project structure

### Phase 1 Smoke Test ✅ Complete
> 8 variety tasks print cleanly via `python agents/morning_static.py`.
> launchd morning agent fires at 7am and survives reboot.
> All 211 unit tests pass; 14 hardware tests available under `--hardware`.
> `print_task` / `print_tasks` API works from plain Python without touching formatter directly.

---

## Phase 2 — Telegram Bot ✅ Complete
**Goal: capture tasks via Telegram, carry-over via inline buttons.**
Replace hardcoded task list with live SQLite data. Add the evening loop.

### 2.1 Telegram Bot Setup
- [x] Create bot via @BotFather, save token to `.env`
- [x] Write `bot/bot.py` — main bot entrypoint using `python-telegram-bot`
- [x] Write `bot/security.py` — `@authorized` decorator, loads `TELEGRAM_ALLOWED_USER_IDS` from `.env`
- [x] Add `TELEGRAM_ALLOWED_USER_IDS` to `.env`
- [x] Register as launchd daemon: `com.slipstream.bot.plist`
- [x] Confirm bot responds to a `/ping` command
- [x] Add `/version` command and version string
- [x] Restrict bot to respond only to your Telegram user ID

**Tests:**
- [x] Send `/ping` — bot replies `pong 🏓`
- [x] Send a message from an unknown user — bot ignores it silently (tested in test_carryover + test_security)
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

### ~~2.3 Siri Shortcut~~ (Feature not priority)
- [ ] Create iOS Shortcut: prompt for text → POST to Telegram bot via HTTP action
- [ ] Shortcut appears in Siri as "add task" or "slipstream"
- [ ] Test shortcut sends message to bot and task lands in DB

**Tests:**
- [ ] ~~"Hey Siri, add task" — dictate task — confirm it appears in backlog~~
- [ ] ~~Test shortcut while phone is locked~~

### 2.4 Morning Agent (Live)
- [x] Update `agents/morning.py` to pull tasks from SQLite instead of hardcoded list
- [x] Select tasks by filling a **daily energy budget** (default 14 pts):
  - Fill from highest `priority_score` until budget is spent or `MAX_SLIPS` (8) is reached
  - Always include at least one task with `energy_score` ≤ 2
  - Never exceed two tasks with `energy_score` = 5
  - Tasks with NULL `energy_score` treated as 3 (medium)
- [ ] Read calendar via iMCP to adjust budget — busy days reduce by up to 4 pts
- [x] Mark selected tasks as `printed` in DB, set `last_printed`
- [x] Log all selected tasks to `print_log`

**Tests:**
- [x] Add 10 tasks of varied energy — confirm budget cap is respected
- [x] Add only high-energy tasks — confirm at least one low-energy task is pulled if available
- [x] Confirm `status` updates to `printed` after morning run
- [ ] Confirm `print_log` has correct entries (logged via `print_tasks` → `print_batch`)

### 2.5 Evening Agent & Carry-over
- [x] Write `agents/evening.py` (full implementation):
  - Fetch all tasks printed today (status `printed`)
  - Send Telegram message with inline keyboard buttons (one per task + "Clear all")
- [x] Write carry-over callback handler (`bot/handlers/carryover.py`):
  - Tapped task → status back to `backlog`, `carryover_count` +1
  - "Clear all" or timeout at 10pm → status set to `done`
- [x] Add 10pm timeout job (`com.slipstream.evening-timeout.plist`, passes `--timeout`)

**Tests:**
- [x] Keyboard structure — N tasks → N+1 rows, carry: callback_data format correct
- [x] Tap one button — that task reappears in backlog, carryover_count incremented
- [x] Let timeout fire — confirm all tasks set to `done`
- [x] Carry a task over 3 days — confirm `carryover_count` increments correctly

### 2.6 Shopping List Mode
- [x] Add `shopping_items` capture: messages prefixed with `buy:` (handled in `capture.py`)
- [x] Write `/sl` command (also `/shopping-list`) — shows unpurchased items in Telegram
- [x] Print consolidated shopping slip via `/sl` inline "Print & clear" button
- [x] Mark items as `purchased` after shopping slip prints (`mark_all_purchased`)

**Tests:**
- [x] Add 5 shopping items — `/sl` prints a single consolidated slip (manual)
- [x] Confirm shopping items do not appear in morning task batch
- [x] Purchase confirmation marks items correctly (unit tests)

### 2.7 Immediate Print (`i:` prefix)
- [x] `i: [task]` prefix: runs full Haiku triage (title, energy, due date, constraints, URL), promotes to backlog, immediately prints as a normal task slip
- [x] `print_type = 'morning'` — behaves identically to a morning-batch task at evening check-in (carry over or done, not dropped)
- [x] Printer offline → task left in backlog; will surface in tomorrow's morning batch
- [x] Shared `_capture_core` helper extracted in `capture.py` so `i:` and plain-text capture share the triage path

**Tests:**
- [x] Task lands as `print_type='morning'`, resolves to `done` not `dropped` on All Done (unit tests)
- [x] Evening carry-over and 10pm timeout treat `i:` tasks same as morning tasks (unit tests)

### 2.8 Printer Failure Fallback
- [x] Wrap all print jobs in try/catch (agents/printer.py)
- [x] Check reachability before print attempt
- [x] On failure: send task list as Telegram message (`agents/notify.py`)
- [x] Create "check printer" task in DB with high priority
- [x] Log failure with reason to error log

**Tests:**
- [x] Unplug printer — trigger morning agent — confirm Telegram fallback fires (manual)
- [x] Confirm "check printer" task appears in DB (unit tests)
- [ ] Reconnect printer — confirm next morning run succeeds (manual)

### Phase 2 Smoke Test
> Add tasks throughout the day via Telegram. They print next morning.
> Send "i: pick up groceries" mid-afternoon — triaged and prints immediately as a normal slip; appears in the 9pm carry-over keyboard.
> Evening message arrives at 9pm with inline buttons. All printed tasks (including immediate-prints) resolve to done or carry-over.
> Printer failure sends Telegram fallback without crashing.

---

## Phase 3 — Intelligence Layer (Triage Agent) ✅ Complete
**Goal: Claude API does the heavy lifting. Loose input becomes structured output.**

### Architecture note — how triage fits together

The triage "agent" is a Python module (`agents/triage.py`) called inline by the bot handler — not a separate process. When a Telegram message arrives:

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

**Model selection:**

| Subtask | Model | Reason |
|---------|-------|--------|
| Energy scoring | `claude-haiku-4-5` | Simple 1–5 classification; runs on every task |
| Duplicate detection | `claude-haiku-4-5` | Semantic similarity; straightforward |
| Constraint detection | `claude-haiku-4-5` | Pattern recognition |
| Task decomposition | `claude-sonnet-4-6` | Needs real reasoning about subtask structure |
| Habit/recurring NL config | `claude-sonnet-4-6` | User intent parsing; low volume |

---

### 3.0 Early exploration ✅ Complete
- [x] Add `ANTHROPIC_API_KEY` to `.env`
- [x] Write `agents/claude_client.py` — thin wrapper with model param, prompt caching, token logging
- [x] Write `agents/triage.py` — `score_energy` via Haiku; smoke tested against 7 real tasks

### 3.1 Claude API Integration ✅ Complete
- [x] `agents/claude_client.py` implemented (see 3.0 above)

**Tests:** ✓ All passing (`tests/test_claude_client.py`)
- [x] API timeout — exception propagates; triage falls back gracefully
- [x] Token usage logged per call
- [x] Haiku default; Sonnet passed explicitly only for decomposition

### 3.2 Energy Scoring ✅ Complete
- [x] `score_energy(title, description)` in `agents/triage.py` — used for ramble/subtask scoring
- [x] `triage_task(text, today)` — combined Haiku call: normalises NL title + energy + scheduling (due_date + note) in one round-trip; replaces separate energy and intent steps for main capture path
- [x] Stored on task record; morning agent treats NULL as 3

**Tests:** ✓ All passing (`tests/test_triage.py`)
- [ ] "Pay Mastercard" → energy_score 1 _(live API; deferred)_
- [ ] "Gym session" → energy_score 5 _(live API; deferred)_
- [x] API failure → `(None, None)` returned; no exception raised

### 3.3 Task Decomposition ✅ Complete
- [x] `decompose_task(title, description)` in `agents/triage.py` — returns list of subtask titles or None
- [x] Uses Sonnet for reasoning quality
- [x] Decomposable tasks: parent → `cancelled`; subtasks created with `parent_id`

**Tests:** ✓ All passing (`tests/test_triage.py`)
- [x] Decomposed tasks linked via `parent_id`; parent in `cancelled`

### 3.4 Deduplication ✅ Complete
- [x] `check_duplicate(new_title, backlog)` in `agents/triage.py` — Haiku call; validates returned ID against backlog before returning
- [x] capture.py: after decompose check, runs `check_duplicate`; if positive and non-decomposed, shows inline keyboard and leaves task in `inbox`
- [x] `bot/handlers/dedup.py` — handles `dedup:merge`, `dedup:keep`, `dedup:replace` callbacks; stashes `dup_id` in `context.user_data` keyed by `new_id` (two UUIDs exceed 64-byte callback_data limit)
- [x] Wired into `bot/bot.py` before carryover catch-all

**Tests:** ✓ All passing (`tests/test_dedup.py`, `tests/test_triage.py`)
- [ ] "book dentist" then "schedule dental appointment" — duplicate detected _(live API; deferred)_
- [ ] Choose Merge — single task remains _(live interaction; deferred)_

### 3.5 Constraint Enrichment ✅ Complete
- [x] Triage detects time-constrained tasks (calls, errands, appointments)
- [x] Morning agent defers business-hours tasks on weekends to Monday
- [x] Constraint shown on slip as `!` warning line

**Tests:**
- [x] "Call dentist" added on Friday → deferred to Monday
- [x] "Call dentist" added Wednesday → prints with constraint note

### 3.6 Priority Scoring ✅ Complete
- [x] Write `agents/scorer.py` — `priority_score` from due date, carryover count, constraint alignment, explicit "urgent:" prefix
- [x] Re-score all backlog tasks nightly (part of evening agent)
- [x] Morning agent ranks by `priority_score`, fills budget greedily from the top

**Tests:**
- [x] Task due tomorrow scores higher than task with no due date
- [x] Task carried over 3 times scores higher than fresh task

### 3.7 Stale Task Review ✅ Complete
- [x] Evening agent surfaces tasks with `created_at` >14 days and no print: "14 days. [Keep] [Delete]"
- [x] Keep → reset age clock; Delete → status `cancelled`

### 3.8 Ramble Capture ✅ Complete
- [x] `extract_from_ramble(text)` in `agents/triage.py` — Sonnet extracts all tasks, grades each on Eisenhower matrix (urgent × important)
- [x] Q1 (urgent+important) and Q2 (not-urgent+important) → backlog; Q3/Q4 → dropped
- [x] Q1 tasks get `priority_score = 8.0` on creation so they surface in tomorrow's batch
- [x] Energy scored concurrently for all backlog tasks
- [x] `ramble:` prefix in `capture.py` routes to handler; no dedup (brain-dump context)
- [x] Response: friendly reassuring prose listing what was kept (with energy) and what was set aside (with reason)

**Tests:** ✓ All passing (`tests/test_triage.py`)

### Phase 3 Smoke Test
> "Sort out finances and clean the whole apartment" decomposes into atomic tasks.
> Each gets energy_score and estimated_minutes. Weekend calls defer to Monday.
> Stale tasks surface after 14 days.

---

## Phase 4 — Habits & Stacks ✅ Complete
**Goal: quota-based habits and habit chaining print as coherent daily chains.**

### 4.1 Habit Config (Bot Interface)
- [x] Write `bot/handlers/habits.py` — NL habit management via Claude
- [x] Support: add, remove, show, pause, resume, done habits

### 4.2 Recurring Config (Bot Interface)
- [x] Write `bot/handlers/recurring.py` — NL recurring task management via Claude

### 4.3 Habit Quota Tracking
- [x] Write `agents/habit_tracker.py`:
  - `log_completion`, `get_progress`, `is_quota_met`, `get_pace`
- [x] Window boundary logic: week resets Monday 00:00, month resets 1st

### 4.4 Habit Stack Builder
- [x] Write `bot/handlers/stacks.py` — manage stacks via NL
- [x] Max 3 steps per stack; circular stack detection
- [x] Stack handler (Sonnet) resolves habit names to IDs; creates missing habits inline if they don't exist yet
- [x] Support both two-step flow (create habits individually, then chain) and one-shot ("morning stack: meditate then journal, 5×/week")
- [x] `/stack` with no args → list active stacks

### 4.5 Morning Agent — Chain Assembly
- [x] Assemble habit chains before selecting standalone tasks
- [x] Chains count as their total energy against the budget
- [x] Track which habit IDs are covered by a printed stack that day; suppress standalone slip for those habits only
- [x] Habit in a stack still fires as standalone on days the stack doesn't print — stack is a print-together hint, not a gate

### 4.6 Habit Pace Nudges
- [x] Nudge logic in `agents/evening.py`
- [x] Evening message includes habit progress when behind pace

### 4.7 Weekly Digest (Optional)
- [x] Write `agents/digest.py` — Sunday evening; completion rate, carryover avg, habit quota rates
- [x] `launchd/com.slipstream.digest.plist` installed (Sunday 8pm)

### Phase 4 Smoke Test
> Habits and recurring tasks configured entirely via Telegram.
> Morning prints include chained slips. Evening shows habit progress.
> Weekly digest arrives Sunday.

---

## Phase 5 — Task Lifecycle Management ✅ Complete
**Goal: ad-hoc priority control and task mutation via Telegram NL.**

### 5.1 /task Command ✅ Complete
- [x] `parse_task_command(text, today)` in `agents/nl_config.py` — Haiku NL parser
- [x] `bot/handlers/task_mgmt.py` — full `/task` handler
- [x] Actions: `urgent`, `boost`, `snooze`, `due`, `cancel`, `rename`, `info`
- [x] Fuzzy task lookup across backlog + printed (exact → substring → ambiguous list)
- [x] `snooze` and `due` immediately re-score priority so changes take effect without waiting for nightly rescore
- [x] Wired in `bot/bot.py`; `/task` section added to `/help`
- [x] 20 tests in `tests/test_task_mgmt.py`

### Priority model summary
| Source | Score effect |
|---|---|
| `urgent:` prefix at capture | +10.0 (permanent until rescored) |
| `/task urgent` | sets to 10.0 |
| `/task boost` | +3.0 |
| Due today / overdue | +7.0 (force-printed regardless of budget) |
| Due tomorrow | +5.0 |
| Due ≤3d | +3.0 |
| Due ≤7d | +1.5 |
| Due ≤14d | +0.5 |
| Each carry-over | +1.0 |
| `/task snooze N days` | resets due_date forward, re-scores lower |

---

## Phase 6 — Habit Stages (Developing / Maintaining) ✅ Complete
**Goal: enforce focus on habit formation while keeping established habits on paper.**

Habit science says build one habit at a time. This phase adds a two-stage model:
- **Developing** (≤ 3 active at once): dedicated slip per habit, full progress bar, maximum emphasis
- **Maintaining** (unlimited): all habits on one shared "maintenance block" slip, compact checklist rows

### 6.1 Schema & Migration

- [x] Add migration 3: `ALTER TABLE habits ADD COLUMN stage TEXT NOT NULL DEFAULT 'developing'`
- [x] Add migration 4: `ALTER TABLE habits ADD COLUMN consecutive_windows INTEGER NOT NULL DEFAULT 0`
- [x] Add migration 5: `ALTER TABLE habits ADD COLUMN promoted_at TEXT`
- [x] Update `db/models.py` — add `stage`, `consecutive_windows`, `promoted_at` fields to `Habit`
- [x] Update `db/queries.py` — `_row_to_habit`, `create_habit`, `update_habit` include all new fields
- [x] Update `db/queries.py` — `update_habit_stage`, `increment_habit_consecutive_windows`, `reset_habit_consecutive_windows`, `count_developing_habits`

### 6.2 Formatter — Stage Indicators & Quota in Chains ✅ (pre-Phase 6 partial)

- [x] `render_habit`: show `[*] ` prefix for developing habits; no prefix for maintaining
- [x] `render_chain`: replaced `[+] ` prefix with ` │` box-drawing connector between habits
- [x] `render_chain`: add optional `progress` param — shows per-habit quota slots when provided
- [x] `render_chain`: show `[*] ` for developing members; no prefix for maintaining members
- [x] Extract `_days_left(window, today)` helper shared by both render functions
- [x] All changes hold the 42-char line invariant
- [x] `agents/morning.py` — `_build_chains` fetches per-habit progress and passes to `render_chain`

- [x] `render_maintenance_block(habits, stacks, today)` — one 42-char MAINTAIN slip for all maintaining items:
  - Standalone maintaining habit → `○ Habit name` + quota slots
  - All-maintaining stack → `○ A / │ / ○ B` with connector and per-habit quota slots
- [x] All formatter changes hold the 42-char line invariant

### 6.3 Morning Agent — Stage-Aware Assembly

- [x] Separate habits into developing and maintaining before assembly
- [x] Developing habits (standalone) → full habit slip each (`_build_standalone_habits` skips maintaining)
- [x] Mixed stacks (any developing member) → full chain slip (existing behaviour)
- [x] All-maintaining stacks + standalone maintaining habits → one `render_maintenance_block` slip via `_build_maintenance_block`
  - Energy cost: **1 pt** for the entire block
- [x] Update `_build_standalone_habits` and `_build_chains` to respect stage

### 6.4 Habit Limit Enforcement (Bot)

- [x] `bot/handlers/habits.py`: when adding a new developing habit, check count of active developing habits
- [x] If already at `HABIT_MAX_DEVELOPING` (3), bot replies with instruction to graduate one first
- [x] `/habit graduate [name]` — manual promotion; confirmation reply
- [x] `habit_grad:<action>:<habit_id>` inline button callback handler registered in `bot.py`
- [x] `agents/nl_config.py` — `"graduate"` added to `_HABIT_SYSTEM` action list

### 6.5 Auto-Promotion (Evening Agent)

- [x] After each quota window closes (Sunday for weekly, last day of month for monthly), `_check_window_promotions` increments or resets streaks
- [x] When `consecutive_windows >= HABIT_PROMOTION_THRESHOLD` (8): auto-promotes to 'maintaining', records `promoted_at`, sends Telegram notification
- [x] Promotion check runs before the early-return guard in `run_send` (fires even on quiet evenings)
- [x] Add `HABIT_MAX_DEVELOPING = 3` and `HABIT_PROMOTION_THRESHOLD = 8` to `config/settings.py`

### 6.6 /habit List Update

- [x] `/habit` command shows `[*] name` for developing and `○ name` for maintaining
- [x] Stage summary line at top: `N developing · M maintaining`

### 6.7 Tests

- [x] `test_formatter.py`: `[*]` marker for developing habits in `render_habit` and `render_chain`; `│` connector; progress lines in chain; mixed stages; width invariant holds
- [x] `test_formatter.py`: `render_maintenance_block` — circle prefix, progress slots, stack connectors, width invariant
- [x] `test_evening.py`: streak increment on quota met, streak reset on missed quota, window-close detection (Sunday/month-end), auto-promotion at threshold, no-op on non-boundary days
- [x] `test_morning.py`: all-maintaining habits aggregate into one block slip (energy=1); mixed stack stays as chain slip; maintaining habit skipped by standalone builder
- [x] `test_habits.py`: 3-habit developing limit enforced, `/habit graduate` promotes stage, `habit_grad_callback` updates DB, list shows stage markers

### 6.8 Per-Habit Energy Scoring

- [x] `Habit.energy_score` field added — `INTEGER NOT NULL DEFAULT 3`; migration 7 in `db/init.py`
- [x] `_habit_eff_energy(habit)` in `morning.py` — stored score +1 if developing, clamped to 5
- [x] `_build_chains` and `_build_standalone_habits` use `_habit_eff_energy` (not fixed `DEFAULT_ENERGY_SCORE`)
- [x] `_add_habit` in `bot/handlers/habits.py` calls `score_energy(name)` via Haiku at creation time
- [x] `agents/backfill_habit_energy.py` — one-shot script to retroactively score all existing habits
- [x] `update_habit_energy(conn, habit_id, energy_score)` added to `db/queries.py`

### 6.9 3am Energy Tracking

- [x] `daily_stats` table added — `(date TEXT PRIMARY KEY, energy_completed INTEGER NOT NULL DEFAULT 0)`; migration 6 in `db/init.py`; schema.sql updated
- [x] `_record_yesterday_energy(conn)` in `agents/rescore.py` — sums energy of tasks completed yesterday, upserts into `daily_stats` at 3am rescore

### 6.10 /more Command

- [x] `/more` in `bot/handlers/commands.py` — picks top-priority backlog task (respects business-hours deferral), prints one extra slip on demand, marks as printed
- [x] Registered in `bot/bot.py`; added to `/help`

### 6.11 Note Word-Wrap Fix

- [x] `_wrap_lines(text, prefix)` added to `agents/formatter.py` — full word-wrap into as many lines as needed (no 2-line cap)
- [x] `render_note` updated to use `_wrap_lines` instead of `_title_lines`; handles multi-paragraph text with blank-line preservation

### 6.12 Printer Diagnostic Command

- [x] `agents/printer_diag.py` — standalone diagnostic module: `run_diag()` opens one TCP connection, queries paper status, optionally prints test slip, pulls last 5 `print_log` entries; runnable as CLI
- [x] `/diag` in `bot/handlers/commands.py` — replies with connection status, paper level, recent print history
- [x] `/diag test` — same report plus prints a minimal test slip (probe + test share one connection)
- [x] Paper status query skipped for USB — RP820 does not respond to ESC/POS status over USB; works over TCP
- [x] Registered in `bot/bot.py`; added to `/help`

### 6.13 Printer: Ethernet

- [x] Printer switched from USB to Ethernet — `PRINTER_CONNECTION = "network"`, `PRINTER_IP = "192.168.1.87"` in `config/settings.py`
- [x] Paper status via ESC/POS now works (TCP only)
- [x] USB vendor/product IDs retained in settings as fallback reference

### Phase 6 Smoke Test
> Add a 4th developing habit via Telegram — bot prompts to graduate or add as maintaining.
> After 8 consecutive quota-met weeks, Telegram notification announces promotion.
> Morning print: developing habits on dedicated slips; all maintaining habits on one compact block.
> Mixed stack prints as full chain slip with progress bar for developing, checkbox for maintaining.
> `/more` prints one extra task on demand. `/diag test` confirms printer connectivity and fires a test slip.

---

## Phase 7 — Carry-over Summary Slip ✅ Complete
**Goal: stop reprinting unfinished tasks as full slips — yesterday's paper still exists.**

Carried-over tasks were being reprinted each morning as full TASK slips (e.g. "do laundry"
again and again), wasting paper. Since the previous slip is still physically on the desk, a
carry-over now appears only as one line on a single disposable **CARRY-OVER summary slip**.
The summary is designed to extend later with calendar / weather / reminders / birthdays via iMCP.

- [x] `config/settings.py` — `CARRYOVER_ESCALATE_THRESHOLD = 3`
- [x] `agents/formatter.py` — `render_carryover_summary(tasks, today)`: one disposable slip,
      one line per carry-over (`[<] title  (n)`), holds the 42-char invariant
- [x] `agents/morning.py` — split backlog into carry-over (`carryover_count > 0`) vs fresh:
  - Non-due, non-escalated carry-overs → one CARRY-OVER summary slip, printed last,
    exempt from energy budget and `MAX_SLIPS`
  - Fresh (never-carried) tasks alone feed `select_batch` — full budget freed for new work
  - Escalated carry-overs (`carryover_count >= CARRYOVER_ESCALATE_THRESHOLD`) → full
    `render_carryover` slip again (chronically-avoided tasks regain prominence)
  - Due-today / overdue carry-overs keep their existing prominent full slip (not double-listed)
- [x] Summary-slip tasks are still `mark_task_printed`'d so they remain in the evening
      check-in keyboard (driven by `get_printed_today`); ignored ones auto-complete at 10pm
- [x] `test_morning.py` — carry-over on summary not full slip; marked printed for evening;
      excluded from fresh budget; escalation; summary-only batch; due carry-over full slip
- [x] `test_formatter.py` — `render_carryover_summary` header, listing, count, width invariant

### Phase 7 Smoke Test
> Carry "do laundry" over at evening. Next morning: it appears once on a CARRY-OVER summary
> slip (not a full slip), the freed budget surfaces a new task, and it still shows in the 9pm
> check-in. After 3 carryovers it escalates back to a full slip.

---

## Phase 3.5 — Accuracy Fixes ✅ Complete

### 3.5.1 NL Constraint Extraction ✅
- [x] `_TRIAGE_SYSTEM` prompt updated with `constraint_type`/`constraint_note` fields and explicit constraint rules
- [x] `triage_task()` returns 6-tuple: `(clean_title, energy, minutes, due_date, note, constraint)`; max_tokens bumped to 256
- [x] `capture.py` merges inline bracket-tag constraint with triage-inferred constraint (`effective_constraint = inline_constraint or triage_constraint`)

**Tests:** 4 new NL constraint tests in `test_triage.py`

### 3.5.2 Clearer Bot Reply Format ✅
- [x] Reply rewritten from mechanical `"Got it: *title*\n⚡ energy N · ~Xm"` to conversational `"Got it — *title*\nPrinting {note} · ~Xm · E=N\n⚠️ constraint"`
- [x] Constraint note shown for all constraint types (business_hours, weekend_only, weekday_only, custom_window)

### 3.5.3 Subtask Parent Reference on Morning Slip ✅
- [x] `morning.py` imports `render_subtask` and `get_task`
- [x] New `_render_task_slip(task, conn, today)` helper: fetches parent and calls `render_subtask` if `parent_id` set; falls back to `render_oneoff` if parent missing
- [x] `task_slips` assembly uses `_render_task_slip` instead of bare `render_oneoff`

**Tests:** 3 new subtask rendering tests in `test_morning.py`

---

## Phase 3.6 — Habit Check-In Redesign ✅ Complete

Replaced the plain-text pace nudge with an interactive inline keyboard that matches the task carryover UI pattern.

### 3.6.1 Configurable Check-In Mode ✅
- [x] `HABIT_COMPLETION_MODE = "optimistic"` added to `config/settings.py` ("optimistic" | "pessimistic")
- [x] `BOT_VERSION` bumped to `"0.08"`

### 3.6.2 Evening Agent — Habit Check-In Keyboard ✅
- [x] `_get_checkin_habits(conn, today)` — returns active habits where `should_print_today` is True
- [x] `_build_habit_keyboard(habits, mode)` — "✗ Missed: X" buttons in optimistic, "✓ Done: X" in pessimistic
- [x] `_already_logged_today(conn, habit_id, today)` — idempotency guard prevents double-logging on re-run
- [x] `run_send` in optimistic mode auto-logs completions at 9pm send time; pessimistic mode sends without logging
- [x] `run_send` signature: `_nudge_sender` replaced by `_habit_sender(habits, mode)`; `_today` injection added for testing
- [x] Task carryover keyboard "✓ Clear all" → "✓ All done"

### 3.6.3 Carryover Dynamic Label ✅
- [x] `_relabel_done_all(keyboard)` in `carryover.py` — relabels "done_all" button to "✓ Done the rest" after first carry tap
- [x] `carryover.handle` applies `_relabel_done_all` after each `carry:` tap

### 3.6.4 Habit Check-In Handler ✅
- [x] New `bot/handlers/habit_checkin.py` — handles `habit_alldone`, `habit_nonedone`, `habit_missed:{id}`, `habit_done:{id}`
- [x] `habit_missed:` → `delete_todays_completion()` (undo auto-logged completion in optimistic)
- [x] `habit_done:` → `log_completion()` (log in pessimistic)
- [x] Dispatches on callback_data, not on `HABIT_COMPLETION_MODE` (robust to mode toggle)
- [x] `_remove_habit_row(keyboard, habit_id)` handles both `habit_missed:` and `habit_done:` prefixes
- [x] Registered in `bot.py` before carryover catch-all: `pattern='^habit_'`

### 3.6.5 New DB Helper ✅
- [x] `delete_todays_completion(conn, habit_id, today)` in `db/queries.py` — deletes most recent completion logged today, returns bool

**Tests:** 4 new habit keyboard/check-in tests in `test_evening.py`; 4 new relabeling tests in `test_carryover.py`; `test_habit_checkin.py` with 8 tests covering all dispatch branches

---

## Cross-Cutting Concerns

### Error Handling & Resilience
- [ ] All agents catch and log exceptions without crashing launchd process
- [ ] Claude API failures fall back gracefully (store raw input, notify via Telegram)
- [ ] DB connection failures log and retry

### Security
- [ ] `.env` file never committed to git
- [x] Telegram bot allowlist enforced
- [ ] SQLite DB file not world-readable (`chmod 600`)

### Logging
- [ ] Structured log format: `[timestamp] [agent] [level] message`
- [ ] Separate log files per agent: `morning.log`, `evening.log`, `bot.log`, `triage.log`
- [ ] Log rotation configured (max 10MB, keep 7 days)
- [x] Claude API token usage logged per call

### Configuration
- [ ] `.env` holds all secrets and environment-specific values
- [x] `config/settings.py` holds non-secret tunables:
  - `MORNING_HOUR = 7`, `EVENING_HOUR = 21`
  - `DAILY_ENERGY_BUDGET = 20`, `MAX_SLIPS = 8`
  - `CALENDAR_BUDGET_REDUCTION = 4`
  - `STALE_TASK_DAYS = 14`, `MAX_STACK_LENGTH = 3`
  - `DEFAULT_ENERGY_SCORE = 3`, `DEFAULT_HABIT_ENERGY = 3`
  - `HABIT_COMPLETION_MODE = "optimistic"` (optimistic | pessimistic)
  - `HABIT_MAX_DEVELOPING = 3`, `HABIT_PROMOTION_THRESHOLD = 8`
  - `PRINTER_CONNECTION = "network"`, `PRINTER_IP = "192.168.1.87"`, `PRINTER_PORT = 9100`
  - `SLIP_WIDTH = 42`

---

## Directory Structure

```
~/Dev/Slipstream/
├── .env                          # secrets — never committed
├── .env.example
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
│   ├── claude_client.py
│   ├── triage.py
│   ├── formatter.py              # all slip variants
│   ├── printer.py                # print_task / print_tasks + low-level print_slip / print_batch
│   ├── morning_static.py         # Phase 1 static batch (uses print_tasks)
│   ├── morning.py                # 7am agent: chain + stage-aware habit assembly
│   ├── evening.py                # 9pm carry-over, habit check-in, pace nudge, promotions
│   ├── rescore.py                # 3am nightly rescore + daily_stats energy tracking
│   ├── printer_diag.py           # /diag — connection check, paper status, print history
│   └── backfill_habit_energy.py  # one-shot: score energy for all existing habits
│
├── bot/
│   ├── bot.py
│   ├── security.py
│   └── handlers/
│       ├── capture.py
│       ├── commands.py           # /list /more /sl /note /diag /ping /help /version
│       ├── carryover.py
│       ├── habit_checkin.py      # habit_done/missed/alldone/nonedone callbacks
│       ├── habits.py
│       ├── recurring.py
│       └── stacks.py
│
├── config/
│   └── settings.py
│
├── launchd/
│   ├── com.slipstream.morning.plist
│   └── com.slipstream.evening.plist
│
├── tests/
│   ├── conftest.py               # db_conn fixture + --hardware flag
│   ├── helpers.py                # DummyPrinter
│   ├── test_db.py
│   ├── test_formatter.py
│   ├── test_printer.py
│   ├── test_triage.py
│   ├── test_claude_client.py
│   ├── test_evening.py
│   ├── test_morning.py
│   ├── test_habits.py
│   ├── test_carryover.py
│   ├── test_task_mgmt.py
│   └── test_hardware.py          # --hardware only
│
├── web/
│   └── app.py
│
└── logs/                         # gitignored
```

---

## Dependency Stack

| Library | Purpose |
|---|---|
| `python-telegram-bot` | Telegram bot framework |
| `anthropic` | Claude API client |
| `python-escpos` | Thermal printer ESC/POS control |
| `pyusb` + libusb (brew) | USB backend for python-escpos |
| `sqlite3` | Built-in |
| `flask` | Web debug UI |
| `python-dotenv` | Load `.env` file |
| `pytest` | Test runner |
| `loguru` | Structured logging |
| `pyyaml` | Seed data import |

---

## Definition of Done (Per Phase)

| Phase | Done When |
|---|---|
| 1 — Foundation | ✅ Printer reliably prints via Ethernet (192.168.1.87:9100) at 7am after mac mini reboot. 185 tests pass. |
| 2 — Telegram Bot | Tasks captured via phone print next morning. Evening carry-over works. |
| 3 — Intelligence | "Clean the apartment" decomposes correctly. Weekend calls defer. Stale tasks surface. |
| 4 — Habits & Stacks | Habits configured via bot. Chains print as single slips. Weekly digest arrives. |
| 5 — Task Management | ✅ `/task urgent/boost/snooze/due/cancel/rename/info` all work via NL. |
| 6 — Habit Stages | 3-developing cap enforced. Auto-promotion fires at 8 weeks. Maintaining habits share one slip. |

---

## Nice-to-Have Features (Future)

- **Bonus slip on full completion** — if the morning agent detects that all printed tasks are marked done before the evening agent runs, automatically pull one random backlog task (weighted by `priority_score`, skipping any already printed today) and print it as an additional slip. Keeps the printer useful on productive days without inflating the daily budget.
