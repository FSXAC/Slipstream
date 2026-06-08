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
    update, context = _make_callback(user_id=9999, data="dedup:keep:abc")
    with patch("bot.security.ALLOWED_IDS", {42}):
        asyncio.run(handle(update, context))
    update.callback_query.answer.assert_not_called()


# ── keep action ───────────────────────────────────────────────────────────────

def test_keep_promotes_new_task_to_backlog(db_conn):
    new_task = Task(title="Buy oat milk", source="telegram", status="inbox")
    create_task(db_conn, new_task)
    db_conn.commit()

    update, context = _make_callback(
        user_id=42,
        data=f"dedup:keep:{new_task.id}",
        user_data={},
    )

    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.dedup.get_connection", return_value=db_conn),
        patch("bot.handlers.dedup.update_task_status") as mock_update,
    ):
        asyncio.run(handle(update, context))

    mock_update.assert_called_once_with(db_conn, new_task.id, "backlog")
    update.callback_query.edit_message_text.assert_called_once()


# ── merge action ──────────────────────────────────────────────────────────────

def test_merge_cancels_new_task(db_conn):
    existing = _create_backlog_task(db_conn, "Buy oat milk")
    new_task = Task(title="Get oat milk", source="telegram", status="inbox")
    create_task(db_conn, new_task)
    db_conn.commit()

    update, context = _make_callback(
        user_id=42,
        data=f"dedup:merge:{new_task.id}",
        user_data={f"dedup_{new_task.id}": existing.id},
    )

    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.dedup.get_connection", return_value=db_conn),
        patch("bot.handlers.dedup.update_task_status") as mock_update,
    ):
        asyncio.run(handle(update, context))

    # Only the new task should be cancelled; existing is untouched
    mock_update.assert_called_once_with(db_conn, new_task.id, "cancelled")


def test_merge_clears_stash(db_conn):
    existing = _create_backlog_task(db_conn, "Buy milk")
    new_task = Task(title="Get milk", source="telegram", status="inbox")
    create_task(db_conn, new_task)
    db_conn.commit()

    user_data = {f"dedup_{new_task.id}": existing.id}
    update, context = _make_callback(
        user_id=42,
        data=f"dedup:merge:{new_task.id}",
        user_data=user_data,
    )

    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.dedup.get_connection", return_value=db_conn),
    ):
        asyncio.run(handle(update, context))

    assert f"dedup_{new_task.id}" not in context.user_data


# ── replace action ────────────────────────────────────────────────────────────

def test_replace_cancels_existing_and_promotes_new(db_conn):
    existing = _create_backlog_task(db_conn, "Buy milk")
    new_task = Task(title="Buy oat milk instead", source="telegram", status="inbox")
    create_task(db_conn, new_task)
    db_conn.commit()

    update, context = _make_callback(
        user_id=42,
        data=f"dedup:replace:{new_task.id}",
        user_data={f"dedup_{new_task.id}": existing.id},
    )

    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.dedup.get_connection", return_value=db_conn),
        patch("bot.handlers.dedup.update_task_status") as mock_update,
    ):
        asyncio.run(handle(update, context))

    calls = {(args[1], args[2]) for args, _ in mock_update.call_args_list}
    assert (existing.id, "cancelled") in calls
    assert (new_task.id, "backlog") in calls


def test_replace_without_dup_id_shows_error(db_conn):
    new_task = Task(title="Buy milk", source="telegram", status="inbox")
    create_task(db_conn, new_task)
    db_conn.commit()

    # No dup_id stashed (simulates bot restart)
    update, context = _make_callback(
        user_id=42,
        data=f"dedup:replace:{new_task.id}",
        user_data={},
    )

    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.dedup.get_connection", return_value=db_conn),
        patch("bot.handlers.dedup.update_task_status") as mock_update,
    ):
        asyncio.run(handle(update, context))

    # No status change should occur
    mock_update.assert_not_called()
    update.callback_query.edit_message_text.assert_called_once()
    msg = update.callback_query.edit_message_text.call_args[0][0]
    assert "expired" in msg.lower() or "session" in msg.lower()


# ── missing task ─────────────────────────────────────────────────────────────

def test_missing_task_shows_error(db_conn):
    fake_id = "00000000-0000-0000-0000-000000000000"
    update, context = _make_callback(
        user_id=42,
        data=f"dedup:keep:{fake_id}",
        user_data={},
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
