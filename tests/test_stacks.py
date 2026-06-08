"""Tests for bot/handlers/stacks.py."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.helpers import _NoClose
from bot.handlers.stacks import _find_habit_by_name, _stack_label, stack_cmd
from db.models import Habit, HabitStack
from db.queries import create_habit, create_stack, list_active_stacks


# ── Fixtures ──────────────────────────────────────────────────────────────────

def _make_update(text: str, user_id: int = 42):
    message = AsyncMock()
    message.text = text
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=user_id, username="testuser"),
        message=message,
    )
    return update, message


def _habit(name: str, **kwargs) -> Habit:
    defaults = dict(prints_as=name, quota=5, window='week')
    defaults.update(kwargs)
    return Habit(name=name, **defaults)


# ── _find_habit_by_name ───────────────────────────────────────────────────────

def test_find_habit_exact_match(db_conn):
    h = _habit("Meditate")
    create_habit(db_conn, h)
    db_conn.commit()
    found = _find_habit_by_name(db_conn, "Meditate")
    assert found is not None
    assert found.name == "Meditate"


def test_find_habit_case_insensitive(db_conn):
    h = _habit("Meditate")
    create_habit(db_conn, h)
    db_conn.commit()
    found = _find_habit_by_name(db_conn, "meditate")
    assert found is not None


def test_find_habit_substring_single_match(db_conn):
    h = _habit("Morning Run")
    create_habit(db_conn, h)
    db_conn.commit()
    found = _find_habit_by_name(db_conn, "run")
    assert found is not None


def test_find_habit_substring_ambiguous_returns_none(db_conn):
    create_habit(db_conn, _habit("Morning Run"))
    create_habit(db_conn, _habit("Evening Run"))
    db_conn.commit()
    found = _find_habit_by_name(db_conn, "run")
    assert found is None


def test_find_habit_not_found_returns_none(db_conn):
    assert _find_habit_by_name(db_conn, "nonexistent") is None


# ── _stack_label ──────────────────────────────────────────────────────────────

def test_stack_label_two_habits(db_conn):
    h1 = _habit("Meditate")
    h2 = _habit("Journal")
    create_habit(db_conn, h1)
    create_habit(db_conn, h2)
    db_conn.commit()

    stack = HabitStack(anchor_type='habit', anchor_id=h1.id, steps=[h1.id, h2.id])
    label = _stack_label(db_conn, stack)
    assert label == "Meditate → Journal"


def test_stack_label_three_habits(db_conn):
    h1 = _habit("A")
    h2 = _habit("B")
    h3 = _habit("C")
    for h in [h1, h2, h3]:
        create_habit(db_conn, h)
    db_conn.commit()

    stack = HabitStack(anchor_type='habit', anchor_id=h1.id, steps=[h1.id, h2.id, h3.id])
    label = _stack_label(db_conn, stack)
    assert label == "A → B → C"


# ── /stack command: list ──────────────────────────────────────────────────────

def test_stack_list_empty(db_conn):
    update, message = _make_update("/stack")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.stacks.get_connection", return_value=_NoClose(db_conn)):
        asyncio.run(stack_cmd(update, context))

    text = message.reply_text.call_args[0][0]
    assert "No stacks yet" in text


def test_stack_list_shows_existing(db_conn):
    h1 = _habit("Meditate")
    h2 = _habit("Journal")
    create_habit(db_conn, h1)
    create_habit(db_conn, h2)
    stack = HabitStack(anchor_type='habit', anchor_id=h1.id, steps=[h1.id, h2.id])
    create_stack(db_conn, stack)
    db_conn.commit()

    update, message = _make_update("/stack")
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.stacks.get_connection", return_value=_NoClose(db_conn)):
        asyncio.run(stack_cmd(update, context))

    text = message.reply_text.call_args[0][0]
    assert "Meditate" in text
    assert "Journal" in text


# ── /stack command: create ────────────────────────────────────────────────────

def test_stack_create_two_existing_habits(db_conn):
    h1 = _habit("Meditate")
    h2 = _habit("Journal")
    create_habit(db_conn, h1)
    create_habit(db_conn, h2)
    db_conn.commit()

    update, message = _make_update("/stack meditate then journal")
    context = MagicMock()
    parsed = {
        "action": "create",
        "habit_names": ["Meditate", "Journal"],
        "inline_specs": [],
    }

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.stacks.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.stacks.parse_stack_command", return_value=parsed):
        asyncio.run(stack_cmd(update, context))

    stacks = list_active_stacks(db_conn)
    assert len(stacks) == 1
    assert h1.id in stacks[0].steps
    assert h2.id in stacks[0].steps

    text = message.reply_text.call_args[0][0]
    assert "Stack created" in text


def test_stack_create_inline_new_habits(db_conn):
    update, message = _make_update("/stack stretch then cold shower")
    context = MagicMock()
    parsed = {
        "action": "create",
        "habit_names": ["Stretch", "Cold Shower"],
        "inline_specs": [],
    }

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.stacks.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.stacks.parse_stack_command", return_value=parsed):
        asyncio.run(stack_cmd(update, context))

    stacks = list_active_stacks(db_conn)
    assert len(stacks) == 1

    text = message.reply_text.call_args[0][0]
    assert "New habits added" in text


def test_stack_create_requires_two_habits(db_conn):
    update, message = _make_update("/stack meditate")
    context = MagicMock()
    parsed = {
        "action": "create",
        "habit_names": ["Meditate"],
        "inline_specs": [],
    }

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.stacks.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.stacks.parse_stack_command", return_value=parsed):
        asyncio.run(stack_cmd(update, context))

    assert "at least 2 habits" in message.reply_text.call_args[0][0]
    assert list_active_stacks(db_conn) == []


def test_stack_create_rejects_duplicate_habits(db_conn):
    h = _habit("Meditate")
    create_habit(db_conn, h)
    db_conn.commit()

    update, message = _make_update("/stack meditate then meditate")
    context = MagicMock()
    parsed = {
        "action": "create",
        "habit_names": ["Meditate", "Meditate"],
        "inline_specs": [],
    }

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.stacks.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.stacks.parse_stack_command", return_value=parsed):
        asyncio.run(stack_cmd(update, context))

    assert "same habit twice" in message.reply_text.call_args[0][0]


# ── /stack command: remove ────────────────────────────────────────────────────

def test_stack_remove_existing(db_conn):
    h1 = _habit("Meditate")
    h2 = _habit("Journal")
    create_habit(db_conn, h1)
    create_habit(db_conn, h2)
    stack = HabitStack(anchor_type='habit', anchor_id=h1.id, steps=[h1.id, h2.id])
    create_stack(db_conn, stack)
    db_conn.commit()

    update, message = _make_update("/stack remove meditate")
    context = MagicMock()
    parsed = {"action": "remove", "anchor_name": "meditate"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.stacks.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.stacks.parse_stack_command", return_value=parsed):
        asyncio.run(stack_cmd(update, context))

    assert list_active_stacks(db_conn) == []
    assert "Removed stack" in message.reply_text.call_args[0][0]


def test_stack_remove_not_found(db_conn):
    update, message = _make_update("/stack remove nonexistent")
    context = MagicMock()
    parsed = {"action": "remove", "anchor_name": "nonexistent"}

    with patch("bot.security.ALLOWED_IDS", {42}), \
         patch("bot.handlers.stacks.get_connection", return_value=_NoClose(db_conn)), \
         patch("bot.handlers.stacks.parse_stack_command", return_value=parsed):
        asyncio.run(stack_cmd(update, context))

    assert "No active stack" in message.reply_text.call_args[0][0]


# ── authorization ─────────────────────────────────────────────────────────────

def test_stack_unauthorized_ignored():
    update, message = _make_update("/stack", user_id=999)
    context = MagicMock()
    with patch("bot.security.ALLOWED_IDS", {42}):
        asyncio.run(stack_cmd(update, context))
    message.reply_text.assert_not_awaited()
