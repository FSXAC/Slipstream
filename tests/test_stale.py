"""Tests for Phase 3.7 — stale task review callback handler."""
import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from bot.handlers.stale import handle
from db.models import Task
from db.queries import create_task


# ── helpers ───────────────────────────────────────────────────────────────────

def _make_callback(user_id, data):
    update = MagicMock()
    update.effective_user = MagicMock()
    update.effective_user.id = user_id
    update.callback_query = AsyncMock()
    update.callback_query.data = data
    context = MagicMock()
    context.user_data = {}
    return update, context


def _create_stale_task(conn, title):
    task = Task(title=title, source="telegram", status="backlog")
    task.created_at = datetime.now() - timedelta(days=20)
    create_task(conn, task)
    conn.commit()
    return task


# ── unauthorized ──────────────────────────────────────────────────────────────

def test_unauthorized_ignored():
    update, context = _make_callback(user_id=9999, data="stale:keep:abc")
    with patch("bot.security.ALLOWED_IDS", {42}):
        asyncio.run(handle(update, context))
    update.callback_query.answer.assert_not_called()


# ── keep action ───────────────────────────────────────────────────────────────

def test_keep_resets_task_age(db_conn):
    task = _create_stale_task(db_conn, "Call doctor")

    update, context = _make_callback(user_id=42, data=f"stale:keep:{task.id}")

    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.stale.get_connection", return_value=db_conn),
        patch("bot.handlers.stale.reset_task_age") as mock_reset,
    ):
        asyncio.run(handle(update, context))

    mock_reset.assert_called_once_with(db_conn, task.id)
    update.callback_query.edit_message_text.assert_called_once()
    msg = update.callback_query.edit_message_text.call_args[0][0]
    assert "kept" in msg.lower()


# ── delete action ─────────────────────────────────────────────────────────────

def test_delete_cancels_task(db_conn):
    task = _create_stale_task(db_conn, "Old errand")

    update, context = _make_callback(user_id=42, data=f"stale:delete:{task.id}")

    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.stale.get_connection", return_value=db_conn),
        patch("bot.handlers.stale.update_task_status") as mock_update,
    ):
        asyncio.run(handle(update, context))

    mock_update.assert_called_once_with(db_conn, task.id, "cancelled")
    update.callback_query.edit_message_text.assert_called_once()
    msg = update.callback_query.edit_message_text.call_args[0][0]
    assert "deleted" in msg.lower()


# ── missing task ──────────────────────────────────────────────────────────────

def test_missing_task_shows_error(db_conn):
    fake_id = "00000000-0000-0000-0000-000000000000"
    update, context = _make_callback(user_id=42, data=f"stale:keep:{fake_id}")

    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.stale.get_connection", return_value=db_conn),
    ):
        asyncio.run(handle(update, context))

    update.callback_query.edit_message_text.assert_called_once()
    msg = update.callback_query.edit_message_text.call_args[0][0]
    assert "no longer exists" in msg.lower()


# ── malformed data ────────────────────────────────────────────────────────────

def test_malformed_data_is_silently_ignored():
    update, context = _make_callback(user_id=42, data="stale:only_two_parts")
    with patch("bot.security.ALLOWED_IDS", {42}):
        asyncio.run(handle(update, context))
    update.callback_query.edit_message_text.assert_not_called()
