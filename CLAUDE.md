# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

---

## Working in This Repo

**After completing any work:** update `slipstream-project-plan.md` to mark completed checklist items (`[ ]` → `[x]`) and update the Phase status notes. This keeps the plan accurate as the source of truth for what's done. Always bump `BOT_VERSION` in `config/settings.py` if bot behaviour changed. After testing, commit without signing (`git -c commit.gpgsign=false`) and **immediately merge back into main before the session ends** — never leave a worktree branch alive across sessions, as it will fall behind and cause version drift.

---

## What This Is

Slipstream is a Python-based personal task management system that prints daily tasks as thermal receipt slips. The primary output surface is a **Rongta RP820 thermal receipt printer** (80mm width, 42 chars per line) connected via **Ethernet at 192.168.1.87, port 9100**. All interaction — task capture, carry-over, config — happens through a **Telegram bot**. Intelligence lives in a **Claude API triage layer**, not at input time.

USB IDs (retained for reference): VENDOR_ID=0x0FE6, PROD_ID=0x811E. Development and testing should use `agents/formatter.py` output to stdout until hardware is needed.

**iMCP is set up** — Apple Calendar, Contacts, and Reminders are available via MCP tools for context-aware features (calendar density for morning batch load, contact lookup, etc.).

---

## Project Status

**Phases 1–6 complete.** The system is fully operational.

- Phase 1: SQLite + Ethernet printer working, static slip output
- Phase 2: Telegram bot — capture, carry-over, evening check-in
- Phase 3: Claude triage — energy scoring, decomposition, dedup, constraint detection, priority scoring
- Phase 4: Habits & stacks — quota tracking, habit chaining, pace nudges
- Phase 5: Task lifecycle — `/task urgent/boost/snooze/due/cancel/rename/info`
- Phase 6: Habit stages — developing/maintaining, auto-promotion, per-habit energy, `/more`, `/diag`

The venv is at `.venv/` — activate with `source .venv/bin/activate` before running anything.

---

## Directory Structure

```
~/Dev/Slipstream/
├── .env                          # secrets — never committed
├── requirements.txt
├── db/
│   ├── schema.sql                # all table definitions (fresh install)
│   ├── init.py                   # initialise DB, run migrations (7 migrations)
│   ├── models.py                 # typed dataclasses per table
│   └── queries.py                # CRUD helpers
├── agents/
│   ├── claude_client.py          # Claude API wrapper (model param, token logging)
│   ├── triage.py                 # triage_task, extract_from_ramble, decompose, dedup
│   ├── scorer.py                 # priority scoring
│   ├── habit_tracker.py          # get_progress, get_pace, should_print_today, days_left_in_window
│   ├── nl_config.py              # NL parsers for /task, /habit, /recurring, /stack
│   ├── formatter.py              # renders all slip variants as 42-char thermal text
│   ├── printer.py                # Network(192.168.1.87, 9100) via python-escpos
│   ├── printer_diag.py           # /diag — connection check, paper status, recent print history
│   ├── morning.py                # 7am agent: stage-aware chain + task assembly
│   ├── morning_static.py         # Phase 1 static batch (kept for reference)
│   ├── rescore.py                # 3am nightly rescore + daily_stats energy tracking
│   ├── evening.py                # 9pm: carry-over keyboard, habit check-in, pace nudge, promotions
│   ├── digest.py                 # Sunday weekly digest
│   ├── notify.py                 # Telegram fallback when printer unreachable
│   ├── reprint_habits.py         # one-shot: reprint today's habit slips
│   └── backfill_habit_energy.py  # one-shot: score energy for all existing habits via Haiku
├── bot/
│   ├── bot.py                    # main entrypoint (python-telegram-bot)
│   ├── security.py               # @authorized decorator, TELEGRAM_ALLOWED_USER_IDS
│   └── handlers/
│       ├── capture.py            # free-text task capture; buy:/i:/breakdown:/ramble: prefixes
│       ├── commands.py           # /list /more /sl /note /diag /ping /help /version
│       ├── carryover.py          # carry:/done_all inline button callbacks
│       ├── habit_checkin.py      # habit_done/missed/alldone/nonedone callbacks
│       ├── habits.py             # NL habit management + habit_grad_callback
│       ├── recurring.py          # NL recurring task management
│       ├── stacks.py             # habit stack management
│       ├── task_mgmt.py          # /task command handler
│       ├── dedup.py              # dedup:merge/keep/replace callbacks
│       ├── shopping.py           # shop_print callback
│       └── stale.py              # stale:keep/delete callbacks
├── config/
│   ├── settings.py               # non-secret tunables (see below)
│   └── log_setup.py              # loguru structured logging setup
├── launchd/                      # macOS LaunchAgent plists
│   ├── com.slipstream.morning.plist     # 7am
│   ├── com.slipstream.evening.plist     # 9pm
│   ├── com.slipstream.evening-timeout.plist  # 10pm
│   ├── com.slipstream.rescore.plist     # 3am
│   ├── com.slipstream.bot.plist         # persistent daemon
│   └── com.slipstream.digest.plist      # Sunday 8pm
├── tests/
│   ├── conftest.py               # db_conn fixture, --hardware flag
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
│   ├── test_dedup.py
│   ├── test_habit_checkin.py
│   └── test_hardware.py          # --hardware flag only
├── web/
│   └── app.py                    # Flask debug UI (table browser/editor, port 5001)
└── logs/                         # gitignored
```

