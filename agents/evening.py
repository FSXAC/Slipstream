"""Evening agent — carry-over keyboard (9pm) and timeout cleanup (10pm).

Run as:
  python agents/evening.py           # 9pm: send keyboard
  python agents/evening.py --timeout # 10pm: mark remaining printed tasks as done

Uses a bare Bot (no Application/run_polling) to avoid PTB 409 conflict
with the running bot daemon.
"""
from __future__ import annotations

import asyncio
import json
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
from agents.habit_tracker import days_left_in_window, get_pace, get_progress, get_window_start, should_print_today
from agents.scorer import score_priority
from config.settings import STALE_TASK_DAYS
from db.init import get_connection
from db.models import Habit, Task
from db.queries import (
    get_printed_today,
    get_stale_tasks,
    increment_habit_consecutive_windows,
    list_active_habits,
    list_tasks_by_status,
    log_completion,
    reset_habit_consecutive_windows,
    update_habit_stage,
    update_task_priority,
    update_task_status,
)


_HABIT_CHECKIN_FILE = Path('/tmp/slipstream_habit_checkin.json')


def _save_habit_checkin_state(habits: list, mode: str) -> None:
    data = {'habit_ids': [h.id for h in habits], 'mode': mode}
    _HABIT_CHECKIN_FILE.write_text(json.dumps(data))


def _clear_habit_checkin_state() -> None:
    _HABIT_CHECKIN_FILE.unlink(missing_ok=True)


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


def _check_window_promotions(conn, today) -> list[str]:
    """At weekly/monthly window boundaries update habit streaks and auto-promote.

    Returns names of any habits promoted to 'maintaining' this run.
    Must be called while conn is open; caller is responsible for commit.
    """
    import calendar as _cal
    from datetime import datetime
    from config.settings import HABIT_PROMOTION_THRESHOLD

    is_week_end = today.weekday() == 6   # Sunday closes the weekly window
    is_month_end = today.day == _cal.monthrange(today.year, today.month)[1]

    if not is_week_end and not is_month_end:
        return []

    promoted = []
    for habit in list_active_habits(conn):
        if habit.stage != 'developing':
            continue
        if habit.window == 'week' and not is_week_end:
            continue
        if habit.window == 'month' and not is_month_end:
            continue

        done, quota = get_progress(conn, habit, today)
        if done >= quota:
            new_streak = habit.consecutive_windows + 1
            if new_streak >= HABIT_PROMOTION_THRESHOLD:
                promoted_at = datetime.now().isoformat()
                update_habit_stage(conn, habit.id, 'maintaining', promoted_at=promoted_at)
                reset_habit_consecutive_windows(conn, habit.id)
                promoted.append(habit.name)
                logger.info(
                    f'evening: auto-promoted {habit.name!r} to maintaining '
                    f'after {new_streak} window(s)'
                )
            else:
                increment_habit_consecutive_windows(conn, habit.id)
                logger.info(
                    f'evening: {habit.name!r} streak now '
                    f'{new_streak}/{HABIT_PROMOTION_THRESHOLD}'
                )
        else:
            if habit.consecutive_windows > 0:
                reset_habit_consecutive_windows(conn, habit.id)
                logger.info(f'evening: {habit.name!r} missed quota — streak reset')

    return promoted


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


async def _do_habit_checkin_message(bot, chat_id: int, habits: list[Habit], mode: str) -> None:
    """Send the habit check-in message via an already-open bot instance."""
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
    await bot.send_message(
        chat_id=chat_id,
        text=text,
        reply_markup=keyboard,
        parse_mode='Markdown',
    )


async def _send_habit_checkin_async(
    habits: list[Habit], token: str, chat_id: int, mode: str
) -> None:
    async with Bot(token) as bot:
        await _do_habit_checkin_message(bot, chat_id, habits, mode)


async def send_deferred_habit_checkin(bot, chat_id: int) -> bool:
    """Send the deferred habit check-in if a state file was written by run_send.

    Called by the carryover done_all handler once carry-over is resolved, and
    by run_timeout as a fallback. Returns True if a check-in was sent.
    """
    if not _HABIT_CHECKIN_FILE.exists():
        return False
    try:
        data = json.loads(_HABIT_CHECKIN_FILE.read_text())
    except Exception:
        _clear_habit_checkin_state()
        return False

    _clear_habit_checkin_state()

    habit_ids = set(data.get('habit_ids', []))
    mode = data.get('mode', HABIT_COMPLETION_MODE)

    if not habit_ids:
        return False

    conn = get_connection(DB_PATH)
    try:
        habits = [h for h in list_active_habits(conn) if h.id in habit_ids]
    finally:
        conn.close()

    if not habits:
        return False

    await _do_habit_checkin_message(bot, chat_id, habits, mode)
    return True


