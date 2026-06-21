from pathlib import Path

# Scheduling
MORNING_HOUR = 7
EVENING_HOUR = 21
CARRYOVER_TIMEOUT_HOUR = 22

# Morning batch — energy budget replaces fixed slip count
DAILY_ENERGY_BUDGET = 20       # total energy points available per morning
MAX_SLIPS = 8                  # hard cap on slip count even if budget allows more
CALENDAR_BUDGET_REDUCTION = 4  # max pts subtracted on a busy calendar day
DEFAULT_ENERGY_SCORE = 3       # assumed score for tasks with NULL energy_score

# Task lifecycle
STALE_TASK_DAYS = 14
CARRYOVER_ESCALATE_THRESHOLD = 3  # carry-overs print as a compact summary slip until
                                  # carryover_count reaches this, then a full slip again

# Habit stacks
MAX_STACK_LENGTH = 3
DEFAULT_HABIT_ENERGY = 3      # fallback when energy_score is unavailable (API failure)
HABIT_COMPLETION_MODE = "optimistic"  # "optimistic" | "pessimistic"

# Habit stages
HABIT_MAX_DEVELOPING = 3       # max habits in 'developing' stage at once
HABIT_PROMOTION_THRESHOLD = 8  # consecutive quota-met windows to auto-promote

# Morning overflow notification
OVERFLOW_PRIORITY_THRESHOLD = 5.0  # notify if unprinted task has priority >= this

# Recurring
MAX_RECURRING_ADVANCE_DAYS = 7     # surface recurring items this many days before due

# Printer
PRINTER_CONNECTION = "network"  # "usb" or "network" — swap when Ethernet available
USB_VENDOR_ID = 0x0FE6
USB_PROD_ID   = 0x811E
PRINTER_IP = "192.168.1.87"
PRINTER_PORT = 9100
SLIP_WIDTH = 42        # characters at 80mm thermal font

# Database
DB_PATH = Path(__file__).parent.parent / "slipstream.db"

# App version
BOT_VERSION = "0.15"
