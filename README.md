# Slipstream

Personal task management via thermal receipt slips. Tasks print at 7am; carry-overs and habits close the loop at 9pm. Intelligence lives in a Claude API triage layer, not at input time.

```
Phase 1 — Foundation       SQLite + printer working, static morning batch  ✅
Phase 2 — Telegram Bot     Capture, carry-over, and config via bot          🔧
Phase 3 — Intelligence     Triage agent, decomposition, constraint lookup   🔧
Phase 4 — Habits & Stacks  Quota tracking, habit stacking, pace nudges      ⬜
```

---

## Prerequisites

| Requirement | Notes |
|---|---|
| Python 3.11+ | Tested on 3.11 |
| macOS | launchd scheduling; other platforms need a cron equivalent |
| [Homebrew](https://brew.sh) | For libusb (USB printer backend) |
| libusb | `brew install libusb` — required by pyusb for USB printing |
| Rongta RP820 printer | 80mm paper, USB or Ethernet (USB working; Ethernet deferred) |
| Telegram bot token | Phase 2+ only — not needed for Phase 1 |
| Anthropic API key | Phase 3+ only |

---

## Installation

### 1. Clone and create the virtual environment

```bash
git clone <repo-url>
cd Slipstream
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Environment file

```bash
cp .env.example .env
```

For Phase 1 (USB printing only), no `.env` values are required — the USB connection uses hardcoded vendor/product IDs. Fill in the other keys as each phase is enabled:

| Key | When needed | Value |
|---|---|---|
| `TELEGRAM_TOKEN` | Phase 2 | Bot token from @BotFather |
| `TELEGRAM_ALLOWED_USER_IDS` | Phase 2 | Your Telegram user ID (from @userinfobot) |
| `ANTHROPIC_API_KEY` | Phase 3 | API key from console.anthropic.com |
| `PRINTER_IP` | Ethernet mode | IP reserved for the printer on your router |

> **Note:** `PRINTER_IP` in `.env` is not yet read at runtime — set it directly in `config/settings.py` when Ethernet mode is needed. USB mode ignores it entirely.

### 3. Initialise the database

```bash
python db/init.py
```

This creates `slipstream.db`, runs all migrations, and seeds a handful of sample tasks for smoke testing.

---

## Verify the printer (USB)

```bash
# Check if the printer is reachable
python -c "from agents.printer import check_reachable; print(check_reachable())"

# Print a test batch (8 variety tasks)
python agents/morning_static.py
```

The printer must be powered on and connected via USB. If `check_reachable()` returns `False`, check that libusb is installed (`brew install libusb`) and that the USB cable is seated.

---

## Run the test suite

```bash
# All tests (hardware tests automatically skipped)
pytest tests/ -q

# Include printer hardware tests (printer must be connected and on)
pytest tests/ --hardware -v
```

Hardware tests exercise every slip type on real paper and are collected but skipped by default.

---

## Python API

The printer module exposes a task-level API for use in scripts and agents:

```python
from agents.printer import print_task, print_tasks
from db.models import Task

# Print a single task
print_task(Task(
    title='Call accountant re: Q2 invoices',
    energy_score=2,
    estimated_minutes=15,
    constraints={'type': 'business_hours', 'note': 'Mon-Fri 9am-5pm'},
))

# Print a batch in one printer connection
print_tasks([
    Task(title='Morning run',     energy_score=3, estimated_minutes=45),
    Task(title='Read one chapter', energy_score=1, estimated_minutes=25),
    Task(title='Review PRs',      energy_score=3, estimated_minutes=30),
])
```

Both functions:
- Format the task via `agents/formatter.py` (`render_oneoff`)
- Print a QR code (encodes the task title) above each slip
- Log each print to the `print_log` table when a DB connection is passed
- Return `True` on success, `False` on any printer or connection error

Lower-level functions `print_slip(text, ...)` and `print_batch(slips, ...)` accept pre-formatted slip strings directly and are used internally by agents.

---

## launchd scheduling (macOS)

The morning and evening agents run as launchd user agents.

```bash
# Copy plists to LaunchAgents
cp launchd/com.slipstream.morning.plist ~/Library/LaunchAgents/
cp launchd/com.slipstream.evening.plist ~/Library/LaunchAgents/

# Load them (survives reboot once loaded)
launchctl load ~/Library/LaunchAgents/com.slipstream.morning.plist
launchctl load ~/Library/LaunchAgents/com.slipstream.evening.plist

# Trigger manually to test
launchctl start com.slipstream.morning

# Check logs
tail -f /tmp/slipstream-morning.log
tail -f /tmp/slipstream-evening.log
```

The morning agent fires at **7:00 am** daily. The evening agent fires at **9:00 pm** (stub until Phase 2.5).

---

## Web debug UI

A minimal Flask interface for browsing and editing the SQLite database during development.

```bash
source .venv/bin/activate && python web/app.py
# Open http://127.0.0.1:5001
```

Features: table browser, per-row edit/delete, add rows, clear all data, full DB reset.

---

## Project structure

```
Slipstream/
├── agents/
│   ├── formatter.py          # renders all slip variants as 42-char thermal text
│   ├── printer.py            # USB/Ethernet printer interface + print_task / print_tasks API
│   ├── morning_static.py     # hardcoded morning batch (Phase 1 smoke test)
│   ├── evening.py            # evening agent stub (Phase 2.5)
│   ├── claude_client.py      # Anthropic API wrapper
│   └── triage.py             # energy scoring + task decomposition
├── bot/
│   ├── bot.py                # Telegram bot entrypoint
│   ├── security.py           # user ID allowlist
│   └── handlers/
│       ├── capture.py        # free-text task capture
│       └── commands.py       # /list /shop /ping /help
├── config/
│   └── settings.py           # non-secret tunables (times, budget, slip width)
├── db/
│   ├── schema.sql            # all table definitions
│   ├── init.py               # init + migrations + seed data
│   ├── models.py             # typed dataclasses per table
│   └── queries.py            # CRUD helpers
├── launchd/                  # macOS plist files
├── tests/
│   ├── conftest.py           # db_conn fixture + --hardware flag
│   ├── helpers.py            # DummyPrinter, print_slips_to_file
│   ├── test_db.py
│   ├── test_formatter.py
│   ├── test_printer.py
│   ├── test_triage.py
│   ├── test_claude_client.py
│   └── test_hardware.py      # printer hardware tests (--hardware flag)
├── web/
│   └── app.py                # Flask debug UI
├── .env.example
├── requirements.txt
└── slipstream.db             # gitignored
```

---

## Slip format reference

All slips are 42 characters wide (80mm thermal font). The header is a full-width dashed rule; body lines are plain text.

```
-- TASK ----------------------------- 2026-06-07
Review open pull requests and leave
comments
                               ~30min  E=3
```

Slip types: `TASK`, `CARRY(N)`, `SUBTASK`, `HABIT`, `CHAIN`, `RECURRING`, `IF TIME`, `SHOPPING`.
Each is a `render_*` function in `agents/formatter.py`.
