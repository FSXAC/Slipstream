"""Tests for Phase 3.4 — dedup callback handler."""
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from bot.handlers.dedup import handle
from db.models import Task
from db.queries import create_task, get_task, list_tasks_by_status


# ── helpers ───────────────────────────────────────────────────────────────────

def _make_callback(user_id, data, user_data=None):
    update = MagicMock()
    update.effective_user = MagicMock()
    update.effective_user.id = user_id
    update.callback_query = AsyncMock()
    update.callback_query.data = data
    context = MagicMock()
    context.user_data = user_data if user_data is not None else {}
    return update, context


def _create_backlog_task(conn, title):
    task = Task(title=title, source="telegram", status="backlog")
    create_task(conn, task)
    conn.commit()
    return task


# ── unauthorized ──────────────────────────────────────────────────────────────

def test_unauthorized_ignored():
    update, context = _make_callback(user_id=9999, data="dedup:addnew:abc")
    with patch("bot.security.ALLOWED_IDS", {42}):
        asyncio.run(handle(update, context))
    update.callback_query.answer.assert_not_called()


# ── addnew action ─────────────────────────────────────────────────────────────

def test_addnew_promotes_cancelled_task_to_backlog(db_conn):
    task = Task(title="Buy oat milk", source="telegram", status="cancelled")
    create_task(db_conn, task)
    db_conn.commit()

    update, context = _make_callback(
        user_id=42,
        data=f"dedup:addnew:{task.id}",
    )

    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.dedup.get_connection", return_value=db_conn),
        patch("bot.handlers.dedup.update_task_status") as mock_update,
    ):
        asyncio.run(handle(update, context))

    mock_update.assert_called_once_with(db_conn, task.id, "backlog")
    update.callback_query.edit_message_text.assert_called_once()
    msg = update.callback_query.edit_message_text.call_args[1].get(
        "text", update.callback_query.edit_message_text.call_args[0][0]
    )
    assert "Buy oat milk" in msg


def test_addnew_reply_mentions_task_title(db_conn):
    task = Task(title="Go for a run", source="telegram", status="cancelled")
    create_task(db_conn, task)
    db_conn.commit()

    update, context = _make_callback(
        user_id=42,
        data=f"dedup:addnew:{task.id}",
    )

    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.dedup.get_connection", return_value=db_conn),
    ):
        asyncio.run(handle(update, context))

    call_kwargs = update.callback_query.edit_message_text.call_args
    text = call_kwargs[1].get("text") or call_kwargs[0][0]
    assert "Go for a run" in text


# ── unknown action ────────────────────────────────────────────────────────────

def test_unknown_action_is_silently_ignored(db_conn):
    task = Task(title="Some task", source="telegram", status="inbox")
    create_task(db_conn, task)
    db_conn.commit()

    update, context = _make_callback(
        user_id=42,
        data=f"dedup:replace:{task.id}",
    )

    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.dedup.get_connection", return_value=db_conn),
        patch("bot.handlers.dedup.update_task_status") as mock_update,
    ):
        asyncio.run(handle(update, context))

    mock_update.assert_not_called()


# ── missing task ─────────────────────────────────────────────────────────────

def test_missing_task_shows_error(db_conn):
    fake_id = "00000000-0000-0000-0000-000000000000"
    update, context = _make_callback(
        user_id=42,
        data=f"dedup:addnew:{fake_id}",
    )

    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.dedup.get_connection", return_value=db_conn),
    ):
        asyncio.run(handle(update, context))

    update.callback_query.edit_message_text.assert_called_once()
    msg = update.callback_query.edit_message_text.call_args[0][0]
    assert "longer exists" in msg.lower() or "no longer" in msg.lower()


# ── malformed callback_data ───────────────────────────────────────────────────

def test_malformed_data_is_silently_ignored():
    update, context = _make_callback(user_id=42, data="dedup:only_two_parts")
    with patch("bot.security.ALLOWED_IDS", {42}):
        asyncio.run(handle(update, context))
    update.callback_query.edit_message_text.assert_not_called()
