"""Habit check-in callback handler — processes evening habit keyboard taps."""
from datetime import date

from loguru import logger
from telegram import InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from agents.habit_tracker import get_window_start
from bot.security import authorized
from config.settings import DB_PATH
from db.init import get_connection
from db.queries import delete_todays_completion, get_habit, log_completion


def _remove_habit_row(keyboard: InlineKeyboardMarkup, habit_id: str) -> InlineKeyboardMarkup:
    """Return new keyboard with the row for this habit removed (handles both modes)."""
    targets = {f"habit_missed:{habit_id}", f"habit_done:{habit_id}"}
    new_rows = [
        row for row in keyboard.inline_keyboard
        if not any(btn.callback_data in targets for btn in row)
    ]
    return InlineKeyboardMarkup(new_rows)


@authorized
async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    data = query.data or ''
    user_id = update.effective_user.id
    today = date.today()

    if data == 'habit_alldone':
        logger.info(f'habit_checkin.alldone user_id={user_id}')
        await query.edit_message_text("✓ Habits logged for today.", reply_markup=None)
        return

    if data == 'habit_nonedone':
        logger.info(f'habit_checkin.nonedone user_id={user_id}')
        await query.edit_message_text("Habits skipped for today.", reply_markup=None)
        return

    if data.startswith('habit_missed:'):
        habit_id = data[len('habit_missed:'):]
        conn = get_connection(DB_PATH)
        try:
            deleted = delete_todays_completion(conn, habit_id, today)
            conn.commit()
        finally:
            conn.close()
        logger.info(f'habit_checkin.missed user_id={user_id} habit_id={habit_id} deleted={deleted}')
        new_kb = _remove_habit_row(query.message.reply_markup, habit_id)
        await query.edit_message_reply_markup(reply_markup=new_kb)
        return

    if data.startswith('habit_done:'):
        habit_id = data[len('habit_done:'):]
        conn = get_connection(DB_PATH)
        try:
            habit = get_habit(conn, habit_id)
            if habit:
                ws = get_window_start(habit, today)
                log_completion(conn, habit_id, window_start=ws)
                conn.commit()
        finally:
            conn.close()
        logger.info(f'habit_checkin.done user_id={user_id} habit_id={habit_id}')
        new_kb = _remove_habit_row(query.message.reply_markup, habit_id)
        await query.edit_message_reply_markup(reply_markup=new_kb)
        return

    logger.warning(f'habit_checkin.handle: unknown callback_data={data!r}')
