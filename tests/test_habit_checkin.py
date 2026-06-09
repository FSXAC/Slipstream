"""Tests for bot/handlers/habit_checkin.py."""
import asyncio
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from bot.handlers.habit_checkin import _remove_habit_row, handle
from db.models import Habit
from db.queries import create_habit, log_completion
from agents.habit_tracker import get_window_start

MONDAY = date(2026, 6, 1)


class _NoClose:
    """Wraps a sqlite3 connection but ignores close() so the fixture stays open."""
    def __init__(self, conn):
        self._conn = conn
    def close(self):
        pass
    def __getattr__(self, name):
        return getattr(self._conn, name)


# ── helpers ───────────────────────────────────────────────────────────────────

def _make_habit(name='Meditate', quota=3) -> Habit:
    return Habit(
        name=name, prints_as=name, quota=quota, window='week',
        preferred_days=[], rest_days=[], nudge_threshold=0.5,
        show_progress=True, notes='', active=True,
    )


def _make_callback_update(user_id: int, data: str) -> tuple:
    query = AsyncMock()
    query.data = data
    query.message = MagicMock()
    query.message.reply_markup = InlineKeyboardMarkup([[
        InlineKeyboardButton("placeholder", callback_data=data),
    ]])
    update = MagicMock()
    update.effective_user.id = user_id
    update.callback_query = query
    return update, query


def _habit_keyboard(habit_id: str, mode: str = 'optimistic') -> InlineKeyboardMarkup:
    if mode == 'optimistic':
        rows = [
            [InlineKeyboardButton(f"✗ Missed: Test", callback_data=f"habit_missed:{habit_id}")],
            [InlineKeyboardButton("✓ All done", callback_data="habit_alldone")],
        ]
    else:
        rows = [
            [InlineKeyboardButton(f"✓ Done: Test", callback_data=f"habit_done:{habit_id}")],
            [InlineKeyboardButton("✗ None done today", callback_data="habit_nonedone")],
        ]
    return InlineKeyboardMarkup(rows)


# ── _remove_habit_row ─────────────────────────────────────────────────────────

def test_remove_habit_row_removes_missed_row():
    habit = _make_habit()
    kb = _habit_keyboard(habit.id, 'optimistic')
    new_kb = _remove_habit_row(kb, habit.id)
    data_values = [btn.callback_data for row in new_kb.inline_keyboard for btn in row]
    assert f'habit_missed:{habit.id}' not in data_values
    assert 'habit_alldone' in data_values


def test_remove_habit_row_removes_done_row():
    habit = _make_habit()
    kb = _habit_keyboard(habit.id, 'pessimistic')
    new_kb = _remove_habit_row(kb, habit.id)
    data_values = [btn.callback_data for row in new_kb.inline_keyboard for btn in row]
    assert f'habit_done:{habit.id}' not in data_values
    assert 'habit_nonedone' in data_values


# ── handle — dispatch ─────────────────────────────────────────────────────────

def test_handle_unauthorized_dropped():
    update, query = _make_callback_update(user_id=99999, data='habit_alldone')
    context = MagicMock()
    with patch('bot.security.ALLOWED_IDS', {42}):
        result = asyncio.run(handle(update, context))
    query.answer.assert_not_called()
    assert result is None


def test_handle_habit_alldone_dismisses(db_conn):
    update, query = _make_callback_update(user_id=42, data='habit_alldone')
    context = MagicMock()
    with patch('bot.security.ALLOWED_IDS', {42}):
        with patch('bot.handlers.habit_checkin.DB_PATH', new=None):
            with patch('bot.handlers.habit_checkin.get_connection') as mock_conn:
                asyncio.run(handle(update, context))
    query.edit_message_text.assert_awaited_once()
    args = query.edit_message_text.call_args
    assert '✓' in args[0][0]


def test_handle_habit_nonedone_dismisses(db_conn):
    update, query = _make_callback_update(user_id=42, data='habit_nonedone')
    context = MagicMock()
    with patch('bot.security.ALLOWED_IDS', {42}):
        with patch('bot.handlers.habit_checkin.get_connection') as mock_conn:
            asyncio.run(handle(update, context))
    query.edit_message_text.assert_awaited_once()


def test_handle_habit_missed_deletes_completion(db_conn):
    habit = _make_habit('Run', quota=5)
    create_habit(db_conn, habit)
    ws = get_window_start(habit, MONDAY)
    log_completion(db_conn, habit.id, window_start=ws)
    db_conn.commit()

    kb = _habit_keyboard(habit.id, 'optimistic')
    update, query = _make_callback_update(user_id=42, data=f'habit_missed:{habit.id}')
    query.message.reply_markup = kb
    context = MagicMock()

    with patch('bot.security.ALLOWED_IDS', {42}):
        with patch('bot.handlers.habit_checkin.DB_PATH', new=None):
            with patch('bot.handlers.habit_checkin.get_connection', return_value=_NoClose(db_conn)):
                asyncio.run(handle(update, context))

    count = db_conn.execute(
        "SELECT COUNT(*) FROM habit_completions WHERE habit_id = ? AND date(completed_at) = ?",
        (habit.id, MONDAY.isoformat()),
    ).fetchone()[0]
    assert count == 0
    query.edit_message_reply_markup.assert_awaited_once()


def test_handle_habit_done_logs_completion(db_conn):
    habit = _make_habit('Read', quota=5)
    create_habit(db_conn, habit)
    db_conn.commit()

    kb = _habit_keyboard(habit.id, 'pessimistic')
    update, query = _make_callback_update(user_id=42, data=f'habit_done:{habit.id}')
    query.message.reply_markup = kb
    context = MagicMock()

    with patch('bot.security.ALLOWED_IDS', {42}):
        with patch('bot.handlers.habit_checkin.DB_PATH', new=None):
            with patch('bot.handlers.habit_checkin.get_connection', return_value=_NoClose(db_conn)):
                with patch('bot.handlers.habit_checkin.date') as mock_date:
                    mock_date.today.return_value = MONDAY
                    asyncio.run(handle(update, context))

    count = db_conn.execute(
        "SELECT COUNT(*) FROM habit_completions WHERE habit_id = ?", (habit.id,)
    ).fetchone()[0]
    assert count == 1
    query.edit_message_reply_markup.assert_awaited_once()
