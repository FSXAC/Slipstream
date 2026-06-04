# Slipstream — Receipt-Based Intelligent Task Tracker
### Project Overview & Architecture

---

## 1. Problem Statement

Existing productivity systems fail a specific type of user: someone with loose, organic task capture habits who needs structured, focused daily execution — without being pulled into app interfaces that create their own distraction.

Previous attempts at solving this (a YAML-driven morning checklist printed to paper) revealed the right intuitions but wrong execution:
- Static checklists disconnected from live calendar and reminder data became irrelevant fast
- "Oh, another checklist" — predictable output trains the brain to ignore it
- Paper is the right output medium — tactile, ambient, fridge-mountable, distraction-free
- But paper is one-way: no feedback loop, no completion signal, no adaptability

The core tension: **phone = interactive but distracting. Paper = focused but a dead end.**

Slipstream resolves this by keeping paper as the *output* surface and Telegram as the *input and feedback* surface — a messaging interface the user already inhabits, not a new app to learn.

---

## 2. Design Philosophy

### 2.1 Loose input, structured output
The user should never have to think about categories, priorities, or task structure at capture time. Just dump it in natural language. Intelligence lives in the middle layer, not at the edges.

### 2.2 Paper is intentional
The thermal receipt slip is not a fallback — it is the primary UX. Physical, ambient, fridge-mountable. Throwing it away is the completion gesture. No second step required.

### 2.3 Assume done, opt into carry-over
Default state after a day is: task complete. The user only acts when something *isn't* done. This removes the "mark as done" friction that makes two-step completion systems fail.

### 2.4 Bite-sized by design
Nothing prints that can't realistically be completed in a single day. The intelligence layer enforces this by decomposing large tasks before they reach the printer.

### 2.5 One messaging surface
All interaction — capture, carry-over, nudges, stale task review, config management — happens in a single Telegram bot thread. No new apps, no new habits beyond what the user already does. This includes managing recurring tasks and habits: the bot is the only interface, never raw config files.

### 2.6 The system should know what it doesn't know
If a task has constraints (office hours, deadlines, dependencies) the system surfaces them rather than silently printing something unactionable.

### 2.7 Habits stack, not pile
New habits anchor to existing behaviours rather than floating independently. Inspired by atomic habits: "after I do X, I will do Y." The system enforces short chains and warns against over-stacking.

### 2.8 On-demand is externalising a thought, not scheduling a commitment
If something is truly urgent, you do it immediately — you don't print a slip for it. On-demand printing exists to capture spontaneous thoughts before they disappear. These slips are explicitly low-pressure: "if I have time" rather than "I must do this today." The morning batch is your committed day. Everything after is opportunistic.

---

## 3. Task Taxonomy

Slipstream recognises three fundamentally different task types, each handled differently:

### 3.1 One-off tasks
A discrete action with a clear done state. "Call immunologist." "Buy mattress protector." Lives in SQLite, gets triaged, printed, discarded.

### 3.2 Recurring maintenance
Calendar-driven tasks with predictable due dates and real consequences if missed. "Pay property tax." "Replace air filter." Defined via bot interface, stored in config, surfaces automatically as due date approaches.

### 3.3 Habit / commitment tasks
Quota-based recurring commitments tracked within a time window. "4 gym sessions this week." "Run 3x this week." No single done state — it's a weekly quota. The morning agent checks pace and prints accordingly. Progress is reported each evening, not carried over.

---

## 4. Habit Stacking

Habit stacking is a first-class feature, not an add-on. New habits anchor to existing behaviours so the existing habit becomes the cue.

### 4.1 Anchor types

**Time anchor** — attach to a time of day:
```
morning_routine → meditate → journal → vitamins
```

**Habit anchor** — attach to another habit. Only prints on days the anchor prints:
```
gym_session → protein shake → 10-min stretch
```

**Context anchor** — attach to a situational trigger. Prints when relevant context is detected (e.g. outdoor activity on calendar):
```
leaving_house → check keys → check wallet → check camera
```

### 4.2 Slip format for stacked habits
Stacked habits print as a single slip with visual chaining:

```
--------------------------------
☕ MORNING COFFEE
   ↓ then
🧘  MEDITATE (10 min)
   ↓ then
📓  JOURNAL (5 min)
--------------------------------
```

The arrow makes the sequence feel inevitable. One slip, one chain.

### 4.3 Stack length guard
Stacks are capped at 3 items. The agent warns if a stack grows too long:

