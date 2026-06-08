"""
Static morning batch agent — hardcoded task list for hardware smoke testing.
Run directly:  python agents/morning_static.py
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

# Allow direct execution from the project root or agents/ directory
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from loguru import logger

from agents.formatter import render_morning_header, render_oneoff
from agents.printer import check_reachable, print_batch
from config.settings import DB_PATH
from db.init import get_connection
from db.models import Task

logger.add('/tmp/slipstream-morning.log', rotation='7 days', level='INFO')

TASKS = [
    Task(title='Write daily journal entry',        energy_score=2, estimated_minutes=15),
    Task(title='Review open pull requests',         energy_score=3, estimated_minutes=30),
    Task(title='Reply to pending emails',           energy_score=2, estimated_minutes=20),
    Task(title='Read one chapter of current book',  energy_score=1, estimated_minutes=25),
]


def run() -> None:
    today = date.today()

    if not check_reachable():
        logger.error('Printer not reachable — aborting morning batch')
        sys.exit(1)

    energy_used = sum(t.energy_score or 3 for t in TASKS)
    slips = [
        render_morning_header(today, task_count=len(TASKS), energy_used=energy_used, budget=14),
        *[render_oneoff(t, today=today) for t in TASKS],
    ]

    conn = get_connection(DB_PATH)
    try:
        success = print_batch(slips, print_type='morning', conn=conn)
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
