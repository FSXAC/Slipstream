# Slipstream

Personal task management via thermal receipt slips. Tasks print at 7am; carry-overs, habit nudges, and stale task reviews close the loop at 9pm. Intelligence lives in a Claude API triage layer, not at input time. All interaction — capture, config, feedback — happens through a Telegram bot.

```
Phase 1 — Foundation            SQLite + printer working, static morning batch        ✅
Phase 2 — Telegram Bot          Capture, carry-over, and config via bot               ✅
Phase 3 — Intelligence          Triage agent, decomposition, constraint lookup        ✅
Phase 4 — Habits & Stacks       Quota tracking, habit stacking, pace nudges           ✅
Phase 5 — Task Lifecycle Mgmt   Priority escalation/deferral via /task command        ✅
Phase 6 — Habit Stages          Developing/maintaining stages, auto-promotion         ✅
```

---

## How it works

Each morning at 7am, Slipstream assembles a batch of up to 8 slips from:

1. **Habit chains** — stacked habits that print as a single combined slip
2. **Standalone habits** — habits due today that aren't part of a chain
3. **Recurring tasks** — maintenance items approaching their due date
4. **Due-today / overdue tasks** — always printed, exempt from energy budget
5. **One-off tasks** — backlog tasks ranked by priority, filling remaining energy budget

The batch is printed to a Rongta RP820 thermal receipt printer. You peel off the slips, stick them on the fridge, and work through them. Completed slips get thrown away — no "mark as done" step needed.

At 9pm, the bot sends a carry-over keyboard for any tasks you printed but didn't finish. Tap carry to reschedule, or "Clear all" if you're done. At 10pm, any remaining printed tasks auto-close as done.

---

## Prerequisites

