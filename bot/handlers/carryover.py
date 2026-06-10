"""Carry-over callback handler — processes evening check-in keyboard taps."""
import sqlite3
from typing import Optional

from loguru import logger
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from bot.security import authorized
from config.settings import DB_PATH
from db.init import get_connection
from db.queries import get_printed_today, update_task_status


def _carryover(conn: sqlite3.Connection, task_id: str) -> None:
    update_task_status(conn, task_id, 'backlog', increment_carryover=True)


def _done(conn: sqlite3.Connection, task_id: str) -> None:
    update_task_status(conn, task_id, 'done')


def _done_all(conn: sqlite3.Connection) -> int:
    """Mark all currently-printed tasks done/dropped. Returns count.

    on_demand tasks → 'dropped'; morning tasks → 'done'.
    """
    tasks = get_printed_today(conn)
    for task in tasks:
        if task.id:
            final = 'dropped' if task.print_type == 'on_demand' else 'done'
            update_task_status(conn, task.id, final)
    return len(tasks)


def _remove_task_row(
    keyboard: InlineKeyboardMarkup,
    task_id: str,
) -> InlineKeyboardMarkup:
    """Return a new keyboard with the row for carry:{task_id} removed."""
    new_rows = [
        row for row in keyboard.inline_keyboard
        if not any(btn.callback_data == f"carry:{task_id}" for btn in row)
    ]
    return InlineKeyboardMarkup(new_rows)


def _relabel_done_all(keyboard: InlineKeyboardMarkup) -> InlineKeyboardMarkup:
    """Relabel the done_all button to '✓ Done the rest' after a carry tap."""
    updated_rows = []
    for row in keyboard.inline_keyboard:
        new_row = [
            InlineKeyboardButton("✓ Done the rest", callback_data='done_all')
            if btn.callback_data == 'done_all'
            else btn
            for btn in row
        ]
        updated_rows.append(new_row)
    return InlineKeyboardMarkup(updated_rows)


@authorized
async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    data = query.data or ''
    user_id = update.effective_user.id

    if data == 'done_all':
        conn = get_connection(DB_PATH)
        try:
            count = _done_all(conn)
            conn.commit()
        finally:
            conn.close()

        logger.info(f'carryover.done_all user_id={user_id} count={count}')
        await query.edit_message_text(
            f"✓ All done — {count} task{'s' if count != 1 else ''} cleared.",
            reply_markup=None,
        )

        # Carry-over resolved — send the habit check-in if one was deferred.
        from agents.evening import send_deferred_habit_checkin
        await send_deferred_habit_checkin(context.bot, update.effective_chat.id)
        return

    if data.startswith('carry:'):
        task_id = data[len('carry:'):]
        conn = get_connection(DB_PATH)
        try:
            _carryover(conn, task_id)
            conn.commit()
        finally:
            conn.close()

        logger.info(f'carryover.carry user_id={user_id} task_id={task_id}')
        new_kb = _remove_task_row(query.message.reply_markup, task_id)
        new_kb = _relabel_done_all(new_kb)
        await query.edit_message_reply_markup(reply_markup=new_kb)
        return

    logger.warning(f'carryover.handle: unknown callback_data={data!r}')
