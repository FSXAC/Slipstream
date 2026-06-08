"""Tests for the live morning agent (agents/morning.py)."""
import pytest

from agents.morning import _eff_energy, select_batch, _run_with_conn
from config.settings import DAILY_ENERGY_BUDGET, DEFAULT_ENERGY_SCORE, MAX_SLIPS
from db.models import Task
from db.queries import create_task, list_tasks_by_status


# ── _eff_energy ────────────────────────────────────────────────────────────────

def test_eff_energy_uses_score():
    t = Task(title='x', energy_score=4, status='backlog')
    assert _eff_energy(t) == 4


def test_eff_energy_none_defaults():
    t = Task(title='x', energy_score=None, status='backlog')
    assert _eff_energy(t) == DEFAULT_ENERGY_SCORE


# ── select_batch ──────────────────────────────────────────────────────────────

def _tasks(*scores) -> list[Task]:
    """Build a list of Tasks with given energy scores (None allowed)."""
    return [Task(title=f't{i}', energy_score=s, status='backlog') for i, s in enumerate(scores)]


def test_select_batch_empty():
    assert select_batch([]) == []


def test_select_batch_anchor_first():
    tasks = _tasks(3, 4, 2, 1)
    batch = select_batch(tasks)
    assert _eff_energy(batch[0]) <= 2


def test_select_batch_respects_max_slips():
    tasks = _tasks(*([1] * (MAX_SLIPS + 5)))
    batch = select_batch(tasks)
    assert len(batch) <= MAX_SLIPS


def test_select_batch_respects_energy_budget():
    tasks = _tasks(*([5] * 10))
    batch = select_batch(tasks)
    total = sum(_eff_energy(t) for t in batch)
    assert total <= DAILY_ENERGY_BUDGET


def test_select_batch_max_two_e5():
    tasks = _tasks(*([5] * 10))
    batch = select_batch(tasks)
    e5 = [t for t in batch if _eff_energy(t) == 5]
    assert len(e5) <= 2


def test_select_batch_null_energy_counted_as_default():
    # Fill with one anchor + many null-energy tasks; budget should be respected
    tasks = _tasks(1, *([None] * 20))
    batch = select_batch(tasks)
    total = sum(_eff_energy(t) for t in batch)
    assert total <= DAILY_ENERGY_BUDGET


def test_select_batch_no_low_energy_available():
    # No tasks ≤ 2 — should still return a batch (no anchor requirement enforced)
    tasks = _tasks(3, 4, 5)
    batch = select_batch(tasks)
    assert len(batch) > 0


def test_select_batch_single_task():
    tasks = _tasks(3)
    batch = select_batch(tasks)
    assert len(batch) == 1
    assert batch[0] is tasks[0]


def test_select_batch_exactly_budget():
    # 2 tasks of energy 7 = 14 = budget; if energy=7 is out of range use 5+3+3+3=14
    tasks = _tasks(5, 3, 3, 3)
    batch = select_batch(tasks)
    total = sum(_eff_energy(t) for t in batch)
    assert total <= DAILY_ENERGY_BUDGET


# ── _run_with_conn ────────────────────────────────────────────────────────────

class DummyPrinter:
    def __init__(self):
        self.texts = []
        self.cuts = 0

    def text(self, s):
        self.texts.append(s)

    def cut(self):
        self.cuts += 1

    def close(self):
        pass


def test_run_with_conn_empty_backlog(db_conn):
    p = DummyPrinter()
    ok = _run_with_conn(db_conn, _printer=p)
    assert ok is True
    assert p.texts == []


def test_run_with_conn_prints_and_marks(db_conn):
    t = Task(title='Test task', energy_score=2, status='backlog')
    create_task(db_conn, t)
    db_conn.commit()

    p = DummyPrinter()
    ok = _run_with_conn(db_conn, _printer=p)
    assert ok is True
    assert len(p.texts) >= 1  # at least one slip printed

    printed = list_tasks_by_status(db_conn, 'printed')
    assert any(x.title == 'Test task' for x in printed)


def test_run_with_conn_multiple_tasks_stay_within_budget(db_conn):
    for i in range(10):
        create_task(db_conn, Task(title=f'task {i}', energy_score=3, status='backlog'))
    db_conn.commit()

    p = DummyPrinter()
    ok = _run_with_conn(db_conn, _printer=p)
    assert ok is True

    printed = list_tasks_by_status(db_conn, 'printed')
    total_energy = sum(_eff_energy(t) for t in printed)
    assert total_energy <= DAILY_ENERGY_BUDGET
    assert len(printed) <= MAX_SLIPS
