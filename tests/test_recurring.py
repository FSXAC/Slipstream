"""Tests for bot/handlers/recurring.py and advance_due helper."""
import asyncio
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.helpers import _NoClose
from bot.handlers.recurring import _find_recurring, advance_due, recurring_cmd
from db.models import Recurring
from db.queries import create_recurring, list_active_recurring


# ── Fixtures ──────────────────────────────────────────────────────────────────

def _make_update(text: str, user_id: int = 42):
    message = AsyncMock()
    message.text = text
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=user_id, username="testuser"),
        message=message,
    )
    return update, message


def _sample_recurring(**kwargs) -> Recurring:
    defaults = dict(
        name="Pay credit card",
        prints_as="Pay credit card",
        due_date=datetime(2026, 7, 1),
        recurrence="monthly",
        advance_days=7,
    )
    defaults.update(kwargs)
    return Recurring(**defaults)


# ── advance_due ───────────────────────────────────────────────────────────────

def test_advance_due_daily():
    dt = datetime(2026, 6, 8)
    assert advance_due(dt, "daily") == datetime(2026, 6, 9)


def test_advance_due_weekly():
    dt = datetime(2026, 6, 8)
    assert advance_due(dt, "weekly") == datetime(2026, 6, 15)


def test_advance_due_monthly():
    dt = datetime(2026, 6, 8)
    result = advance_due(dt, "monthly")
    assert result == datetime(2026, 7, 8)


def test_advance_due_monthly_end_of_month():
    # Jan 31 + 1 month → Feb 28 (not Feb 31)
    dt = datetime(2026, 1, 31)
    result = advance_due(dt, "monthly")
    assert result.month == 2
    assert result.day == 28


def test_advance_due_monthly_year_rollover():
    dt = datetime(2026, 12, 1)
    result = advance_due(dt, "monthly")
    assert result == datetime(2027, 1, 1)


def test_advance_due_yearly():
    dt = datetime(2026, 6, 8)
    assert advance_due(dt, "yearly") == datetime(2027, 6, 8)


def test_advance_due_yearly_leap_day():
    dt = datetime(2024, 2, 29)
    result = advance_due(dt, "yearly")
    assert result.month == 2
    assert result.day == 28


def test_advance_due_custom_every_n_days():
    dt = datetime(2026, 6, 8)
    assert advance_due(dt, "every_14_days") == datetime(2026, 6, 22)


def test_advance_due_custom_every_n_weeks():
    dt = datetime(2026, 6, 8)
    assert advance_due(dt, "every_2_weeks") == datetime(2026, 6, 22)


def test_advance_due_unknown_falls_back_30_days():
    dt = datetime(2026, 6, 8)
    result = advance_due(dt, "quarterly")
    assert result == datetime(2026, 7, 8)


# ── _find_recurring ───────────────────────────────────────────────────────────

def test_find_recurring_exact(db_conn):
    create_recurring(db_conn, _sample_recurring(name="Pay credit card"))
    db_conn.commit()
    found = _find_recurring(db_conn, "Pay credit card")
    assert found is not None


def test_find_recurring_case_insensitive(db_conn):
    create_recurring(db_conn, _sample_recurring(name="Pay credit card"))
    db_conn.commit()
    found = _find_recurring(db_conn, "pay credit card")
    assert found is not None


def test_find_recurring_substring(db_conn):
    create_recurring(db_conn, _sample_recurring(name="Pay credit card"))
    db_conn.commit()
    found = _find_recurring(db_conn, "credit card")
    assert found is not None


def test_find_recurring_ambiguous_returns_none(db_conn):
    create_recurring(db_conn, _sample_recurring(name="Pay Visa"))
    create_recurring(db_conn, _sample_recurring(name="Pay Mastercard"))
    db_conn.commit()
    assert _find_recurring(db_conn, "Pay") is None


# ── /recurring integration (mocked Claude) ───────────────────────────────────

def test_recurring_list_empty(db_conn):
    update, message = _make_update("/recurring")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.recurring.get_connection", return_value=_NoClose(db_conn)):
        asyncio.run(recurring_cmd(update, context))

    assert "No recurring tasks" in message.reply_text.call_args[0][0]


def test_recurring_list_with_items(db_conn):
    create_recurring(db_conn, _sample_recurring(name="Pay credit card"))
    db_conn.commit()

    update, message = _make_update("/recurring")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.recurring.get_connection", return_value=_NoClose(db_conn)):
        asyncio.run(recurring_cmd(update, context))

    assert "Pay credit card" in message.reply_text.call_args[0][0]


def test_recurring_add_creates_item(db_conn):
    update, message = _make_update("/recurring add pay credit card every month")
    context = MagicMock()
    parsed = {
        "action": "add",
        "name": "Pay credit card",
        "prints_as": "Pay credit card",
        "recurrence": "monthly",
        "advance_days": 7,
        "due_date": "2026-07-01",
        "priority": "medium",
    }

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.recurring.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.recurring.parse_recurring_command", return_value=parsed):
        asyncio.run(recurring_cmd(update, context))

    items = list_active_recurring(db_conn)
    assert any(i.name == "Pay credit card" for i in items)
    assert "Pay credit card" in message.reply_text.call_args[0][0]


def test_recurring_done_advances_due_date(db_conn):
    item = _sample_recurring(name="Pay credit card", due_date=datetime(2026, 7, 1), recurrence="monthly")
    create_recurring(db_conn, item)
    db_conn.commit()

    update, message = _make_update("/recurring done pay credit card")
    context = MagicMock()
    parsed = {"action": "done", "name": "Pay credit card"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.recurring.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.recurring.parse_recurring_command", return_value=parsed):
        asyncio.run(recurring_cmd(update, context))

    row = db_conn.execute("SELECT due_date FROM recurring WHERE id = ?", (item.id,)).fetchone()
    assert "2026-08" in row["due_date"]
    assert "done" in message.reply_text.call_args[0][0]


def test_recurring_pause(db_conn):
    item = _sample_recurring()
    create_recurring(db_conn, item)
    db_conn.commit()

    update, message = _make_update("/recurring pause pay credit card")
    context = MagicMock()
    parsed = {"action": "pause", "name": "Pay credit card"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.recurring.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.recurring.parse_recurring_command", return_value=parsed):
        asyncio.run(recurring_cmd(update, context))

    row = db_conn.execute("SELECT active FROM recurring WHERE id = ?", (item.id,)).fetchone()
    assert row["active"] == 0


def test_recurring_not_found_error(db_conn):
    update, message = _make_update("/recurring done gym membership")
    context = MagicMock()
    parsed = {"action": "done", "name": "Gym Membership"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.recurring.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.recurring.parse_recurring_command", return_value=parsed):
        asyncio.run(recurring_cmd(update, context))

    assert "No active recurring" in message.reply_text.call_args[0][0]


def test_recurring_parse_failure_shows_help(db_conn):
    update, message = _make_update("/recurring something garbled")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.recurring.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.recurring.parse_recurring_command", return_value={}):
        asyncio.run(recurring_cmd(update, context))

    assert "Couldn't parse" in message.reply_text.call_args[0][0]


def test_recurring_unauthorized_ignored():
    update, message = _make_update("/recurring", user_id=999)
    context = MagicMock()
    with patch("bot.security.ALLOWED_IDS", {42}):
        asyncio.run(recurring_cmd(update, context))
    message.reply_text.assert_not_awaited()
