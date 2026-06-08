"""Tests for Phase 2.8 — printer failure fallback."""
from unittest.mock import MagicMock, patch

import pytest

from agents.notify import _create_check_printer_task, notify_failure, _CHECK_PRINTER_TITLE
from agents.ondemand import print_ondemand
from db.models import Task
from db.queries import list_tasks_by_status


# ── _create_check_printer_task ────────────────────────────────────────────────

def test_creates_check_printer_task(db_conn):
    _create_check_printer_task(db_conn)
    db_conn.commit()

    tasks = list_tasks_by_status(db_conn, 'backlog')
    titles = [t.title for t in tasks]
    assert _CHECK_PRINTER_TITLE in titles


def test_idempotent_no_duplicate(db_conn):
    _create_check_printer_task(db_conn)
    _create_check_printer_task(db_conn)
    db_conn.commit()

    rows = db_conn.execute(
        "SELECT count(*) FROM tasks WHERE title=?", (_CHECK_PRINTER_TITLE,)
    ).fetchone()
    assert rows[0] == 1


def test_does_not_recreate_if_already_in_backlog(db_conn):
    _create_check_printer_task(db_conn)
    db_conn.commit()
    _create_check_printer_task(db_conn)
    db_conn.commit()

    count = db_conn.execute(
        "SELECT count(*) FROM tasks WHERE title=?", (_CHECK_PRINTER_TITLE,)
    ).fetchone()[0]
    assert count == 1


def test_recreates_after_done(db_conn):
    _create_check_printer_task(db_conn)
    db_conn.execute(
        "UPDATE tasks SET status='done' WHERE title=?", (_CHECK_PRINTER_TITLE,)
    )
    db_conn.commit()

    _create_check_printer_task(db_conn)
    db_conn.commit()

    count = db_conn.execute(
        "SELECT count(*) FROM tasks WHERE title=?", (_CHECK_PRINTER_TITLE,)
    ).fetchone()[0]
    assert count == 2  # old done + new backlog


# ── notify_failure ────────────────────────────────────────────────────────────

def test_notify_failure_creates_task_and_skips_telegram_when_no_token(db_conn):
    with patch.dict("os.environ", {"TELEGRAM_TOKEN": ""}):
        notify_failure([], 'morning', db_conn)

    tasks = list_tasks_by_status(db_conn, 'backlog')
    assert any(t.title == _CHECK_PRINTER_TITLE for t in tasks)


def test_notify_failure_none_conn_does_not_crash():
    with patch.dict("os.environ", {"TELEGRAM_TOKEN": ""}):
        notify_failure([], 'morning', None)  # should not raise


# ── ondemand printer failure triggers notify ──────────────────────────────────

class _FailPrinter:
    def text(self, s): raise OSError("no ink")
    def cut(self): pass
    def close(self): pass


def test_ondemand_failure_creates_check_printer_task(db_conn):
    with (
        patch("agents.notify.os.getenv", return_value=""),
        patch("bot.security.ALLOWED_IDS", {42}),
    ):
        ok, task = print_ondemand("Test failure", db_conn, _printer=_FailPrinter())
        db_conn.commit()

    assert not ok
    tasks = list_tasks_by_status(db_conn, 'backlog')
    assert any(t.title == _CHECK_PRINTER_TITLE for t in tasks)
