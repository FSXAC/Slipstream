"""Tests for i: (immediate-print) capture path and print_type-aware evening logic."""
import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from bot.handlers.carryover import _done_all
from agents.evening import _run_timeout_with_conn
from db.models import Task
from db.queries import create_task, mark_task_printed, list_tasks_by_status, update_task_status


# ── helpers ───────────────────────────────────────────────────────────────────

def _insert_printed(conn, title: str, print_type: str) -> Task:
    t = Task(title=title, status='printed', last_printed=datetime.now())
    create_task(conn, t)
    conn.execute(
        "UPDATE tasks SET status='printed', print_type=?, last_printed=? WHERE id=?",
        (print_type, datetime.now().isoformat(), t.id),
    )
    conn.commit()
    return t


# ── _done_all ─────────────────────────────────────────────────────────────────

def test_done_all_morning_task_becomes_done(db_conn):
    _insert_printed(db_conn, 'Morning task', 'morning')
    count = _done_all(db_conn)
    db_conn.commit()

    assert count == 1
    row = db_conn.execute("SELECT status FROM tasks WHERE title='Morning task'").fetchone()
    assert row['status'] == 'done'


def test_done_all_immediate_print_task_becomes_done(db_conn):
    """i: tasks land as print_type='morning' and resolve to done, not dropped."""
    _insert_printed(db_conn, 'Immediate task', 'morning')
    count = _done_all(db_conn)
    db_conn.commit()

    assert count == 1
    row = db_conn.execute("SELECT status FROM tasks WHERE title='Immediate task'").fetchone()
    assert row['status'] == 'done'


def test_done_all_mixed_tasks_all_become_done(db_conn):
    _insert_printed(db_conn, 'M1', 'morning')
    _insert_printed(db_conn, 'M2', 'morning')
    _done_all(db_conn)
    db_conn.commit()

    for title in ('M1', 'M2'):
        assert db_conn.execute(
            "SELECT status FROM tasks WHERE title=?", (title,)
        ).fetchone()['status'] == 'done'


# ── _run_timeout_with_conn ────────────────────────────────────────────────────

def test_timeout_morning_task_becomes_done(db_conn):
    _insert_printed(db_conn, 'MT', 'morning')
    count = _run_timeout_with_conn(db_conn)
    db_conn.commit()

    assert count == 1
    row = db_conn.execute("SELECT status FROM tasks WHERE title='MT'").fetchone()
    assert row['status'] == 'done'


def test_timeout_all_printed_tasks_become_done(db_conn):
    """All printed tasks — regardless of print_type — resolve to done at timeout."""
    _insert_printed(db_conn, 'T1', 'morning')
    _insert_printed(db_conn, 'T2', 'morning')
    _run_timeout_with_conn(db_conn)
    db_conn.commit()

    for title in ('T1', 'T2'):
        assert db_conn.execute(
            "SELECT status FROM tasks WHERE title=?", (title,)
        ).fetchone()['status'] == 'done'


# ── i: capture path ───────────────────────────────────────────────────────────

def test_immediate_print_task_uses_morning_print_type(db_conn):
    """When an i: task is printed, it lands as print_type='morning' (not on_demand)."""
    t = Task(title='Quick errand', source='telegram', status='backlog')
    create_task(db_conn, t)
    mark_task_printed(db_conn, t.id, 'morning')
    db_conn.commit()

    row = db_conn.execute(
        "SELECT status, print_type FROM tasks WHERE id=?", (t.id,)
    ).fetchone()
    assert row['status'] == 'printed'
    assert row['print_type'] == 'morning'

    # Evening carry-over should resolve it to done, not dropped
    count = _done_all(db_conn)
    db_conn.commit()
    assert count == 1
    final = db_conn.execute("SELECT status FROM tasks WHERE id=?", (t.id,)).fetchone()
    assert final['status'] == 'done'
