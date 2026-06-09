"""Tests for bot/handlers/habits.py and agents/nl_config.parse_habit_command."""
import asyncio
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.helpers import _NoClose
from agents.habit_tracker import get_window_start as _window_start
from bot.handlers.habits import (
    _find_habit,
    _progress_str,
    habit_cmd,
    habit_grad_callback,
)
from db.models import Habit
from db.queries import create_habit, get_habit, get_habit_by_name, log_completion


# ── Fixtures ──────────────────────────────────────────────────────────────────

def _make_update(text: str, user_id: int = 42):
    message = AsyncMock()
    message.text = text
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=user_id, username="testuser"),
        message=message,
    )
    return update, message


def _sample_habit(**kwargs) -> Habit:
    defaults = dict(name="Meditate", prints_as="Meditate", quota=5, window="week")
    defaults.update(kwargs)
    return Habit(**defaults)


# ── _window_start ─────────────────────────────────────────────────────────────

def test_window_start_week_returns_monday():
    h = _sample_habit(window="week")
    # 2026-06-08 is a Monday
    ws = _window_start(h, date(2026, 6, 8))
    assert ws == datetime(2026, 6, 8)


def test_window_start_week_midweek():
    h = _sample_habit(window="week")
    # 2026-06-10 is a Wednesday → Monday is June 8
    ws = _window_start(h, date(2026, 6, 10))
    assert ws == datetime(2026, 6, 8)


def test_window_start_month():
    h = _sample_habit(window="month")
    ws = _window_start(h, date(2026, 6, 15))
    assert ws == datetime(2026, 6, 1)


# ── _progress_str ─────────────────────────────────────────────────────────────

def test_progress_str_week():
    assert _progress_str(3, 5, "week") == "3/5 this week"


def test_progress_str_month():
    assert _progress_str(10, 20, "month") == "10/20 this month"


# ── _find_habit ───────────────────────────────────────────────────────────────

def test_find_habit_exact_match(db_conn):
    h = _sample_habit(name="Morning Run")
    create_habit(db_conn, h)
    db_conn.commit()
    found = _find_habit(db_conn, "Morning Run")
    assert found is not None
    assert found.name == "Morning Run"


def test_find_habit_case_insensitive(db_conn):
    h = _sample_habit(name="Morning Run")
    create_habit(db_conn, h)
    db_conn.commit()
    found = _find_habit(db_conn, "morning run")
    assert found is not None


def test_find_habit_substring(db_conn):
    h = _sample_habit(name="Morning Run")
    create_habit(db_conn, h)
    db_conn.commit()
    found = _find_habit(db_conn, "run")
    assert found is not None


def test_find_habit_ambiguous_returns_none(db_conn):
    create_habit(db_conn, _sample_habit(name="Morning Run"))
    create_habit(db_conn, _sample_habit(name="Evening Run"))
    db_conn.commit()
    found = _find_habit(db_conn, "run")
    assert found is None


def test_find_habit_not_found_returns_none(db_conn):
    assert _find_habit(db_conn, "nonexistent") is None


# ── /habit command integration (mocked Claude) ────────────────────────────────

def test_habit_list_empty(db_conn):
    update, message = _make_update("/habit")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.habits.get_connection", return_value=_NoClose(db_conn)):
        asyncio.run(habit_cmd(update, context))

    reply = message.reply_text.call_args
    assert "No habits yet" in reply[0][0]


def test_habit_list_with_habits(db_conn):
    h = _sample_habit(name="Meditate")
    create_habit(db_conn, h)
    db_conn.commit()

    update, message = _make_update("/habit")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.habits.get_connection", return_value=_NoClose(db_conn)):
        asyncio.run(habit_cmd(update, context))

    text = message.reply_text.call_args[0][0]
    assert "Meditate" in text
    assert "5×/week" in text


def test_habit_add_creates_habit(db_conn):
    update, message = _make_update("/habit add meditate 5x/week")
    context = MagicMock()
    parsed = {"action": "add", "name": "Meditate", "prints_as": "Meditate", "quota": 5, "window": "week", "preferred_days": []}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.habits.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.habits.parse_habit_command", return_value=parsed):
        asyncio.run(habit_cmd(update, context))

    reply_text = message.reply_text.call_args[0][0]
    assert "Meditate" in reply_text
    assert get_habit_by_name(db_conn, "Meditate") is not None


def test_habit_add_duplicate_rejected(db_conn):
    create_habit(db_conn, _sample_habit(name="Meditate"))
    db_conn.commit()

    update, message = _make_update("/habit add meditate 5x/week")
    context = MagicMock()
    parsed = {"action": "add", "name": "Meditate", "prints_as": "Meditate", "quota": 5, "window": "week", "preferred_days": []}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.habits.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.habits.parse_habit_command", return_value=parsed):
        asyncio.run(habit_cmd(update, context))

    assert "already exists" in message.reply_text.call_args[0][0]


