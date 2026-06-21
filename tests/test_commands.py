"""Tests for bot/handlers/commands.py."""
import asyncio
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from bot.handlers.commands import _format_task_list, list_all_callback, list_tasks, version
from db.models import Task


def _make_update(user_id=42):
    message = AsyncMock()
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=user_id),
        message=message,
    )
    return update, message


def _make_task(title, *, due_date=None, constraints=None, priority_score=10.0, energy_score=None):
    return Task(
        id="t1",
        title=title,
        description=None,
        status="backlog",
        print_type=None,
        parent_id=None,
        source=None,
        created_at=datetime(2026, 1, 1),
        due_date=due_date,
        last_printed=None,
        carryover_count=0,
        constraints=constraints,
        priority_score=priority_score,
        energy_score=energy_score,
        estimated_minutes=None,
        url=None,
    )


def test_version_replies_with_bot_version():
    update, message = _make_update()
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}):
        asyncio.run(version(update, context))

    from config.settings import BOT_VERSION
    message.reply_text.assert_awaited_once_with(f"Slipstream bot version {BOT_VERSION}")


# ── _format_task_list ─────────────────────────────────────────────────────────

def test_format_task_list_basic():
    tasks = [_make_task("Fix router"), _make_task("Buy milk")]
    text = _format_task_list(tasks, summary=None, limit=15)
    assert "Fix router" in text
    assert "Buy milk" in text
    assert "📋 *Backlog* (2 tasks)" in text


def test_format_task_list_with_summary():
    tasks = [_make_task("Fix router")]
    text = _format_task_list(tasks, summary="One urgent task.", limit=15)
    assert "One urgent task." in text


def test_format_task_list_truncation():
    tasks = [_make_task(f"Task {i}", priority_score=float(20 - i)) for i in range(20)]
    text = _format_task_list(tasks, summary=None, limit=15)
    assert "Task 0" in text
    assert "Task 14" in text
    assert "Task 15" not in text
    assert "…and 5 more" in text


def test_format_task_list_no_limit_shows_all():
    tasks = [_make_task(f"Task {i}") for i in range(20)]
    text = _format_task_list(tasks, summary=None, limit=None)
    assert "Task 19" in text
    assert "more" not in text


def test_format_task_list_overdue():
    today = date.today()
    overdue = datetime(today.year, today.month, today.day) - __import__("datetime").timedelta(days=2)
    # Use a fixed past date
    past = datetime(2020, 1, 1)
    tasks = [_make_task("Old task", due_date=past)]
    text = _format_task_list(tasks, summary=None, limit=15)
    assert "overdue" in text


def test_format_task_list_constraint_flag():
    tasks = [_make_task("Call insurance", constraints={"type": "business_hours"})]
    text = _format_task_list(tasks, summary=None, limit=15)
    assert "⚠️" in text


# ── list_tasks command ────────────────────────────────────────────────────────

def test_list_tasks_empty_backlog():
    update, message = _make_update()
    context = MagicMock()
    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.commands.get_connection"),
        patch("bot.handlers.commands.list_tasks_by_status", return_value=[]),
        patch("bot.handlers.commands.summarize_backlog", return_value=""),
    ):
        asyncio.run(list_tasks(update, context))
    message.reply_text.assert_awaited_once()
    assert "empty" in message.reply_text.call_args[0][0].lower()


def test_list_tasks_shows_summary():
    tasks = [_make_task("Fix router")]
    update, message = _make_update()
    context = MagicMock()
    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.commands.get_connection"),
        patch("bot.handlers.commands.list_tasks_by_status", return_value=tasks),
        patch("bot.handlers.commands.summarize_backlog", return_value="One overdue task."),
    ):
        asyncio.run(list_tasks(update, context))
    text = message.reply_text.call_args[0][0]
    assert "One overdue task." in text


def test_list_tasks_no_show_all_button_when_under_limit():
    tasks = [_make_task(f"Task {i}") for i in range(5)]
    update, message = _make_update()
    context = MagicMock()
    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.commands.get_connection"),
        patch("bot.handlers.commands.list_tasks_by_status", return_value=tasks),
        patch("bot.handlers.commands.summarize_backlog", return_value=""),
    ):
        asyncio.run(list_tasks(update, context))
    _, kwargs = message.reply_text.call_args
    assert kwargs.get("reply_markup") is None


def test_list_tasks_show_all_button_when_over_limit():
    tasks = [_make_task(f"Task {i}") for i in range(20)]
    update, message = _make_update()
    context = MagicMock()
    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.commands.get_connection"),
        patch("bot.handlers.commands.list_tasks_by_status", return_value=tasks),
        patch("bot.handlers.commands.summarize_backlog", return_value=""),
    ):
        asyncio.run(list_tasks(update, context))
    _, kwargs = message.reply_text.call_args
    keyboard = kwargs.get("reply_markup")
    assert keyboard is not None
    button = keyboard.inline_keyboard[0][0]
    assert button.callback_data == "list_all"
    assert "20" in button.text


# ── list_all_callback ─────────────────────────────────────────────────────────

def test_list_all_callback_edits_message_with_full_list():
    tasks = [_make_task(f"Task {i}") for i in range(20)]
    query = AsyncMock()
    query.data = "list_all"
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        callback_query=query,
    )
    context = MagicMock()
    with (
        patch("bot.security.ALLOWED_IDS", {42}),
        patch("bot.handlers.commands.get_connection"),
        patch("bot.handlers.commands.list_tasks_by_status", return_value=tasks),
    ):
        asyncio.run(list_all_callback(update, context))
    query.edit_message_text.assert_awaited_once()
    text = query.edit_message_text.call_args[0][0]
    assert "Task 19" in text
    assert "more" not in text
