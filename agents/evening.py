"""Evening agent — carry-over keyboard (9pm) and timeout cleanup (10pm).

Run as:
  python agents/evening.py           # 9pm: send keyboard
  python agents/evening.py --timeout # 10pm: mark remaining printed tasks as done

Uses a bare Bot (no Application/run_polling) to avoid PTB 409 conflict
with the running bot daemon.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Callable, Optional

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from loguru import logger
from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup

from config.log_setup import setup
from config.settings import DB_PATH
from agents.habit_tracker import days_left_in_window, get_pace, get_progress
from agents.scorer import score_priority
from config.settings import STALE_TASK_DAYS
from db.init import get_connection
from db.models import Task
from db.queries import (
    get_printed_today,
    get_stale_tasks,
    list_active_habits,
    list_tasks_by_status,
    update_task_priority,
    update_task_status,
)


def _build_keyboard(tasks: list[Task]) -> InlineKeyboardMarkup:
    rows = []
    for task in tasks:
        label = task.title[:32] if len(task.title) <= 32 else task.title[:31] + '…'
        rows.append([InlineKeyboardButton(f"↩ {label}", callback_data=f"carry:{task.id}")])
    rows.append([InlineKeyboardButton("✓ Clear all", callback_data="done_all")])
    return InlineKeyboardMarkup(rows)


async def _send_stale_async(tasks: list[Task], token: str, chat_id: int) -> None:
    from datetime import datetime
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    async with Bot(token) as bot:
        for task in tasks:
            age_days = (datetime.now() - task.created_at).days if task.created_at else STALE_TASK_DAYS
            kb = InlineKeyboardMarkup([[
                InlineKeyboardButton("Keep", callback_data=f"stale:keep:{task.id}"),
                InlineKeyboardButton("Delete", callback_data=f"stale:delete:{task.id}"),
            ]])
            await bot.send_message(
                chat_id=chat_id,
                text=f"*{task.title}*\n{age_days} days in backlog — keep or delete?",
                parse_mode="Markdown",
                reply_markup=kb,
            )


async def _send_async(tasks: list[Task], token: str, chat_id: int) -> None:
    keyboard = _build_keyboard(tasks)
    n = len(tasks)
    text = (
        f"*Evening check-in* — {n} task{'s' if n != 1 else ''} printed today\n\n"
        "Tap ↩ to carry over to tomorrow, or *Clear all* to mark everything done."
    )
    async with Bot(token) as bot:
        await bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=keyboard,
            parse_mode="Markdown",
        )


def _build_pace_nudge(conn, today) -> Optional[str]:
    """Return a Telegram message string if any habits are behind pace, else None."""
    from datetime import date as _date
    _today = today if today is not None else _date.today()
    nudge_lines = []
    for habit in list_active_habits(conn):
        done, quota = get_progress(conn, habit, _today)
        pace = get_pace(conn, habit, _today)
        if pace == float('inf'):
            continue  # window just started
        if pace < habit.nudge_threshold:
            left = days_left_in_window(habit, _today)
            window_label = 'this week' if habit.window == 'week' else 'this month'
            nudge_lines.append(f"• {habit.name} — {done}/{quota} {window_label}, {left}d left")
    if not nudge_lines:
        return None
    return "*Habit check-in* — you're behind on:\n" + "\n".join(nudge_lines)


async def _send_nudge_async(message: str, token: str, chat_id: int) -> None:
    async with Bot(token) as bot:
        await bot.send_message(chat_id=chat_id, text=message, parse_mode='Markdown')


def run_send(
    *,
    _sender: Optional[Callable[[list[Task]], None]] = None,
    _stale_sender: Optional[Callable[[list[Task]], None]] = None,
    _nudge_sender: Optional[Callable[[str], None]] = None,
    _conn=None,
) -> None:
    """9pm job: send carry-over keyboard, stale task reviews, and habit pace nudges."""
    setup('evening')

    from datetime import date as _date
    _today = _date.today()

    own_conn = _conn is None
    conn = _conn if _conn is not None else get_connection(DB_PATH)
    try:
        tasks = get_printed_today(conn)
        stale = get_stale_tasks(conn, STALE_TASK_DAYS)
        nudge_msg = _build_pace_nudge(conn, _today)
    finally:
        if own_conn:
            conn.close()

    if not tasks and not stale and not nudge_msg:
        logger.info('evening: nothing to report — skipping')
        return

    # Resolve token + chat_id once — only when a real Telegram send is needed
    token = chat_id = None
    needs_real_send = (
        (_sender is None and bool(tasks))
        or (_stale_sender is None and bool(stale))
        or (_nudge_sender is None and bool(nudge_msg))
    )
    if needs_real_send:
        token = os.getenv("TELEGRAM_TOKEN", "").strip()
        if not token:
            logger.error("evening: TELEGRAM_TOKEN not set")
            sys.exit(1)
        from bot.security import ALLOWED_IDS
        if not ALLOWED_IDS:
            logger.error("evening: TELEGRAM_ALLOWED_USER_IDS not set — no recipient")
            sys.exit(1)
        chat_id = next(iter(ALLOWED_IDS))

    if tasks:
        logger.info(f'evening: sending carry-over for {len(tasks)} task(s)')
        if _sender is not None:
            _sender(tasks)
        else:
            asyncio.run(_send_async(tasks, token, chat_id))
            logger.info('evening: carry-over message sent')

    if stale:
        logger.info(f'evening: {len(stale)} stale task(s) to review')
        if _stale_sender is not None:
            _stale_sender(stale)
        else:
            asyncio.run(_send_stale_async(stale, token, chat_id))
            logger.info('evening: stale review messages sent')

    if nudge_msg:
        logger.info('evening: sending habit pace nudge')
        if _nudge_sender is not None:
            _nudge_sender(nudge_msg)
        else:
            asyncio.run(_send_nudge_async(nudge_msg, token, chat_id))
            logger.info('evening: habit nudge sent')


def _run_timeout_with_conn(conn) -> int:
    """Mark all still-printed tasks done/dropped. Returns count cleared.

    on_demand tasks → 'dropped' (user ignored them); morning tasks → 'done'.
    Also re-scores all backlog tasks for tomorrow's morning agent.
    """
    tasks = get_printed_today(conn)
    for task in tasks:
        if task.id:
            final = 'dropped' if task.print_type == 'on_demand' else 'done'
            update_task_status(conn, task.id, final)

    backlog = list_tasks_by_status(conn, 'backlog')
    for task in backlog:
        if task.id:
            update_task_priority(conn, task.id, score_priority(task))
    logger.info(f'evening timeout: re-scored {len(backlog)} backlog task(s)')

    return len(tasks)


def run_timeout() -> None:
    """10pm job: clear any remaining printed tasks → done."""
    setup('evening')

    conn = get_connection(DB_PATH)
    try:
        count = _run_timeout_with_conn(conn)
        conn.commit()
        logger.info(f'evening timeout: cleared {count} task(s) → done')
    except Exception as exc:
        logger.exception(f'evening timeout: error: {exc}')
        conn.rollback()
        sys.exit(1)
    finally:
        conn.close()


if __name__ == '__main__':
    if '--timeout' in sys.argv:
        run_timeout()
    else:
        run_send()
