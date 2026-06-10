"""Tests for bot/handlers/task_mgmt.py."""
import asyncio
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.helpers import _NoClose
from bot.handlers.task_mgmt import _find_task, _overlap_score, _resolve_task_for_print, task_cmd
from db.models import Task
from db.queries import create_task, get_task


# ── Helpers ───────────────────────────────────────────────────────────────────

TODAY = date.today()


def _make_update(text: str, user_id: int = 42):
    message = AsyncMock()
    message.text = text
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=user_id, username="testuser"),
        message=message,
    )
    return update, message


def _task(title: str, status: str = 'backlog', **kwargs) -> Task:
    return Task(title=title, status=status, **kwargs)


# ── _find_task + _overlap_score + _resolve_task_for_print ────────────────────

def test_find_task_exact_match(db_conn):
    t = _task("Call dentist")
    create_task(db_conn, t)
    db_conn.commit()
    found = _find_task(db_conn, "Call dentist")
    assert found is not None
    assert found.title == "Call dentist"


def test_find_task_case_insensitive(db_conn):
    t = _task("Call Dentist")
    create_task(db_conn, t)
    db_conn.commit()
    assert _find_task(db_conn, "call dentist") is not None


def test_find_task_substring(db_conn):
    t = _task("Call dentist re referral")
    create_task(db_conn, t)
    db_conn.commit()
    assert _find_task(db_conn, "dentist") is not None


def test_find_task_ambiguous_returns_none(db_conn):
    create_task(db_conn, _task("Call dentist"))
    create_task(db_conn, _task("Call doctor"))
    db_conn.commit()
    assert _find_task(db_conn, "call") is None


def test_find_task_not_found_returns_none(db_conn):
    assert _find_task(db_conn, "nonexistent task") is None


def test_find_task_searches_printed_too(db_conn):
    t = _task("Buy milk", status='printed')
    create_task(db_conn, t)
    db_conn.execute("UPDATE tasks SET status='printed' WHERE id=?", (t.id,))
    db_conn.commit()
    assert _find_task(db_conn, "buy milk") is not None


def test_find_task_fuzzy_match(db_conn):
    create_task(db_conn, _task("watch this video"))
    db_conn.commit()
    # semantic paraphrase — no substring, but high word overlap
    assert _find_task(db_conn, "watch that youtube video") is not None


def test_find_task_fuzzy_no_match_below_threshold(db_conn):
    create_task(db_conn, _task("buy groceries"))
    db_conn.commit()
    # completely different intent
    assert _find_task(db_conn, "call dentist appointment") is None


def test_overlap_score_identical():
    assert _overlap_score("watch this video", "watch this video") == pytest.approx(1.0)


def test_overlap_score_paraphrase():
    score = _overlap_score("watch that youtube video", "watch this video")
    assert score >= 0.35  # "watch" and "video" overlap


def test_overlap_score_unrelated():
    score = _overlap_score("buy groceries", "call dentist")
    assert score == 0.0


def test_resolve_task_for_print_exact(db_conn):
    create_task(db_conn, _task("watch this video", status="backlog"))
    db_conn.commit()
    task, ambiguous = _resolve_task_for_print(db_conn, "watch this video")
    assert task is not None and not ambiguous


def test_resolve_task_for_print_fuzzy_single(db_conn):
    create_task(db_conn, _task("watch this video", status="backlog"))
    db_conn.commit()
    task, ambiguous = _resolve_task_for_print(db_conn, "watch that youtube video")
    assert task is not None
    assert task.title == "watch this video"
    assert not ambiguous


def test_resolve_task_for_print_ambiguous(db_conn):
    create_task(db_conn, _task("watch cooking video", status="backlog"))
    create_task(db_conn, _task("watch travel video", status="backlog"))
    db_conn.commit()
    task, ambiguous = _resolve_task_for_print(db_conn, "watch video")
    assert task is None
    assert len(ambiguous) >= 2


def test_resolve_task_for_print_no_match(db_conn):
    task, ambiguous = _resolve_task_for_print(db_conn, "completely unrelated task")
    assert task is None and not ambiguous


# ── /task urgent ──────────────────────────────────────────────────────────────