---

## Commands

```bash
# Activate venv (always do this first)
source .venv/bin/activate

# Run tests
pytest tests/

# Run a single test file
pytest tests/test_formatter.py -v

# Manually trigger an agent
launchctl start com.slipstream.morning
launchctl start com.slipstream.bot   # restart bot

# Check launchd logs
tail -f /tmp/slipstream-morning.log
tail -f /tmp/slipstream-evening.log
tail -f /tmp/slipstream-bot.log

# Printer diagnostics
python agents/printer_diag.py
python agents/printer_diag.py test   # also prints a test slip

# Initialise / migrate the database
python db/init.py

# Backfill habit energy scores (run once after adding habits pre-Phase 6)
python agents/backfill_habit_energy.py
```

---

## Key Architectural Rules

### Slip formatting
- **42-char line limit** at standard thermal font (80mm roll)
- All slip variants are defined in `agents/formatter.py` — never format slip text inline elsewhere
- Slip variants: one-off task, carried-over task, decomposed subtask, habit (developing/maintaining), habit chain, MAINTAIN block, recurring, shopping list, note
- `_wrap_lines` for notes (unlimited lines); `_title_lines` for task titles (2-line cap)
- Emojis in slip text must be tested on physical hardware — not all render correctly

### Task lifecycle
Tasks move through statuses: `inbox → backlog → printed → done / cancelled`. The morning agent changes `backlog` to `printed`; the evening agent resolves `printed` to `done` or back to `backlog` (carry-over). `i:` tasks are triaged and immediately printed (`print_type='morning'`) — they behave exactly like morning tasks at evening check-in.

### Morning agent assembly order
1. Build habit chains first — stacks with ≥1 developing habit → full chain slip; all-maintaining stacks → maintenance block
2. Standalone developing habits → full habit slip each
3. All maintaining habits + all-maintaining stacks → one shared `MAINTAIN` block (energy = 1)
4. Surface high-priority recurring items in advance window
5. **Due-today / overdue tasks** — force-inserted at habit priority, exempt from budget; always print regardless of remaining energy
6. Fill remaining slots with scored one-off tasks until energy budget is spent
7. Check calendar load via iMCP — busy days reduce budget by up to 4 pts
8. **Energy budget: 20 pts/day** (`DAILY_ENERGY_BUDGET`); **hard cap: 8 slips** (`MAX_SLIPS`)
9. Always include ≥1 task with `energy_score` ≤ 2; never >2 tasks with `energy_score` = 5
10. Tasks with NULL `energy_score` treated as 3; habits use `energy_score + 1 if developing` (clamped to 5)

### Triage agent
A Python module (`agents/triage.py`) called inline by the bot handler — not a separate process. Subtasks and model selection:
- **`triage_task`** (Haiku): normalises NL title + energy 1–5 + scheduling (due_date + note) in one call
- **`extract_from_ramble`** (Sonnet): brain-dump extraction, Eisenhower matrix grading
- **Decomposition** (Sonnet): breaks tasks into subtasks linked by `parent_id`. `breakdown:` prefix only.
- **Deduplication** (Haiku): semantic similarity check against existing backlog

Capture prefixes: plain text → task, `buy:` → shopping list, `i:` → triage + immediate print as morning task (no dedup, `print_type='morning'`), `breakdown:` → decompose, `ramble:` → brain-dump extraction.
Constraint tags (appended to any task title): `[biz]`, `[biz: hours]`, `[weekend]`, `[weekday]`, `[hours: ...]` — parsed without an API call.

### Habit stages
- **Developing** (≤3 active at once): full slip per habit, `[*]` prefix, +1 energy bonus (capped at 5)
- **Maintaining** (unlimited): compact `MAINTAIN` block, `○` prefix, energy = 1 for the whole block
- Auto-promotion: after `HABIT_PROMOTION_THRESHOLD` (8) consecutive quota-met windows, habit moves to maintaining; Telegram notification sent
- Manual graduation: `/habit graduate [name]` or inline button callback `habit_grad:<action>:<id>`