| Requirement | Notes |
|---|---|
| Python 3.11+ | Tested on 3.11 |
| macOS | launchd scheduling; other platforms need a cron equivalent |
| [Homebrew](https://brew.sh) | For libusb (USB printer backend) |
| libusb | `brew install libusb` — required by pyusb for USB printing |
| Rongta RP820 printer | 80mm paper, Ethernet at 192.168.1.87:9100 |
| Telegram bot token | From @BotFather |
| Anthropic API key | For triage, decomposition, and NL config parsing |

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

| Key | Value |
|---|---|
| `TELEGRAM_TOKEN` | Bot token from @BotFather |
| `TELEGRAM_ALLOWED_USER_IDS` | Your Telegram user ID (from @userinfobot) |
| `ANTHROPIC_API_KEY` | API key from console.anthropic.com |
| `PRINTER_IP` | IP of the printer (Ethernet mode only — USB ignores this) |

### 3. Initialise the database

```bash
python db/init.py
```

Creates `slipstream.db`, runs all migrations, and seeds a handful of sample tasks.

### 4. Install and start the bot daemon

```bash
cp launchd/com.slipstream.bot.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.slipstream.bot.plist
```

### 5. Install the scheduled agents

```bash
cp launchd/com.slipstream.morning.plist ~/Library/LaunchAgents/
cp launchd/com.slipstream.evening.plist ~/Library/LaunchAgents/
cp launchd/com.slipstream.evening-timeout.plist ~/Library/LaunchAgents/
cp launchd/com.slipstream.rescore.plist ~/Library/LaunchAgents/
cp launchd/com.slipstream.digest.plist ~/Library/LaunchAgents/

launchctl load ~/Library/LaunchAgents/com.slipstream.morning.plist
launchctl load ~/Library/LaunchAgents/com.slipstream.evening.plist
launchctl load ~/Library/LaunchAgents/com.slipstream.evening-timeout.plist
launchctl load ~/Library/LaunchAgents/com.slipstream.rescore.plist
launchctl load ~/Library/LaunchAgents/com.slipstream.digest.plist
```

---

## Schedule

| Time | Agent | What it does |
|---|---|---|
| 7:00 am | `morning.py` | Assemble and print the daily batch |
| 9:00 pm | `evening.py` | Send carry-over keyboard; stale task review; habit pace nudges |
| 10:00 pm | `evening.py --timeout` | Auto-close any remaining printed tasks as done |
| 3:00 am | `rescore.py` | Re-score backlog priority (catches late-night task additions) |
| Sunday 8 pm | `digest.py` | Weekly summary: habit completion rates, backlog stats, morning slip count |

---

## Telegram bot commands

### Task management

| Command | What it does |
|---|---|
| `/task [command]` | Escalate, defer, cancel, or rename a task (see below) |
| `/list` | Show your backlog with due dates and constraint flags |
| `/sl` (or `/shoppinglist`) | Show shopping list with a Print & clear button |
| `/note [text]` | Print a freeform note slip immediately (preserves newlines) |
| `/ping` | Check the bot is alive |
| `/version` | Show the bot version |
| `/help` | Show all commands and capture syntax |

### Task management (`/task`)

| Example | What it does |
|---|---|
| `/task urgent call dentist` | Set priority to 10.0 — surfaces tomorrow |
| `/task boost model kit` | Add +3 to current priority |
| `/task snooze pay tax 2 weeks` | Defer by 14 days; re-scores immediately |
| `/task due call dentist friday` | Set due date; re-scores immediately |
| `/task cancel model kit` | Remove from backlog |
| `/task rename old title → new title` | Rename a task |
| `/task info call dentist` | Show priority, due date, energy, carryover count |

Task lookup is fuzzy — partial names work. If multiple tasks match, the bot lists them so you can be more specific.

### Habit management (`/habit`)

| Example | What it does |
|---|---|
| `/habit` | List all habits with this week's/month's progress |
| `/habit add meditate 5×/week` | Add a habit (NL parsed by Claude) |
| `/habit done meditate` | Log a completion for today |
| `/habit pause meditate` | Pause a habit (stops printing) |
| `/habit resume meditate` | Resume a paused habit |
| `/habit remove meditate` | Remove a habit permanently |

### Habit stack management (`/stack`)

| Example | What it does |
|---|---|
| `/stack` | List active stacks |
| `/stack meditate then journal` | Create a chain (habits created inline if they don't exist) |
| `/stack meditate then journal then stretch` | Three-habit chain (max 3) |
| `/stack remove meditate` | Remove the stack whose first habit is meditate |

Stacks are a **print hint, not a gate**: on days a stack doesn't print (e.g. a rest day for one habit), each habit still fires as a standalone slip. No habit is silently skipped because it belongs to a stack.

### Recurring task management (`/recurring`)

| Example | What it does |
|---|---|
| `/recurring` | List all recurring tasks with next due dates |
| `/recurring add pay credit card every month` | Add a recurring task (NL parsed by Claude) |
| `/recurring done pay credit card` | Mark done — advances next due date |
| `/recurring pause pay credit card` | Pause (stops surfacing until resumed) |
| `/recurring resume pay credit card` | Resume a paused recurring task |
| `/recurring remove pay credit card` | Remove permanently |

Recurrence patterns understood: `daily`, `weekly`, `monthly`, `yearly`, `every N days/weeks/months`.

---

## Task capture

Send any message to the bot to add a task. Special prefixes:

| Prefix | Behaviour |
|---|---|
| _(plain text)_ | Task added to backlog; Claude triages it (energy 1–5, due date, constraint) |
| `buy: oat milk` | Adds to shopping list (not the task backlog) |
| `i: model kit session` | Triages via Haiku and immediately prints as a normal task slip; appears in evening check-in, can be carried over |
| `breakdown: clean apartment` | Decomposes into subtasks via Claude (Sonnet); parent cancelled |
| `ramble: [brain dump]` | Extracts all actionable items from a stream-of-consciousness; grades each on the Eisenhower matrix — Q1/Q2 → backlog, Q3/Q4 → dropped |

### Constraint tags

Append to any task title to restrict when it prints:

| Tag | Meaning |
|---|---|
| `[biz]` | Mon–Fri 9am–5pm |
| `[biz: 9am-5pm ET]` | Custom business hours |
| `[weekend]` | Weekends only |
| `[weekday]` | Weekdays only |
| `[hours: 7am-3pm PT]` | Custom window |

Constrained tasks are automatically deferred on incompatible days.

---

## Morning batch intelligence

The morning agent builds each day's batch under two constraints:

- **Energy budget:** 20 pts/day (`DAILY_ENERGY_BUDGET`). Each task has an `energy_score` 1–5 (assigned by Claude Haiku at capture time; NULL treated as 3).
- **Hard cap:** 8 slips maximum (`MAX_SLIPS`).

Additional rules:
- Due-today and overdue tasks are always included regardless of budget
- Always include at least one task with `energy_score ≤ 2` (an "anchor" — something easy to start with)
- At most 2 tasks with `energy_score = 5` per batch
- Business-hours tasks are suppressed on weekends

If high-priority tasks couldn't fit (priority score ≥ 5.0, or `urgent:` prefix), the bot sends an overflow notification listing what got left out.

**Priority scoring** (`agents/scorer.py`) accounts for:
- Days until due date (+7.0 today/overdue, +5.0 tomorrow, +3.0 ≤3d, +1.5 ≤7d, +0.5 ≤14d)
- Carryover count (+1.0 per carry-over)
- `urgent:` prefix (+10.0)

---

## Deduplication

After capture, Claude Haiku checks whether the new task is semantically similar to anything already in the backlog. If a likely duplicate is found, the bot shows an inline keyboard:

- **Merge** — keep the existing task (new one discarded)
- **Keep both** — add as a separate task anyway
- **Replace** — replace the existing task with the new wording

---

## Slip format reference

All slips are 42 characters wide (80mm thermal font). The header is a full-width dashed rule with a label and date; body lines are plain text.

```
-- TASK ----------------------------- 2026-06-08
Review open pull requests and leave
comments
                               ~30min  E=3
```

```
-- HABIT ------------ ●●●○○ 3/5 week -
Meditate
5×/week — 3 done, 2 to go
```

```
-- CHAIN ---------------------------- 2026-06-08
Meditate
  ↓ then
Journal
  ↓ then
Stretch
```

```
-- CARRY(2) ------------------------- 2026-06-08
Call immunologist re: referral
                               ~15min  E=2  !
```

Slip types: `TASK`, `CARRY(N)`, `SUBTASK`, `HABIT`, `CHAIN`, `MAINTAIN`, `RECURRING`, `SHOPPING`, `NOTE`.
Each is a `render_*` function in `agents/formatter.py`.

---

## Run the test suite

```bash
source .venv/bin/activate

# All tests (hardware tests automatically skipped)
pytest tests/ -q

# Include printer hardware tests (printer must be connected and on)
pytest tests/ --hardware -v
```

561 tests covering DB, formatter, printer, triage, dedup, scoring, habits, stacks, recurring, morning agent, evening agent, carry-over, shopping, and security.

---

## Manual triggers

```bash
# Force a morning print right now
launchctl start com.slipstream.morning

# Send tonight's carry-over keyboard manually
launchctl start com.slipstream.evening

# Check logs
tail -f /tmp/slipstream-morning.log
tail -f /tmp/slipstream-evening.log
tail -f /tmp/slipstream-bot.log
```

---

## Python API

The printer module exposes a task-level API for scripts and agents:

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
    Task(title='Morning run',      energy_score=3, estimated_minutes=45),
    Task(title='Read one chapter', energy_score=1, estimated_minutes=25),
    Task(title='Review PRs',       energy_score=3, estimated_minutes=30),
])
```

Lower-level `print_slip(text, ...)` and `print_batch(slips, ...)` accept pre-formatted strings directly and are used internally by agents.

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
│   ├── formatter.py        # renders all slip variants as 42-char thermal text
│   ├── printer.py          # USB/Ethernet printer interface + print_task / print_tasks API
│   ├── morning.py          # 7am: chain assembly → habits → recurring → tasks; overflow notify
│   ├── morning_static.py   # hardcoded batch (Phase 1 smoke test)
│   ├── evening.py          # 9pm: carry-over keyboard, stale review, habit pace nudges
│   ├── digest.py           # Sunday 8pm: weekly summary via Telegram
│   ├── rescore.py          # 3am: re-score backlog priority
│   ├── habit_tracker.py    # window boundaries, progress, pace, should_print_today
│   ├── ondemand.py         # IF TIME slip on demand
│   ├── scorer.py           # priority_score calculation
│   ├── triage.py           # Claude Haiku/Sonnet: normalise, score, decompose, deduplicate
│   ├── nl_config.py        # NL parsers for /habit, /recurring, /stack (Sonnet)
│   ├── claude_client.py    # Anthropic API wrapper with model param + token logging
│   └── notify.py           # Telegram fallback on printer failure
├── bot/
│   ├── bot.py              # Telegram bot entrypoint
│   ├── security.py         # user ID allowlist
│   └── handlers/
│       ├── capture.py      # free-text task capture (all prefixes)
│       ├── commands.py     # /list /sl /note /ping /version /help
│       ├── habits.py       # /habit — add/done/pause/resume/remove/list
│       ├── recurring.py    # /recurring — add/done/pause/resume/remove/list
│       ├── stacks.py       # /stack — create/remove/list; inline habit creation
│       ├── carryover.py    # carry:/done_all inline button callbacks
│       ├── dedup.py        # dedup:merge/keep/replace callbacks
│       ├── shopping.py     # shop_print callback
│       └── stale.py        # stale:keep/delete callbacks
├── config/
│   └── settings.py         # non-secret tunables (times, budget, slip width, thresholds)
├── db/
│   ├── schema.sql          # all table definitions
│   ├── init.py             # init + migrations + seed data
│   ├── models.py           # typed dataclasses per table
│   └── queries.py          # CRUD helpers
├── launchd/                # macOS plist files (morning, evening, timeout, rescore, digest, bot)
├── tests/                  # 422 tests; hardware tests behind --hardware flag
├── web/
│   └── app.py              # Flask debug UI (port 5001)
├── .env.example
├── requirements.txt
└── slipstream.db           # gitignored
```
