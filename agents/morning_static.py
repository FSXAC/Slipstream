"""
Static morning batch agent — hardcoded task list for hardware smoke testing.
Run directly:  python agents/morning_static.py
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from loguru import logger

from agents.printer import check_reachable, print_tasks
from config.settings import DB_PATH
from db.init import get_connection
from db.models import Task

logger.add('/tmp/slipstream-morning.log', rotation='7 days', level='INFO')

TASKS = [
    # Short, low energy — quick win to start the day
    Task(title='Write daily journal entry',                    energy_score=1, estimated_minutes=10),
    # Moderate — wraps to test two-line title rendering
    Task(title='Review open pull requests and leave comments', energy_score=3, estimated_minutes=30),
    # Business hours constraint — should show the ! note
    Task(title='Call accountant re: Q2 invoices',              energy_score=2, estimated_minutes=15,
         constraints={'type': 'business_hours', 'note': 'Mon-Fri 9am-5pm'}),
    # No time estimate — only energy shown in detail line
    Task(title='Deep work: finish triage module',              energy_score=4),
    # No metadata — no detail line at all
    Task(title='Take a 20-minute walk outside',                energy_score=1),
    # High energy, long session
    Task(title='Write up architecture decision doc',           energy_score=5, estimated_minutes=90),
    # Emoji in title — tests unicode width handling
    Task(title='\U0001F4B3 Pay Mastercard bill online',        energy_score=2, estimated_minutes=5),
    # Carryover-style (rendered as oneoff here for static test)
    Task(title='Fix flaky DB migration test',                  energy_score=3, estimated_minutes=25),
]


def run() -> None:
    today = date.today()

    if not check_reachable():
        logger.error('Printer not reachable — aborting morning batch')
        sys.exit(1)

    energy_used = sum(t.energy_score or 3 for t in TASKS)

    conn = get_connection(DB_PATH)
    try:
        success = print_tasks(TASKS, print_type='morning', conn=conn)
        conn.commit()
    finally:
        conn.close()

    if success:
        logger.info(f'Morning batch printed: {len(TASKS)} tasks, {energy_used} energy pts')
    else:
        logger.error('Morning batch failed')
        sys.exit(1)


if __name__ == '__main__':
    run()
