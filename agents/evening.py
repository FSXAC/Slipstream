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
from config.settings import DB_PATH, HABIT_COMPLETION_MODE
from agents.habit_tracker import get_window_start, should_print_today
from agents.scorer import score_priority
from config.settings import STALE_TASK_DAYS
from db.init import get_connection
from db.models import Habit, Task
from db.queries import (
    get_printed_today,
    get_stale_tasks,
    list_active_habits,
    list_tasks_by_status,
    log_completion,
    update_task_priority,
    update_task_status,
)


def _build_keyboard(tasks: list[Task]) -> InlineKeyboardMarkup:
    rows = []
    for task in tasks:
        label = task.title[:32] if len(task.title) <= 32 else task.title[:31] + '…'
        rows.append([InlineKeyboardButton(f"↩ {label}", callback_data=f"carry:{task.id}")])
    rows.append([InlineKeyboardButton("✓ All done", callback_data="done_all")])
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
        "Tap ↩ to carry over to tomorrow, or *All done* to mark everything done."
    )
    async with Bot(token) as bot:
        await bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=keyboard,
            parse_mode="Markdown",
        )


def _get_checkin_habits(conn, today) -> list[Habit]:
    """Return active habits that should be done today and haven't met quota yet."""
    return [h for h in list_active_habits(conn) if should_print_today(conn, h, today)]


def _already_logged_today(conn, habit_id: str, today) -> bool:
    """True if a completion already exists today for this habit."""
    today_str = today.isoformat() if hasattr(today, 'isoformat') else str(today)
    row = conn.execute(
        "SELECT 1 FROM habit_completions WHERE habit_id = ? AND date(completed_at) = ? LIMIT 1",
        (habit_id, today_str),
    ).fetchone()
    return row is not None


def _build_habit_keyboard(habits: list[Habit], mode: str) -> InlineKeyboardMarkup:
    rows = []
    for habit in habits:
        label = habit.name[:30] if len(habit.name) <= 30 else habit.name[:29] + '…'
        if mode == 'optimistic':
            rows.append([InlineKeyboardButton(f"✗ Missed: {label}", callback_data=f"habit_missed:{habit.id}")])
        else:
            rows.append([InlineKeyboardButton(f"✓ Done: {label}", callback_data=f"habit_done:{habit.id}")])
    if mode == 'optimistic':
        rows.append([InlineKeyboardButton("✓ All done", callback_data="habit_alldone")])
    else:
        rows.append([InlineKeyboardButton("✗ None done today", callback_data="habit_nonedone")])
    return InlineKeyboardMarkup(rows)


async def _send_habit_checkin_async(
    habits: list[Habit], token: str, chat_id: int, mode: str
) -> None:
    keyboard = _build_habit_keyboard(habits, mode)
    n = len(habits)
    if mode == 'optimistic':
        text = (
            f"*Habit check-in* — {n} habit{'s' if n != 1 else ''} logged as done\n\n"
            "Tap *Missed* for anything you skipped."
        )
    else:
        text = (
            f"*Habit check-in* — {n} habit{'s' if n != 1 else ''} to log\n\n"
            "Tap *Done* for each habit you completed today."
        )
    async with Bot(token) as bot:
        await bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=keyboard,
            parse_mode='Markdown',
        )


def run_send(
    *,
    _sender: Optional[Callable] = None,
    _stale_sender: Optional[Callable] = None,
    _habit_sender: Optional[Callable] = None,
    _conn=None,
    _today=None,
) -> None:
    """9pm job: send carry-over keyboard, stale task reviews, and habit check-in."""
    setup('evening')

    from datetime import date as _date
    _today = _today or _date.today()

    own_conn = _conn is None
    conn = _conn if _conn is not None else get_connection(DB_PATH)
    try:
        tasks = get_printed_today(conn)
        stale = get_stale_tasks(conn, STALE_TASK_DAYS)
        checkin_habits = _get_checkin_habits(conn, _today)

        if checkin_habits and HABIT_COMPLETION_MODE == 'optimistic':
            for habit in checkin_habits:
                if not _already_logged_today(conn, habit.id, _today):
                    ws = get_window_start(habit, _today)
                    log_completion(conn, habit.id, window_start=ws)
            if own_conn:
                conn.commit()
    finally:
        if own_conn:
            conn.close()

    if not tasks and not stale and not checkin_habits:
        logger.info('evening: nothing to report — skipping')
        return

    token = chat_id = None
    needs_real_send = (
        (_sender is None and bool(tasks))
        or (_stale_sender is None and bool(stale))
        or (_habit_sender is None and bool(checkin_habits))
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

    if checkin_habits:
        logger.info(f'evening: sending habit check-in for {len(checkin_habits)} habit(s) ({HABIT_COMPLETION_MODE})')
        if _habit_sender is not None:
            _habit_sender(checkin_habits, HABIT_COMPLETION_MODE)
        else:
            asyncio.run(_send_habit_checkin_async(checkin_habits, token, chat_id, HABIT_COMPLETION_MODE))
            logger.info('evening: habit check-in sent')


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
