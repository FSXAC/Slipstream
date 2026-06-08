# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

---

## Working in This Repo

**After completing any work:** update `slipstream-project-plan.md` to mark completed checklist items (`[ ]` → `[x]`) and update the Phase status notes. This keeps the plan accurate as the source of truth for what's done.

---

## What This Is

Slipstream is a Python-based personal task management system that prints daily tasks as thermal receipt slips. The primary output surface is a **Rongta RP820 thermal receipt printer** (80mm width, 42 chars per line) currently connected via USB (Ethernet planned once a switch is available, port 9100). All interaction — task capture, carry-over, config — happens through a **Telegram bot**. Intelligence lives in a **Claude API triage layer**, not at input time.

USB IDs: VENDOR_ID=0x0FE6, PROD_ID=0x811E. Development and testing should use `agents/formatter.py` output to stdout until hardware is needed.

**iMCP is set up** — Apple Calendar, Contacts, and Reminders are available via MCP tools for context-aware features (calendar density for morning batch load, contact lookup, etc.).

---

## Project Status

Currently in **Phase 1 (Foundation)**. Phase 1.2 (directory structure, venv, `.gitignore`, `requirements.txt`, `config/settings.py`) and Phase 1.3 (full SQLite layer) are **complete**.

Remaining Phase 1 work: hardware setup (printer static IP, TCP test), launchd plists, and `agents/formatter.py` + `agents/printer.py` + `agents/morning_static.py`.

Phase 2 and beyond depend on Telegram bot credentials (`.env`). Phase 3 adds Claude API integration.

The venv is at `.venv/` — activate with `source .venv/bin/activate` before running anything.

---

## Directory Structure (To Be Created)

```
~/Dev/Slipstream/
├── .env                          # secrets — never committed
├── requirements.txt
├── db/
│   ├── schema.sql                # all table definitions
│   ├── init.py                   # initialise DB, run migrations
│   ├── models.py                 # typed dataclasses per table
│   └── queries.py                # CRUD helpers
├── agents/
│   ├── claude_client.py          # Claude API wrapper
│   ├── triage.py                 # decompose, deduplicate, enrich new tasks
│   ├── scorer.py                 # priority scoring
│   ├── habit_tracker.py          # quota tracking + pace logic
│   ├── formatter.py              # renders all slip variants as text
│   ├── printer.py                # Rongta RP820 TCP interface
│   ├── morning.py                # 7am agent: chain assembly + print
│   ├── ondemand.py               # immediate 〔IF TIME〕 slip
│   ├── evening.py                # 9pm carry-over + habit nudges
│   └── digest.py                 # Sunday weekly digest
├── bot/
│   ├── bot.py                    # main entrypoint (python-telegram-bot)
│   └── handlers/
│       ├── capture.py            # free-text task capture
│       ├── commands.py           # /list /sl /help
│       ├── carryover.py          # inline button callbacks
│       ├── habits.py             # NL habit management
│       ├── recurring.py          # NL recurring task management
│       └── stacks.py             # habit stack management
├── config/
│   └── settings.py               # non-secret tunables (times, limits)
├── launchd/                      # macOS daemon plists
└── tests/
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

# Run a single test
pytest tests/test_formatter.py::test_oneoff_slip -v

# Manually trigger an agent (once launchd plists are installed)
launchctl start com.slipstream.morning

# Check launchd logs
tail -f /tmp/slipstream-morning.log
tail -f /tmp/slipstream-evening.log

# Initialise / migrate the database
python db/init.py

# Check printer reachability
ping <printer-ip>
python -c "from agents.printer import check_reachable; print(check_reachable())"
```

---

## Key Architectural Rules

### Slip formatting
- **42-char line limit** at standard thermal font (80mm roll)
- All slip variants are defined in `agents/formatter.py` — never format slip text inline elsewhere
- Slip variants: one-off, carried-over, decomposed subtask, habit + progress, habit chain (with `↓ then`), recurring maintenance, on-demand `〔IF TIME〕`, shopping list
- Emojis in slip text must be tested on physical hardware — not all render correctly

### Task lifecycle
Tasks move through statuses: `inbox → backlog → printed → done / cancelled`. The morning agent changes `backlog` to `printed`; the evening agent resolves `printed` to `done` or back to `backlog` (carry-over). On-demand tasks go directly to `printed` and default to `dropped` (not `done`) if ignored at evening carry-over.

### Morning agent assembly order
1. Build habit chains first (stacked habits for today)
2. Surface high-priority recurring items in advance window
3. Fill remaining slots with scored one-off tasks until energy budget is spent
4. Check calendar load via iMCP — busy days reduce budget by up to 4 pts
5. **Energy budget: 14 pts/day** (`DAILY_ENERGY_BUDGET`); **hard cap: 8 slips** (`MAX_SLIPS`)
6. Always include ≥1 task with `energy_score` ≤ 2; never >2 tasks with `energy_score` = 5
7. Tasks with NULL `energy_score` (not yet triaged) are treated as 3 (medium)