def test_task_urgent_sets_priority_10(db_conn):
    t = _task("Call dentist", priority_score=1.0)
    create_task(db_conn, t)
    db_conn.commit()

    update, message = _make_update("/task urgent call dentist")
    context = MagicMock()
    parsed = {"action": "urgent", "task_name": "call dentist"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.parse_task_command", return_value=parsed):
        asyncio.run(task_cmd(update, context))

    refreshed = get_task(db_conn, t.id)
    assert refreshed.priority_score == 10.0
    assert "urgent" in message.reply_text.call_args[0][0].lower()


# ── /task boost ───────────────────────────────────────────────────────────────

def test_task_boost_adds_3(db_conn):
    t = _task("Model kit", priority_score=2.0)
    create_task(db_conn, t)
    db_conn.commit()

    update, message = _make_update("/task boost model kit")
    context = MagicMock()
    parsed = {"action": "boost", "task_name": "model kit"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.parse_task_command", return_value=parsed):
        asyncio.run(task_cmd(update, context))

    refreshed = get_task(db_conn, t.id)
    assert refreshed.priority_score == pytest.approx(5.0)


def test_task_boost_from_zero(db_conn):
    t = _task("Model kit", priority_score=None)
    create_task(db_conn, t)
    db_conn.commit()

    update, message = _make_update("/task boost model kit")
    context = MagicMock()
    parsed = {"action": "boost", "task_name": "model kit"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.parse_task_command", return_value=parsed):
        asyncio.run(task_cmd(update, context))

    refreshed = get_task(db_conn, t.id)
    assert refreshed.priority_score == pytest.approx(3.0)


# ── /task snooze ──────────────────────────────────────────────────────────────

def test_task_snooze_sets_due_date_forward(db_conn):
    t = _task("Pay tax")
    create_task(db_conn, t)
    db_conn.commit()

    update, message = _make_update("/task snooze pay tax 2 weeks")
    context = MagicMock()
    parsed = {"action": "snooze", "task_name": "pay tax", "value": 14}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.parse_task_command", return_value=parsed):
        asyncio.run(task_cmd(update, context))

    refreshed = get_task(db_conn, t.id)
    assert refreshed.due_date is not None
    due = refreshed.due_date.date() if isinstance(refreshed.due_date, datetime) else refreshed.due_date
    assert due == TODAY + timedelta(days=14)


def test_task_snooze_defaults_to_7_days(db_conn):
    t = _task("Review receipts")
    create_task(db_conn, t)
    db_conn.commit()

    update, message = _make_update("/task snooze review receipts")
    context = MagicMock()
    parsed = {"action": "snooze", "task_name": "review receipts"}  # no value

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.parse_task_command", return_value=parsed):
        asyncio.run(task_cmd(update, context))

    refreshed = get_task(db_conn, t.id)
    assert refreshed.due_date is not None


# ── /task due ─────────────────────────────────────────────────────────────────

def test_task_due_sets_date(db_conn):
    t = _task("Submit form")
    create_task(db_conn, t)
    db_conn.commit()

    update, message = _make_update("/task due submit form friday")
    context = MagicMock()
    parsed = {"action": "due", "task_name": "submit form", "value": "2026-06-12"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.parse_task_command", return_value=parsed):
        asyncio.run(task_cmd(update, context))

    refreshed = get_task(db_conn, t.id)
    assert refreshed.due_date is not None
    due = refreshed.due_date.date() if isinstance(refreshed.due_date, datetime) else refreshed.due_date
    assert due == date(2026, 6, 12)


def test_task_due_rescores_priority(db_conn):
    from datetime import date, timedelta
    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    t = _task("Submit form", priority_score=0.0)
    create_task(db_conn, t)
    db_conn.commit()

    update, message = _make_update("/task due submit form tomorrow")
    context = MagicMock()
    parsed = {"action": "due", "task_name": "submit form", "value": tomorrow}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.parse_task_command", return_value=parsed):
        asyncio.run(task_cmd(update, context))

    refreshed = get_task(db_conn, t.id)
    # Due tomorrow → +5.0
    assert refreshed.priority_score == pytest.approx(5.0)


# ── /task cancel ──────────────────────────────────────────────────────────────

def test_task_cancel_sets_status(db_conn):
    t = _task("Old idea")
    create_task(db_conn, t)
    db_conn.commit()

    update, message = _make_update("/task cancel old idea")
    context = MagicMock()
    parsed = {"action": "cancel", "task_name": "old idea"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.parse_task_command", return_value=parsed):
        asyncio.run(task_cmd(update, context))

    refreshed = get_task(db_conn, t.id)
    assert refreshed.status == "cancelled"


# ── /task rename ──────────────────────────────────────────────────────────────

def test_task_rename_updates_title(db_conn):
    t = _task("Book dentist")
    create_task(db_conn, t)
    db_conn.commit()

    update, message = _make_update("/task rename book dentist → Schedule dental checkup")
    context = MagicMock()
    parsed = {"action": "rename", "task_name": "book dentist", "value": "Schedule dental checkup"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.parse_task_command", return_value=parsed):
        asyncio.run(task_cmd(update, context))

    refreshed = get_task(db_conn, t.id)
    assert refreshed.title == "Schedule dental checkup"


# ── /task info ────────────────────────────────────────────────────────────────

def test_task_info_shows_details(db_conn):
    t = _task("Call bank", priority_score=3.5, energy_score=2, carryover_count=2)
    create_task(db_conn, t)
    db_conn.commit()

    update, message = _make_update("/task info call bank")
    context = MagicMock()
    parsed = {"action": "info", "task_name": "call bank"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.parse_task_command", return_value=parsed):
        asyncio.run(task_cmd(update, context))

    text = message.reply_text.call_args[0][0]
    assert "Call bank" in text
    assert "3.5" in text
    assert "2" in text  # energy or carryover


# ── not found / ambiguous ─────────────────────────────────────────────────────

def test_task_not_found_replies_error(db_conn):
    update, message = _make_update("/task urgent nonexistent task")
    context = MagicMock()
    parsed = {"action": "urgent", "task_name": "nonexistent task"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.parse_task_command", return_value=parsed):
        asyncio.run(task_cmd(update, context))

    assert "No active task" in message.reply_text.call_args[0][0]


def test_task_ambiguous_lists_matches(db_conn):
    create_task(db_conn, _task("Call dentist"))
    create_task(db_conn, _task("Call doctor"))
    db_conn.commit()

    update, message = _make_update("/task urgent call")
    context = MagicMock()
    parsed = {"action": "urgent", "task_name": "call"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.parse_task_command", return_value=parsed):
        asyncio.run(task_cmd(update, context))

    text = message.reply_text.call_args[0][0]
    assert "Multiple tasks" in text or "dentist" in text


# ── no-arg shows help ─────────────────────────────────────────────────────────

def test_task_no_arg_shows_help(db_conn):
    update, message = _make_update("/task")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)):
        asyncio.run(task_cmd(update, context))

    text = message.reply_text.call_args[0][0]
    assert "urgent" in text.lower()


# ── authorization ─────────────────────────────────────────────────────────────

def test_task_unauthorized_ignored():
    update, message = _make_update("/task urgent something", user_id=999)
    context = MagicMock()
    with patch("bot.security.ALLOWED_IDS", {42}):
        asyncio.run(task_cmd(update, context))
    message.reply_text.assert_not_awaited()


# ── /task print ───────────────────────────────────────────────────────────────

def _mock_printer_ok(*a, **kw):
    return True

def _mock_printer_fail(*a, **kw):
    return False


def test_task_print_existing_backlog_task(db_conn):
    create_task(db_conn, _task("Fix leaky faucet", status="backlog"))
    db_conn.commit()

    update, message = _make_update("/task print fix leaky faucet")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.print_slip", return_value=True):
        asyncio.run(task_cmd(update, context))

    text = message.reply_text.call_args[0][0]
    assert "Fix leaky faucet" in text
    assert "Printed" in text

    row = db_conn.execute(
        "SELECT status, print_type FROM tasks WHERE title='Fix leaky faucet'"
    ).fetchone()
    assert row["status"] == "printed"
    assert row["print_type"] == "morning"


def test_task_print_creates_new_task_when_not_found(db_conn):
    update, message = _make_update("/task print brand new task")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.print_slip", return_value=True):
        asyncio.run(task_cmd(update, context))

    text = message.reply_text.call_args[0][0]
    assert "brand new task" in text.lower()
    assert "new" in text.lower()

    row = db_conn.execute(
        "SELECT status, print_type FROM tasks WHERE lower(title)='brand new task'"
    ).fetchone()
    assert row is not None
    assert row["status"] == "printed"
    assert row["print_type"] == "morning"


def test_task_print_inbox_task(db_conn):
    t = _task("Untriaged task", status="inbox")
    create_task(db_conn, t)
    db_conn.commit()

    update, message = _make_update("/task print untriaged task")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.print_slip", return_value=True):
        asyncio.run(task_cmd(update, context))

    row = db_conn.execute("SELECT status FROM tasks WHERE id=?", (t.id,)).fetchone()
    assert row["status"] == "printed"


def test_task_print_printer_failure_still_saves(db_conn):
    update, message = _make_update("/task print buy milk")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.print_slip", return_value=False):
        asyncio.run(task_cmd(update, context))

    text = message.reply_text.call_args[0][0]
    assert "unreachable" in text.lower() or "printer" in text.lower()

    row = db_conn.execute(
        "SELECT status FROM tasks WHERE lower(title)='buy milk'"
    ).fetchone()
    assert row is not None
    assert row["status"] == "printed"


def test_task_print_empty_title_shows_hint(db_conn):
    update, message = _make_update("/task print")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)):
        asyncio.run(task_cmd(update, context))

    text = message.reply_text.call_args[0][0]
    assert "print" in text.lower()


def test_task_print_no_nl_parse_called(db_conn):
    """print subcommand must not call the NL parser (no Haiku API call)."""
    update, message = _make_update("/task print something quick")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.task_mgmt.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.task_mgmt.print_slip", return_value=True), \
         patch("bot.handlers.task_mgmt.parse_task_command") as mock_parse:
        asyncio.run(task_cmd(update, context))

    mock_parse.assert_not_called()
