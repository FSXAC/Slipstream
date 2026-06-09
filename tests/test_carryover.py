"""Tests for bot/handlers/carryover.py — pure functions + unauthorized access."""
import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from bot.handlers.carryover import (
    _carryover, _done, _done_all, _relabel_done_all, _remove_task_row, handle,
)
from db.models import Task
from db.queries import create_task, list_tasks_by_status


# ── helpers ───────────────────────────────────────────────────────────────────

def _insert_printed(conn, title: str) -> Task:
    t = Task(title=title, status='printed', last_printed=datetime.now())
    create_task(conn, t)
    conn.execute(
        "UPDATE tasks SET status='printed', last_printed=? WHERE id=?",
        (datetime.now().isoformat(), t.id),
    )
    conn.commit()
    return t


def _kb(*task_ids: str) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(f"↩ t{i}", callback_data=f"carry:{tid}")]
        for i, tid in enumerate(task_ids)
    ]
    rows.append([InlineKeyboardButton("✓ All done", callback_data="done_all")])
    return InlineKeyboardMarkup(rows)


# ── _carryover ────────────────────────────────────────────────────────────────

def test_carryover_sets_status_backlog(db_conn):
    t = Task(title='Carry me', status='backlog')
    create_task(db_conn, t)
    db_conn.commit()

    _carryover(db_conn, t.id)
    db_conn.commit()

    row = db_conn.execute("SELECT status, carryover_count FROM tasks WHERE id=?", (t.id,)).fetchone()
    assert row['status'] == 'backlog'
    assert row['carryover_count'] == 1


def test_carryover_increments_count(db_conn):
    t = Task(title='Multi carry', status='backlog')
    create_task(db_conn, t)
    db_conn.execute("UPDATE tasks SET carryover_count=2 WHERE id=?", (t.id,))
    db_conn.commit()

    _carryover(db_conn, t.id)
    db_conn.commit()

    row = db_conn.execute("SELECT carryover_count FROM tasks WHERE id=?", (t.id,)).fetchone()
    assert row['carryover_count'] == 3


# ── _done ─────────────────────────────────────────────────────────────────────

def test_done_sets_status_done(db_conn):
    t = Task(title='Finish me', status='printed')
    create_task(db_conn, t)
    db_conn.commit()

    _done(db_conn, t.id)
    db_conn.commit()

    row = db_conn.execute("SELECT status FROM tasks WHERE id=?", (t.id,)).fetchone()
    assert row['status'] == 'done'


# ── _done_all ─────────────────────────────────────────────────────────────────

def test_done_all_marks_all_printed_today_done(db_conn):
    _insert_printed(db_conn, 'P1')
    _insert_printed(db_conn, 'P2')

    count = _done_all(db_conn)
    db_conn.commit()

    assert count == 2
    done = list_tasks_by_status(db_conn, 'done')
    assert len(done) == 2


def test_done_all_empty_returns_zero(db_conn):
    assert _done_all(db_conn) == 0


# ── _remove_task_row ──────────────────────────────────────────────────────────

def test_remove_task_row_removes_correct_row():
    kb = _kb('aaa', 'bbb', 'ccc')
    new_kb = _remove_task_row(kb, 'bbb')
    data_values = [btn.callback_data for row in new_kb.inline_keyboard for btn in row]
    assert 'carry:bbb' not in data_values
    assert 'carry:aaa' in data_values
    assert 'carry:ccc' in data_values
    assert 'done_all' in data_values


def test_remove_task_row_idempotent():
    kb = _kb('x')
    kb2 = _remove_task_row(kb, 'x')
    kb3 = _remove_task_row(kb2, 'x')
    assert kb2.inline_keyboard == kb3.inline_keyboard


def test_remove_task_row_preserves_done_all():
    kb = _kb('only')
    new_kb = _remove_task_row(kb, 'only')
    data_values = [btn.callback_data for row in new_kb.inline_keyboard for btn in row]
    assert 'done_all' in data_values


# ── _relabel_done_all ─────────────────────────────────────────────────────────

def test_relabel_done_all_changes_label():
    kb = _kb('aaa', 'bbb')
    new_kb = _relabel_done_all(kb)
    labels = [btn.text for row in new_kb.inline_keyboard for btn in row]
    assert '✓ Done the rest' in labels
    assert '✓ All done' not in labels


def test_relabel_done_all_preserves_callback_data():
    kb = _kb('x')
    new_kb = _relabel_done_all(kb)
    data_values = [btn.callback_data for row in new_kb.inline_keyboard for btn in row]
    assert 'done_all' in data_values


def test_relabel_done_all_idempotent():
    kb = _kb('x')
    kb2 = _relabel_done_all(kb)
    kb3 = _relabel_done_all(kb2)
    labels2 = [btn.text for row in kb2.inline_keyboard for btn in row]
    labels3 = [btn.text for row in kb3.inline_keyboard for btn in row]
    assert labels2 == labels3


def test_relabel_done_all_preserves_carry_rows():
    kb = _kb('aaa', 'bbb')
    new_kb = _relabel_done_all(kb)
    data_values = [btn.callback_data for row in new_kb.inline_keyboard for btn in row]
    assert 'carry:aaa' in data_values
    assert 'carry:bbb' in data_values


# ── handle — unauthorized user (closes Phase 2.1 callback coverage) ───────────

def _make_callback_update(user_id, data='carry:abc'):
    update = MagicMock()
    update.effective_user = MagicMock()
    update.effective_user.id = user_id
    update.callback_query = AsyncMock()
    update.callback_query.data = data
    return update


def test_handle_unauthorized_user_is_silently_dropped():
    update = _make_callback_update(user_id=99999)
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}):
        result = asyncio.run(handle(update, context))

    update.callback_query.answer.assert_not_called()
    assert result is None
