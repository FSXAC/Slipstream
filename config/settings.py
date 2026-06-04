from pathlib import Path

# Scheduling
MORNING_HOUR = 7
EVENING_HOUR = 21
CARRYOVER_TIMEOUT_HOUR = 22

# Morning batch
MAX_MORNING_SLIPS = 6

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
