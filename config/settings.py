from pathlib import Path

# Scheduling
MORNING_HOUR = 7
EVENING_HOUR = 21
CARRYOVER_TIMEOUT_HOUR = 22

# Morning batch — energy budget replaces fixed slip count
DAILY_ENERGY_BUDGET = 14       # total energy points available per morning
MAX_SLIPS = 8                  # hard cap on slip count even if budget allows more
CALENDAR_BUDGET_REDUCTION = 4  # max pts subtracted on a busy calendar day
DEFAULT_ENERGY_SCORE = 3       # assumed score for tasks with NULL energy_score

# Task lifecycle
STALE_TASK_DAYS = 14

# Habit stacks
MAX_STACK_LENGTH = 3

# Printer
PRINTER_IP = ""  # set via .env: PRINTER_IP
PRINTER_PORT = 9100
SLIP_WIDTH = 32  # characters at standard 58mm font

# Database
DB_PATH = Path(__file__).parent.parent / "slipstream.db"