def test_habit_done_logs_completion(db_conn):
    h = _sample_habit(name="Meditate")
    create_habit(db_conn, h)
    db_conn.commit()

    update, message = _make_update("/habit done meditate")
    context = MagicMock()
    parsed = {"action": "done", "name": "Meditate"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.habits.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.habits.parse_habit_command", return_value=parsed):
        asyncio.run(habit_cmd(update, context))

    reply = message.reply_text.call_args[0][0]
    assert "Meditate" in reply
    assert "1/5 this week" in reply


def test_habit_done_quota_met_suffix(db_conn):
    h = _sample_habit(name="Meditate", quota=1)
    create_habit(db_conn, h)
    db_conn.commit()

    update, message = _make_update("/habit done meditate")
    context = MagicMock()
    parsed = {"action": "done", "name": "Meditate"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.habits.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.habits.parse_habit_command", return_value=parsed):
        asyncio.run(habit_cmd(update, context))

    assert "quota met" in message.reply_text.call_args[0][0]


def test_habit_pause_deactivates(db_conn):
    h = _sample_habit(name="Meditate")
    create_habit(db_conn, h)
    db_conn.commit()

    update, message = _make_update("/habit pause meditate")
    context = MagicMock()
    parsed = {"action": "pause", "name": "Meditate"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.habits.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.habits.parse_habit_command", return_value=parsed):
        asyncio.run(habit_cmd(update, context))

    row = db_conn.execute("SELECT active FROM habits WHERE name = 'Meditate'").fetchone()
    assert row["active"] == 0


def test_habit_not_found_error(db_conn):
    update, message = _make_update("/habit done yoga")
    context = MagicMock()
    parsed = {"action": "done", "name": "Yoga"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.habits.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.habits.parse_habit_command", return_value=parsed):
        asyncio.run(habit_cmd(update, context))

    assert "No active habit" in message.reply_text.call_args[0][0]


def test_habit_parse_failure_shows_help(db_conn):
    update, message = _make_update("/habit something garbled")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.habits.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.habits.parse_habit_command", return_value={}):
        asyncio.run(habit_cmd(update, context))

    assert "Couldn't parse" in message.reply_text.call_args[0][0]


def test_habit_unauthorized_ignored():
    update, message = _make_update("/habit", user_id=999)
    context = MagicMock()
    with patch("bot.security.ALLOWED_IDS", {42}):
        asyncio.run(habit_cmd(update, context))
    message.reply_text.assert_not_awaited()


# ── Phase 6: developing limit, graduation, stage indicators ──────────────────

def test_habit_add_rejected_at_developing_limit(db_conn):
    """Adding a 4th developing habit is rejected with a friendly message."""
    from config.settings import HABIT_MAX_DEVELOPING
    for i in range(HABIT_MAX_DEVELOPING):
        create_habit(db_conn, _sample_habit(name=f"Habit{i}"))
    db_conn.commit()

    update, message = _make_update("/habit add extras 5x/week")
    context = MagicMock()
    parsed = {"action": "add", "name": "ExtraHabit", "prints_as": "ExtraHabit",
              "quota": 5, "window": "week", "preferred_days": []}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.habits.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.habits.parse_habit_command", return_value=parsed):
        asyncio.run(habit_cmd(update, context))

    reply = message.reply_text.call_args[0][0]
    assert "already have" in reply
    assert "development" in reply
    assert get_habit_by_name(db_conn, "ExtraHabit") is None


def test_habit_graduate_promotes_stage(db_conn):
    """/habit graduate sets stage to 'maintaining' and replies with confirmation."""
    h = _sample_habit(name="Meditate")
    create_habit(db_conn, h)
    db_conn.commit()

    update, message = _make_update("/habit graduate meditate")
    context = MagicMock()
    parsed = {"action": "graduate", "name": "Meditate"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.habits.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.habits.parse_habit_command", return_value=parsed):
        asyncio.run(habit_cmd(update, context))

    updated = get_habit(db_conn, h.id)
    assert updated.stage == 'maintaining'
    assert "maintaining" in message.reply_text.call_args[0][0].lower()


def test_habit_grad_callback_updates_stage(db_conn):
    """habit_grad:graduate:<id> inline button sets stage to 'maintaining'."""
    h = _sample_habit(name="Yoga")
    create_habit(db_conn, h)
    db_conn.commit()

    query = AsyncMock()
    query.data = f"habit_grad:graduate:{h.id}"
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()

    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42, username="testuser"),
        callback_query=query,
    )
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.habits.get_connection", return_value=_NoClose(db_conn)):
        asyncio.run(habit_grad_callback(update, context))

    updated = get_habit(db_conn, h.id)
    assert updated.stage == 'maintaining'
    query.edit_message_text.assert_called_once()
    assert "maintaining" in query.edit_message_text.call_args[0][0].lower()


def test_habit_list_shows_stage_indicators(db_conn):
    """Habit list uses [*] for developing and ○ for maintaining habits."""
    dev = _sample_habit(name="Meditate", stage='developing')
    maint = _sample_habit(name="Yoga", stage='maintaining')
    create_habit(db_conn, dev)
    create_habit(db_conn, maint)
    db_conn.commit()

    update, message = _make_update("/habit")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.habits.get_connection", return_value=_NoClose(db_conn)):
        asyncio.run(habit_cmd(update, context))

    text = message.reply_text.call_args[0][0]
    assert "[*]" in text       # developing marker
    assert "○" in text         # maintaining marker
    assert "1 developing" in text
    assert "1 maintaining" in text