### Habit stacking design
Habits are independent rows in `habits`. A stack is an ordered array of `habit_id`s in `habit_stacks.steps` (max 3). Stack is a **print-together hint, not a constraint** — a habit in a stack still fires as standalone on days the stack doesn't print.

### Printer interface
`agents/printer.py` connects to `Network("192.168.1.87", 9100)` via `python-escpos`. Always check reachability before printing. On failure: send task list as Telegram message (`notify.py`) and create a "check printer" task in the backlog. Log all print jobs to `print_log`. Paper status queries work over TCP (not USB — the RP820 ignores ESC/POS status commands over USB).

### Bot security
Hard-check sender's user ID against allowlist (`TELEGRAM_ALLOWED_USER_IDS` in `.env`). Silently ignore any other sender.

### Scheduling
All agents run as macOS launchd user agents (`~/Library/LaunchAgents/`). Morning 7am, evening 9pm, timeout 10pm, rescore 3am, digest Sunday 8pm. Bot runs as persistent daemon. All agents must catch top-level exceptions and log — a crash must not kill the launchd process.

### Config management
All habit/recurring/stack changes happen via the Telegram bot using NL interpreted by Claude. `config/settings.py` holds non-secret tunables — never put secrets there.

### Logging
Structured format via loguru: `[timestamp] [agent] [level] message`. One log file per agent under `/tmp/slipstream-*.log`. Claude API token usage logged per call for cost tracking.

---

## Data Model Quick Reference

Tables: `tasks`, `habits`, `habit_completions`, `habit_stacks`, `recurring`, `print_log`, `shopping_items`, `daily_stats`, `schema_version`.

Key fields:
- `tasks.status`: `inbox | backlog | printed | done | cancelled`
- `tasks.print_type`: `morning` (all printed tasks; `on_demand` is a legacy value no longer written)
- `tasks.constraints`: JSON blob — `{"type": "business_hours", "note": "Mon–Fri 9am–5pm"}`
- `tasks.energy_score`: `INTEGER 1–5`, set by triage (Haiku); NULL treated as 3
- `tasks.estimated_minutes`: `INTEGER`, triage estimate; informational only
- `habits.stage`: `developing | maintaining`
- `habits.energy_score`: `INTEGER NOT NULL DEFAULT 3`, set by Haiku at creation
- `habits.consecutive_windows`: streak counter for auto-promotion
- `habit_stacks.steps`: JSON ordered array of `habit_id`s (max 3 steps)
- `print_log.outcome`: `pending | cleared | carried_over | dropped | error`
- `daily_stats.energy_completed`: total energy of tasks completed that day (set at 3am rescore)

---

## Settings Reference (`config/settings.py`)

| Setting | Default | Purpose |
|---|---|---|
| `DAILY_ENERGY_BUDGET` | 20 | Total energy pts available per morning |
| `MAX_SLIPS` | 8 | Hard cap on slip count |
| `DEFAULT_ENERGY_SCORE` | 3 | Assumed score for tasks with NULL energy_score |
| `DEFAULT_HABIT_ENERGY` | 3 | Fallback when habit energy scoring fails |
| `HABIT_COMPLETION_MODE` | `"optimistic"` | Auto-log at 9pm; tap Missed to undo |
| `HABIT_MAX_DEVELOPING` | 3 | Max habits in developing stage at once |
| `HABIT_PROMOTION_THRESHOLD` | 8 | Consecutive quota-met windows to auto-promote |
| `STALE_TASK_DAYS` | 14 | Days before a backlog task surfaces for review |
| `CARRYOVER_ESCALATE_THRESHOLD` | 3 | Carry-overs list on a summary slip until this many carryovers, then print a full slip again |
| `PRINTER_CONNECTION` | `"network"` | `"usb"` or `"network"` |
| `PRINTER_IP` | `"192.168.1.87"` | Rongta RP820 static IP |
| `PRINTER_PORT` | 9100 | ESC/POS TCP port |
| `SLIP_WIDTH` | 42 | Characters per line at 80mm thermal font |

---

## Dependencies

```
python-telegram-bot   # Telegram bot framework
anthropic             # Claude API client
python-escpos         # Thermal printer ESC/POS control via TCP
pyusb + libusb        # USB backend (retained; not active in network mode)
python-dotenv         # Load .env
flask                 # Web debug UI
pytest                # Test runner
loguru                # Structured logging
pyyaml                # Seed data import
```
