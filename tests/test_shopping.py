"""Tests for Phase 2.6 — shopping print: mark_all_purchased + callback."""
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from bot.handlers.shopping import handle
from db.models import ShoppingItem
from db.queries import add_shopping_item, list_unpurchased, mark_all_purchased


# ── mark_all_purchased ────────────────────────────────────────────────────────

def test_mark_all_purchased_returns_count(db_conn):
    add_shopping_item(db_conn, "oat milk")
    add_shopping_item(db_conn, "eggs")
    db_conn.commit()

    count = mark_all_purchased(db_conn)
    db_conn.commit()

    assert count == 2
    assert list_unpurchased(db_conn) == []


def test_mark_all_purchased_empty_returns_zero(db_conn):
    assert mark_all_purchased(db_conn) == 0


def test_mark_all_purchased_idempotent(db_conn):
    add_shopping_item(db_conn, "butter")
    db_conn.commit()
    mark_all_purchased(db_conn)
    db_conn.commit()

    count = mark_all_purchased(db_conn)
    db_conn.commit()

    assert count == 0  # already purchased — nothing left to update


def test_mark_all_purchased_leaves_already_purchased_intact(db_conn):
    item = add_shopping_item(db_conn, "coffee")
    db_conn.execute(
        "UPDATE shopping_items SET purchased_at = '2000-01-01T00:00:00' WHERE id = ?",
        (item.id,),
    )
    add_shopping_item(db_conn, "milk")
    db_conn.commit()

    count = mark_all_purchased(db_conn)
    assert count == 1  # only the new unpurchased item


# ── handle — unauthorized user ────────────────────────────────────────────────

def _make_callback(user_id, data="shop_print"):
    update = MagicMock()
    update.effective_user = MagicMock()
    update.effective_user.id = user_id
    update.callback_query = AsyncMock()
    update.callback_query.data = data
    return update


def test_handle_unauthorized_is_silently_dropped():
    update = _make_callback(user_id=99999)
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}):
        result = asyncio.run(handle(update, context))

    update.callback_query.answer.assert_not_called()
    assert result is None


# ── handle — empty list ───────────────────────────────────────────────────────

def test_handle_empty_list_edits_message(db_conn):
    update = _make_callback(user_id=42)
    context = MagicMock()

    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.shopping.get_connection", return_value=db_conn),
        patch("bot.handlers.shopping.check_reachable", return_value=True),
    ):
        asyncio.run(handle(update, context))

    update.callback_query.edit_message_text.assert_called_once()
    call_text = update.callback_query.edit_message_text.call_args[0][0]
    assert "empty" in call_text.lower()


# ── handle — printer not reachable ───────────────────────────────────────────

def test_handle_printer_unreachable_shows_alert(db_conn):
    add_shopping_item(db_conn, "bread")
    db_conn.commit()

    update = _make_callback(user_id=42)
    context = MagicMock()

    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.shopping.get_connection", return_value=db_conn),
        patch("bot.handlers.shopping.check_reachable", return_value=False),
        patch("bot.handlers.shopping.mark_all_purchased") as mock_mark,
    ):
        asyncio.run(handle(update, context))

    # answer is called twice: initial ack + show_alert
    calls = update.callback_query.answer.call_args_list
    alert_calls = [c for c in calls if c[1].get("show_alert")]
    assert len(alert_calls) == 1
    mock_mark.assert_not_called()


# ── handle — successful print ─────────────────────────────────────────────────

def test_handle_prints_and_clears(db_conn):
    add_shopping_item(db_conn, "cheese")
    add_shopping_item(db_conn, "yoghurt")
    db_conn.commit()

    update = _make_callback(user_id=42)
    context = MagicMock()

    # Patch mark_all_purchased to capture the call without relying on db_conn post-close
    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.shopping.get_connection", return_value=db_conn),
        patch("bot.handlers.shopping.check_reachable", return_value=True),
        patch("bot.handlers.shopping.print_slip", return_value=True),
        patch("bot.handlers.shopping.mark_all_purchased", return_value=2) as mock_mark,
    ):
        asyncio.run(handle(update, context))

    mock_mark.assert_called_once()
    update.callback_query.edit_message_text.assert_called_once()
    call_text = update.callback_query.edit_message_text.call_args[0][0]
    assert "2" in call_text