def run_send(
    *,
    _sender: Optional[Callable] = None,
    _stale_sender: Optional[Callable] = None,
    _habit_sender: Optional[Callable] = None,
    _nudge_sender: Optional[Callable] = None,
    _conn=None,
    _today=None,
) -> None:
    """9pm job: send carry-over keyboard, stale task reviews, habit check-in, habit nudges, and promotions."""
    setup('evening')

    from datetime import date as _date
    _today = _today or _date.today()

    own_conn = _conn is None
    conn = _conn if _conn is not None else get_connection(DB_PATH)
    try:
        # Window-end streak/promotion check must run before the early-return guard.
        # Commit unconditionally: increment/reset writes happen even without a promotion.
        promoted = _check_window_promotions(conn, _today)
        if own_conn:
            conn.commit()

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

        # Compute nudge AFTER optimistic logging so it reflects the just-logged completions
        nudge_msg = _build_pace_nudge(conn, _today)
    finally:
        if own_conn:
            conn.close()

    # Build promotion notification if any habits were promoted
    promotion_msg: Optional[str] = None
    if promoted:
        names = ', '.join(f'*{n}*' for n in promoted)
        promotion_msg = f"Habit{'s' if len(promoted) != 1 else ''} promoted to maintaining: {names}"

    # When tasks are present, defer the habit check-in keyboard to after carry-over
    # so the user resolves carry-over first.  With no tasks to carry over, send now.
    if checkin_habits and tasks:
        _save_habit_checkin_state(checkin_habits, HABIT_COMPLETION_MODE)
        send_checkin_now = False
        logger.info(f'evening: deferring habit check-in for {len(checkin_habits)} habit(s) to after carry-over')
    else:
        send_checkin_now = bool(checkin_habits)

    if not tasks and not stale and not send_checkin_now and not nudge_msg and not promotion_msg:
        logger.info('evening: nothing to report — skipping')
        return

    token = chat_id = None
    needs_real_send = (
        (_sender is None and bool(tasks))
        or (_stale_sender is None and bool(stale))
        or (_habit_sender is None and send_checkin_now)
        or (_nudge_sender is None and bool(nudge_msg))
        or (_nudge_sender is None and bool(promotion_msg))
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

    if send_checkin_now:
        logger.info(f'evening: sending habit check-in for {len(checkin_habits)} habit(s) ({HABIT_COMPLETION_MODE})')
        if _habit_sender is not None:
            _habit_sender(checkin_habits, HABIT_COMPLETION_MODE)
        else:
            asyncio.run(_send_habit_checkin_async(checkin_habits, token, chat_id, HABIT_COMPLETION_MODE))
            logger.info('evening: habit check-in sent')

    if nudge_msg:
        logger.info('evening: sending habit pace nudge')
        if _nudge_sender is not None:
            _nudge_sender(nudge_msg)
        else:
            asyncio.run(_send_nudge_async(nudge_msg, token, chat_id))
            logger.info('evening: habit nudge sent')

    if promotion_msg:
        logger.info(f'evening: sending promotion notice — {len(promoted)} habit(s)')
        if _nudge_sender is not None:
            _nudge_sender(promotion_msg)
        else:
            asyncio.run(_send_nudge_async(promotion_msg, token, chat_id))
            logger.info('evening: promotion notice sent')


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

    # Fallback: if the user never tapped "All done" the carryover handler never
    # fired, so send the deferred habit check-in now.
    if _HABIT_CHECKIN_FILE.exists():
        logger.info('evening timeout: sending deferred habit check-in (fallback)')
        token = os.getenv("TELEGRAM_TOKEN", "").strip()
        if not token:
            logger.error("evening timeout: TELEGRAM_TOKEN not set — cannot send deferred habit check-in")
            return
        from bot.security import ALLOWED_IDS
        if not ALLOWED_IDS:
            logger.error("evening timeout: no recipient configured")
            return
        chat_id_t = next(iter(ALLOWED_IDS))

        async def _deferred():
            async with Bot(token) as bot:
                sent = await send_deferred_habit_checkin(bot, chat_id_t)
                if sent:
                    logger.info('evening timeout: deferred habit check-in sent')

        asyncio.run(_deferred())


if __name__ == '__main__':
    if '--timeout' in sys.argv:
        run_timeout()
    else:
        run_send()