### Triage agent
A Python module (`agents/triage.py`) called inline by the bot handler — not a separate process. Runs on tasks in `inbox` status and calls Anthropic API directly. Subtasks and model selection:
- **`triage_task`** (Haiku): single combined call — normalises NL title, scores energy 1–5, extracts scheduling (due_date + note). Replaces separate energy-scoring and intent-parsing steps.
- **`extract_from_ramble`** (Sonnet): brain-dump extraction — grades each extracted task on the Eisenhower matrix; Q1+Q2 → backlog, Q3+Q4 → dropped.
- **Decomposition** (Sonnet): breaks tasks into subtasks linked by `parent_id`. Only triggered by explicit `breakdown:` prefix.
- **Deduplication** (Haiku): checks semantic similarity against existing backlog. Excludes tasks printed today.

Capture prefixes: plain text → task, `buy:` → shopping list, `i:` → impulse IF TIME print, `breakdown:` → decompose, `ramble:` → brain-dump extraction.
Constraint tags (appended to any task title): `[biz]`, `[biz: hours]`, `[weekend]`, `[weekday]`, `[hours: ...]` — parsed without an API call.

`agents/claude_client.py` accepts a `model` parameter — Haiku is the default; Sonnet is passed explicitly for decomposition, ramble extraction, and NL config parsing. All triage steps fall back gracefully on API failure — never blocks capture.

### Habit quota logic
Habits have a `quota` and `window` (week/month). The morning agent checks pace before printing a habit slip: suppress if quota already met, print if behind pace or on a preferred day, send a Telegram nudge if `nudge_threshold` is breached. Window resets: weeks on Monday 00:00, months on the 1st. Habit completion is logged via Telegram, not inferred.

### Habit stacking design
Habits are independent rows in the `habits` table. A stack is an ordered array of `habit_id`s in `habit_stacks.steps` (max 3). This means habits must exist in the DB before they can be added to a stack — but the bot UX hides this: the `/stack` handler resolves names to IDs and **creates missing habits inline** if they don't exist yet.

Both interaction patterns should work:
- **Two-step**: create habits individually, then chain them ("add a habit: meditate 5×/week", then "stack: meditate → journal")
- **One-shot**: describe the full stack and let the handler create everything ("morning stack: meditate then journal, 5×/week")

**Key invariant — stacks are a print hint, not a constraint**: a habit that belongs to a stack still fires as a standalone slip on days when the stack doesn't print (e.g. a rest day for one of the other habits). The morning agent suppresses the standalone slip only when the stack is already being printed that day. This means no habit is ever silently skipped just because it's in a stack.

### Printer interface
`agents/printer.py` connects to `Network("<ip>", port=9100)` via `python-escpos`. Always check network reachability before printing. On failure: send the full task list as a Telegram message and create a "check printer" task in the backlog (high priority). Log all print jobs to `print_log` with `print_type` and `outcome`.

### Bot security
The Telegram bot must hard-check the sender's user ID against an allowlist (stored in `.env`). Silently ignore any other sender — no error reply.

### Scheduling
Agents run as macOS `launchd` user agents (plists in `~/Library/LaunchAgents/`). Morning agent at 7am, evening agent at 9pm. The bot runs as a persistent launchd daemon. All agents must catch top-level exceptions and log them — a crash must not kill the launchd process.

### Config management
After initial setup, all habit/recurring/stack config changes happen via the Telegram bot using NL interpreted by Claude API. Direct YAML file edits are only for bootstrapping. `habits.yaml` and `recurring.yaml` in the repo root are the seed data for the initial DB import.

### Logging
Structured format: `[timestamp] [agent] [level] message`. One log file per agent in `logs/` (gitignored). Log Claude API token usage per call for cost tracking.

---

## Data Model Quick Reference

The SQLite schema has six tables: `tasks`, `habits`, `habit_completions`, `habit_stacks`, `recurring`, `print_log`, and `shopping_items`. See `slipstream-project-overview.md` §9.3 for full column definitions.

Key fields:
- `tasks.status`: `inbox | backlog | printed | done | cancelled`
- `tasks.print_type`: `morning | on_demand` (set at print time, also in `print_log`)
- `tasks.constraints`: JSON blob — `{"type": "business_hours", "note": "Mon–Fri 9am–5pm"}`
- `tasks.energy_score`: `INTEGER 1–5`, set by triage (Haiku); NULL until triaged, treated as 3
- `tasks.estimated_minutes`: `INTEGER`, triage estimate; informational only
- `habit_stacks.steps`: JSON ordered array of `habit_id`s (max 3 steps)
- `print_log.outcome`: `cleared | carried_over | pending | dropped`

---

## Dependencies

```
python-telegram-bot   # Telegram bot framework
anthropic             # Claude API client
python-escpos         # Thermal printer control via TCP
python-dotenv         # Load .env
pytest                # Test runner
loguru                # Structured logging
```

`sqlite3` is stdlib — no install needed. `apscheduler` is available as a backup if launchd proves insufficient.