```
bot: ⚠️ That stack is now 4 items long.
     Longer chains are harder to maintain.
     Consider splitting into two stacks?
```

### 4.4 Bot interface for stacks
```
you:  stack meditation after my morning coffee
bot:  Got it. Stack added:
      ☕ Morning coffee → 🧘 Meditate
      Want to add another step or set a nudge?

you:  show my habit stacks
bot:  1. ☕ coffee → 🧘 meditate → 📓 journal
      2. 🏋️ gym → 🥤 protein shake
      Add, remove, or reorder?
```

---

## 5. Core User Flows

### Morning
1. 7am cron triggers morning agent
2. Agent assembles chains first, then fills remaining slots with standalone tasks (4–6 total)
3. Tasks print as individual thermal receipt slips
4. User grabs slips, puts them on the fridge
5. User works through them, discards completed ones physically

### Task Capture
1. User invokes Siri shortcut ("add task") or messages the Telegram bot
2. Natural language input: "remind me to call the dentist tomorrow" or "clean the whole apartment this weekend"
3. Triage agent processes immediately: decomposes, deduplicates, enriches, scores
4. Confirmation sent back via Telegram: "Got it — broken into 3 tasks. Printing 'Clean kitchen' tomorrow, rest queued."

### Config Management (recurring + habits)
All done via Telegram. No manual file editing after initial setup.
```
you:  add a habit — meditate 5x a week, weekdays only
bot:  Added: 🧘 MEDITATE, 5x/week, Mon–Fri.
      Stack it after another habit?

you:  add recurring — dentist cleaning every 6 months, next Aug 15
bot:  Added: 🦷 DENTIST CLEANING, due Aug 15,
      surfaces 14 days before. Recurs every 6 months.
```

### Evening Carry-over
1. 9pm — evening agent checks what printed that morning
2. Sends one Telegram message with inline buttons:
```
Today's tasks — carry any over?

[Call dentist]  [Pick up film]  [Review PR #42]

[Clear all]

habits this week:
🏋️ gym: 2/4 — on track ✓
🏃 run: 1/3 — falling behind ⚠️
```
3. User taps carry-over buttons or ignores
4. Ignored by 10pm = all one-off tasks cleared (assumed done)
5. Habit progress reported, not carried over — quota resets on window boundary

### Stale Task Review
1. Tasks sitting in backlog 14+ days without printing surface in evening message
2. Simple prompt: "⚠️ 'Fix bike tire' has been queued 14 days — still relevant? [Keep] [Delete]"
3. Forces conscious decision, prevents silent rot

### On-Demand Print
For spontaneous thoughts that surface during the day — not urgent enough to act on immediately, but worth capturing before they evaporate. Distinct from the morning batch: these are "if I have time" slips, not commitments.

```
you: print model kit session this afternoon
bot: Printed ↓ (if-time slip)
```

Rules:
- Prints immediately, no triage or scoring
- Visually distinct slip format — bracketed header signals low pressure
- Does appear in evening carry-over check, but defaults to drop (not carry) if ignored
- No daily limit — but bot does not warn or gate. User self-regulates.
- Task also enters backlog so it can surface in future morning batches if not done

### Shopping List Mode
Shopping items are reference, not daily tasks. A distinct print mode:
```
you:  I'm heading out to shop
bot:  Printing your shopping list now.
```
Prints one consolidated slip with all shopping items. Not part of the daily morning batch.

### Printer Failure
1. Print job fails → agent detects
2. Fallback: sends full task list as formatted Telegram message
3. Simultaneously creates a "refill printer / check connection" task in backlog, prioritised for today
4. User still has their list, system self-repairs tomorrow

---

## 6. The Triage Agent

The intelligence layer between loose capture and the printer. Runs hourly on new inputs.

### 6.1 Decomposition
Large or vague tasks get broken into atomic, single-day actions.

- Input: `"clean the entire apartment"`
- Output:
  - Today → `Clean kitchen` (printed tomorrow)
  - Backlog → `Clean living room`, `Clean bedroom` (queued, linked to parent)
- Slip shows: `CLEAN KITCHEN — part of: apartment clean (1/3)`

### 6.2 Constraint Lookup
Tasks with implicit time constraints get enriched:
- "Call dentist" on a Saturday → flagged as likely closed, suggested carry to Monday
- "Pick up prescription" → pharmacy hours checked
- Prevents printing unactionable tasks

### 6.3 Deduplication
New tasks checked against backlog for semantic similarity:
- "Book eye appointment" + existing "Call optometrist (3 weeks old)" → surfaced as likely duplicate
- User prompted to merge, replace, or keep both

