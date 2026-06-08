"""Weekly digest agent — Sunday evening summary via Telegram.

Covers the current week:
  - Per-habit quota completion rates
  - Backlog size with carryover breakdown
  - Morning prints this week

Run directly:  python agents/digest.py
"""
from __future__ import annotations

import asyncio
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from loguru import logger

from agents.habit_tracker import days_left_in_window, get_progress
from config.log_setup import setup
from config.settings import DB_PATH
from db.init import get_connection
from db.queries import list_active_habits, list_tasks_by_status


def _week_start(today: date) -> datetime:
    monday = today - timedelta(days=today.weekday())
    return datetime(monday.year, monday.month, monday.day)


def _build_message(conn, today: date) -> str:
    ws = _week_start(today)
    week_label = ws.strftime('%b %-d')

    # Morning prints this week
    prints_count = conn.execute(
        "SELECT COUNT(*) FROM print_log WHERE print_type='morning' AND datetime(printed_at) >= ?",
        (ws.isoformat(),),
    ).fetchone()[0]

    # Backlog stats
    backlog = list_tasks_by_status(conn, 'backlog')
    carried = [t for t in backlog if t.carryover_count > 0]

    # Habit completion rates
    habits = list_active_habits(conn)
    habit_lines = []
    for h in habits:
        done, quota = get_progress(conn, h, today)
        met = done >= quota
        pct = int(done / quota * 100) if quota else 0
        check = ' ✓' if met else ''
        habit_lines.append(f"• {h.name}: {done}/{quota} ({pct}%){check}")

    lines = [f"*Weekly digest* — week of {week_label}\n"]

    if habit_lines:
        lines.append("*Habits*")
        lines.extend(habit_lines)
        lines.append("")

    lines.append("*Backlog*")
    lines.append(f"{len(backlog)} tasks, {len(carried)} carried over")
    lines.append("")
    lines.append(f"Printed {prints_count} morning slip{'s' if prints_count != 1 else ''} this week.")

    return "\n".join(lines)


async def _send_async(message: str, token: str, chat_id: int) -> None:
    from telegram import Bot
    async with Bot(token) as bot:
        await bot.send_message(chat_id=chat_id, text=message, parse_mode='Markdown')


def run() -> None:
    setup('digest')
    today = date.today()

    conn = get_connection(DB_PATH)
    try:
        message = _build_message(conn, today)
    finally:
        conn.close()

    logger.info('digest: sending weekly summary')

    token = os.getenv('TELEGRAM_TOKEN', '').strip()
    if not token:
        logger.error('digest: TELEGRAM_TOKEN not set')
        sys.exit(1)

    try:
        from bot.security import ALLOWED_IDS
        if not ALLOWED_IDS:
            logger.error('digest: TELEGRAM_ALLOWED_USER_IDS not set')
            sys.exit(1)
        chat_id = next(iter(ALLOWED_IDS))
        asyncio.run(_send_async(message, token, chat_id))
        logger.info('digest: sent')
    except Exception as exc:
        logger.exception(f'digest: send failed: {exc}')
        sys.exit(1)


if __name__ == '__main__':
    run()
