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
PRINTER_CONNECTION = "usb"   # "usb" or "network" — swap when Ethernet available
USB_VENDOR_ID = 0x0FE6
USB_PROD_ID   = 0x811E
PRINTER_IP = ""  # set via .env: PRINTER_IP (network mode only)
PRINTER_PORT = 9100
SLIP_WIDTH = 42        # characters at 80mm thermal font
INTERIOR_WIDTH = 40    # SLIP_WIDTH - 2 (inside the │ borders)
CONTENT_WIDTH = 38     # INTERIOR_WIDTH - 2 (1-char padding each side)
MIN_SLIP_LINES = 8     # minimum total lines per slip including borders

# Database
DB_PATH = Path(__file__).parent.parent / "slipstream.db"