### 6.4 Priority Scoring
Each task scored daily on:
- Explicit due date proximity
- Time-of-day constraints (call tasks earlier in the day)
- Backlog age (older = higher priority)
- Quick wins mixed in for momentum

### 6.5 Backlog Age Tracking
Every task has a created date, last-printed date, carry-over count. Age drives both priority promotion and stale-task surfacing.

---

## 7. Morning Agent — Slip Assembly Logic

The morning agent doesn't just select tasks — it assembles a coherent day with shape.

**Assembly order:**
1. Build habit chains first (anchored stacks for today)
2. Surface any high-priority recurring items due soon
3. Fill remaining slots with scored one-off tasks from backlog, stopping when energy budget is spent
4. Check calendar context via iMCP — busy days reduce available budget by up to 4 pts
5. Enforce bite-sized constraint — nothing unactionable prints

**Habit pace logic:**
- Check quota progress for current window
- Print habit slip if behind pace or on preferred day
- If significantly behind (nudge_threshold breached), send Telegram nudge alongside slip
- If quota already met for the week, suppress until next window

**Energy budget, not slip count.** Each task carries an `energy_score` (1–5, estimated by triage agent):
- 1 = ~5 min (quick admin), 3 = ~30 min (light chore), 5 = ~60–75 min (gym, side project)
- Daily budget: **14 pts** by default; reduced by iMCP calendar density on busy days
- Hard cap: **8 slips** regardless of remaining budget (visual limit)
- At least one score-1/2 task always included (quick win for momentum); max two score-5 tasks
- Habit chains count as their cumulative energy; a 3-step gym chain counts as ~5 pts total

---

## 8. Slip Formats

Individual thermal receipt slips (~58mm wide). One action or chain per slip.

**One-off task:**
```
--------------------------------
☐  CALL IMMUNOLOGIST
   Due: today
   ⚠️  Mon–Fri 9am–5pm only
   [TASK-0042]
--------------------------------
```

**Carried-over task:**
```
--------------------------------
☐  BUY MATTRESS PROTECTOR
   ↩ carried over (day 2)
--------------------------------
```

**Decomposed subtask:**
```
--------------------------------
☐  CLEAN KITCHEN
   part of: apt clean (1/3)
--------------------------------
```

**Habit slip with progress:**
```
--------------------------------
🏋️  GYM SESSION
    this week: 2 of 4 ✓✓○○
    pace: on track
--------------------------------
```

**Habit chain slip:**
```
--------------------------------
☕ MORNING COFFEE
   ↓ then
🧘  MEDITATE (10 min)
   ↓ then
📓  JOURNAL (5 min)
--------------------------------
```

**Recurring maintenance:**
```
--------------------------------
💳  PAY PROPERTY TAX
    Due: Jul 22 (19 days)
    ⚠️  High priority
--------------------------------
```

**On-demand / if-time slip:**
```
--------------------------------
〔 IF TIME 〕
🏗️  MODEL KIT SESSION
    added 4:32pm
--------------------------------
```

**Shopping list (consolidated):**
```
--------------------------------
🛒  SHOPPING LIST
   ○ Mattress protector
   ○ Roasted sesame dressing
   ○ Collagen
   ○ Electrolytes
   ○ Insect repellant
--------------------------------
```

---

## 9. Architecture

### 9.1 System Diagram

```
CAPTURE
  Siri Shortcut ──────────────────┐
  Telegram message ───────────────┤
  Jira webhook ───────────────────┤
                                  ↓
                         Telegram Bot API
                                  ↓
                 ┌────────────────┴───────────────┐
                 ↓                                ↓
          Triage Agent                    Config Manager
     (decompose, deduplicate,         (habits, recurring,
      enrich, score, age)              stacks via bot)
                 ↓                                ↓
                 └──────────────┬─────────────────┘
                                ↓
                         SQLite Backlog
                    (tasks, habits, stacks,
                     print log, config)
                                ↓
                ┌───────────────┼──────────────────┐
                ↓               ↓                  ↓
         Morning Agent   On-Demand Agent    Evening Agent
         (7am)           (any time)         (9pm)
         assemble chains  print immediately  carry-over prompt
         select tasks     〔 IF TIME 〕slip  habit progress
         format slips     enter backlog      stale task nudges
                ↓               ↓                  ↓
         Thermal Printer  Thermal Printer    Telegram Bot
                ↓               ↓
          Fridge / Desk   Desk / wherever
```

