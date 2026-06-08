"""Tests for agents/ondemand.py and related print_type-aware logic."""
import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from agents.ondemand import print_ondemand
from bot.handlers.carryover import _done_all
from agents.evening import _run_timeout_with_conn
from db.models import Task
from db.queries import create_task, mark_task_printed, list_tasks_by_status


# ── DummyPrinter ──────────────────────────────────────────────────────────────

class _Ok:
    def text(self, s): pass
    def cut(self): pass
    def close(self): pass


class _Fail:
    def text(self, s): raise OSError("printer error")
    def cut(self): pass
    def close(self): pass


# ── print_ondemand ────────────────────────────────────────────────────────────

def test_print_ondemand_creates_task(db_conn):
    ok, task = print_ondemand("model kit session", db_conn, _printer=_Ok())
    db_conn.commit()

    assert ok
    assert task.id is not None
    row = db_conn.execute("SELECT status, print_type FROM tasks WHERE id=?", (task.id,)).fetchone()
    assert row['status'] == 'printed'
    assert row['print_type'] == 'on_demand'


def test_print_ondemand_returns_task_with_title(db_conn):
    _, task = print_ondemand("Buy a kite", db_conn, _printer=_Ok())
    assert task.title == "Buy a kite"


def test_print_ondemand_returns_false_on_printer_error(db_conn):
    ok, task = print_ondemand("Doomed task", db_conn, _printer=_Fail())
    db_conn.commit()
    assert not ok
    # Task is still in DB as printed so evening agent can handle it
    row = db_conn.execute("SELECT status FROM tasks WHERE id=?", (task.id,)).fetchone()
    assert row['status'] == 'printed'


# ── _done_all — print_type-aware ─────────────────────────────────────────────

def _insert_printed(conn, title: str, print_type: str) -> Task:
    t = Task(title=title, status='printed', last_printed=datetime.now())
    create_task(conn, t)
    conn.execute(
        "UPDATE tasks SET status='printed', print_type=?, last_printed=? WHERE id=?",
        (print_type, datetime.now().isoformat(), t.id),
    )
    conn.commit()
    return t


def test_done_all_morning_task_becomes_done(db_conn):
    _insert_printed(db_conn, 'Morning task', 'morning')
    count = _done_all(db_conn)
    db_conn.commit()

    assert count == 1
    row = db_conn.execute("SELECT status FROM tasks WHERE title='Morning task'").fetchone()
    assert row['status'] == 'done'


def test_done_all_ondemand_task_becomes_dropped(db_conn):
    _insert_printed(db_conn, 'On-demand task', 'on_demand')
    count = _done_all(db_conn)
    db_conn.commit()

    assert count == 1
    row = db_conn.execute("SELECT status FROM tasks WHERE title='On-demand task'").fetchone()
    assert row['status'] == 'dropped'


def test_done_all_mixed_types(db_conn):
    _insert_printed(db_conn, 'M1', 'morning')
    _insert_printed(db_conn, 'OD1', 'on_demand')
    _done_all(db_conn)
    db_conn.commit()

    assert db_conn.execute("SELECT status FROM tasks WHERE title='M1'").fetchone()['status'] == 'done'
    assert db_conn.execute("SELECT status FROM tasks WHERE title='OD1'").fetchone()['status'] == 'dropped'


# ── _run_timeout_with_conn — print_type-aware ─────────────────────────────────

def test_timeout_morning_task_becomes_done(db_conn):
    _insert_printed(db_conn, 'MT', 'morning')
    count = _run_timeout_with_conn(db_conn)
    db_conn.commit()

    assert count == 1
    row = db_conn.execute("SELECT status FROM tasks WHERE title='MT'").fetchone()
    assert row['status'] == 'done'


def test_timeout_ondemand_task_becomes_dropped(db_conn):
    _insert_printed(db_conn, 'OD', 'on_demand')
    count = _run_timeout_with_conn(db_conn)
    db_conn.commit()

    assert count == 1
    row = db_conn.execute("SELECT status FROM tasks WHERE title='OD'").fetchone()
    assert row['status'] == 'dropped'