### 9.2 Components

| Component | Technology | Role |
|---|---|---|
| Capture interface | Telegram Bot API | Primary input/output/config surface |
| Voice capture | Siri Shortcut → Telegram API | On-the-go capture, no Reminders needed |
| Triage agent | Python + Claude API | Decompose, enrich, deduplicate |
| Config manager | Python + Claude API | Manage habits, recurring, stacks via NL |
| Task store | SQLite on Mac mini | All persistent state |
| Morning agent | Python + launchd (7am) | Assemble and print daily slips |
| On-demand agent | Python, triggered by bot | Immediately print 〔IF TIME〕slip |
| Evening agent | Python + launchd (9pm) | Carry-over, habit report, stale review |
| Printer | Rongta RP820 via Ethernet (port 9100) | Physical output with autocutter |
| Host | Mac mini M2 Pro (daily driver + server) | Agents run as background launchd daemons |
| Scheduling | macOS launchd | Native daemon management |

### 9.3 Data Model (SQLite)

**tasks**
```
id              TEXT PRIMARY KEY
title           TEXT
description     TEXT
status          TEXT        -- inbox, backlog, printed, done, cancelled
print_type      TEXT        -- morning | on_demand (set when printed)
parent_id       TEXT        -- for decomposed subtasks
source          TEXT        -- telegram, siri, jira
created_at      DATETIME
due_date        DATETIME
last_printed    DATETIME
carryover_count INTEGER DEFAULT 0
constraints     TEXT        -- JSON: office hours, deadlines, notes
priority_score  REAL
energy_score    INTEGER     -- 1–5 (set by triage agent / Haiku); NULL until triaged
estimated_minutes INTEGER   -- triage agent estimate; informational only
```

**habits**
```
id              TEXT PRIMARY KEY
name            TEXT
prints_as       TEXT
quota           INTEGER
window          TEXT        -- week | month
preferred_days  TEXT        -- JSON array
rest_days       TEXT        -- JSON array
nudge_threshold REAL
show_progress   BOOLEAN
notes           TEXT
active          BOOLEAN DEFAULT 1
```

**habit_completions**
```
id              TEXT PRIMARY KEY
habit_id        TEXT
completed_at    DATETIME
window_start    DATETIME    -- start of the quota window this belongs to
```

**habit_stacks**
```
id              TEXT PRIMARY KEY
anchor_type     TEXT        -- time | habit | context
anchor_id       TEXT        -- habit_id or time string or context key
steps           TEXT        -- JSON ordered array of habit_ids
active          BOOLEAN DEFAULT 1
```

**recurring**
```
id              TEXT PRIMARY KEY
name            TEXT
prints_as       TEXT
due_date        DATETIME
recurrence      TEXT        -- once | daily | weekly | monthly | quarterly | annual
advance_days    INTEGER
priority        TEXT        -- low | medium | high
constraints     TEXT        -- JSON
last_completed  DATETIME
active          BOOLEAN DEFAULT 1
```

**print_log**
```
id              TEXT PRIMARY KEY
task_id         TEXT
printed_at      DATETIME
slip_text       TEXT
print_type      TEXT        -- morning | on_demand
outcome         TEXT        -- cleared | carried_over | pending | dropped
```

---

## 10. What This Is Not

- Not a project manager — multi-day projects live in backlog, only atomic actions print
- Not a replacement for Jira — Jira is a source, not a destination
- Not Apple Reminders — Reminders is no longer in the stack; Telegram + Siri shortcut replaces it entirely
- Not a phone app — the phone is an input device and a fallback, never the primary surface
- Not a rigid system — structure lives in the output layer, not the input layer

---

## 11. Open Questions / Future Considerations

- **Jira integration depth** — pull assigned tickets automatically or only on explicit request?
- **Constraint lookup implementation** — Claude API call with web search, or cached business hours DB?
- **Analytics** — optional weekly digest: tasks completed, carry-over rate, habit quota hit rate. Useful calibration signal.
- **Calendar awareness depth** — currently reads events for context. Could block printing of certain tasks on event-heavy days automatically.
- **Multi-device** — MacBook as daily driver confirmed; mac mini stays as headless server running all agents.
- **Habit completion logging** — how does the user log a habit as done? Options: telegram reply, siri shortcut, or inferred from calendar (e.g. a logged run = run habit done).

---

## 12. North Star

> A system that knows you well enough to hand you the right 5 things every morning on a piece of paper — and gets out of the way for the rest of the day.
