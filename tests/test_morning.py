"""Tests for the live morning agent (agents/morning.py)."""
from datetime import date

import pytest

from agents.morning import (
    _build_chains,
    _build_maintenance_block,
    _build_standalone_habits,
    _defer_business_hours,
    _eff_energy,
    _render_task_slip,
    select_batch,
    _run_with_conn,
)
from config.settings import DAILY_ENERGY_BUDGET, DEFAULT_ENERGY_SCORE, MAX_SLIPS
from db.models import Habit, HabitStack, Task
from db.queries import create_habit, create_stack, create_task, list_tasks_by_status


# ── _defer_business_hours ─────────────────────────────────────────────────────

MONDAY = date(2026, 6, 1)    # weekday
SATURDAY = date(2026, 6, 6)  # weekend
SUNDAY = date(2026, 6, 7)    # weekend


def _biz_task(title='Call bank') -> Task:
    return Task(title=title, status='backlog', constraints={'type': 'business_hours', 'note': 'Mon–Fri 9am–5pm'})


def _plain_task(title='Buy groceries') -> Task:
    return Task(title=title, status='backlog')


def test_defer_biz_hours_weekday_keeps_all():
    tasks = [_biz_task(), _plain_task()]
    result = _defer_business_hours(tasks, MONDAY)
    assert len(result) == 2


def test_defer_biz_hours_saturday_removes_biz():
    tasks = [_biz_task(), _plain_task()]
    result = _defer_business_hours(tasks, SATURDAY)
    assert len(result) == 1
    assert result[0].title == 'Buy groceries'


def test_defer_biz_hours_sunday_removes_biz():
    tasks = [_biz_task(), _plain_task()]
    result = _defer_business_hours(tasks, SUNDAY)
    assert len(result) == 1


def test_defer_biz_hours_all_biz_on_weekend_returns_empty():
    tasks = [_biz_task('Call doctor'), _biz_task('Call bank')]
    result = _defer_business_hours(tasks, SATURDAY)
    assert result == []


def test_defer_biz_hours_no_constraints_always_kept():
    tasks = [_plain_task('Run'), _plain_task('Cook')]
    result = _defer_business_hours(tasks, SATURDAY)
    assert len(result) == 2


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


def test_run_with_conn_defers_biz_hours_on_weekend(db_conn):
    biz = Task(title='Call bank', energy_score=1, status='backlog',
               constraints={'type': 'business_hours', 'note': 'Mon–Fri 9am–5pm'})
    plain = Task(title='Buy groceries', energy_score=1, status='backlog')
    create_task(db_conn, biz)
    create_task(db_conn, plain)
    db_conn.commit()

    p = DummyPrinter()
    ok = _run_with_conn(db_conn, _printer=p, today=SATURDAY)
    assert ok is True

    printed = list_tasks_by_status(db_conn, 'printed')
    titles = {t.title for t in printed}
    assert 'Call bank' not in titles
    assert 'Buy groceries' in titles


# ── _render_task_slip subtask rendering ───────────────────────────────────────

def test_render_task_slip_subtask_with_parent(db_conn):
    """Subtask with existing parent renders as a SUBTASK slip (contains 're:' line)."""
    parent = Task(title='Clean the apartment', status='cancelled')
    create_task(db_conn, parent)
    db_conn.commit()

    child = Task(title='Vacuum living room', status='backlog', parent_id=parent.id)
    create_task(db_conn, child)
    db_conn.commit()

    slip = _render_task_slip(child, db_conn, MONDAY)
    assert 're: Clean the apartment' in slip or 'Clean the apartment' in slip
    assert 'SUBTASK' in slip


def test_render_task_slip_subtask_missing_parent_falls_back(db_conn):
    """Subtask with a non-existent parent_id falls back to a plain TASK slip."""
    # Don't insert into DB — parent_id doesn't exist, get_task returns None
    child = Task(title='Vacuum living room', status='backlog', parent_id='nonexistent-id')

    slip = _render_task_slip(child, db_conn, MONDAY)
    assert 'TASK' in slip
    assert 'SUBTASK' not in slip


def test_render_task_slip_no_parent_renders_oneoff(db_conn):
    """Task with no parent renders as a plain TASK slip."""
    task = Task(title='Buy milk', status='backlog')
    create_task(db_conn, task)
    db_conn.commit()

    slip = _render_task_slip(task, db_conn, MONDAY)
    assert 'TASK' in slip
    assert 'SUBTASK' not in slip


# ── Phase 6: habit stages ────────────────────────────────────────────────────

def _make_habit(name: str, stage: str = 'developing', quota: int = 5) -> Habit:
    return Habit(name=name, prints_as=name, quota=quota, window='week', stage=stage)


def test_build_standalone_habits_skips_maintaining(db_conn):
    """Maintaining habits must not appear in standalone habit slips."""
    h = _make_habit('Yoga', stage='maintaining')
    create_habit(db_conn, h)
    db_conn.commit()

    slips = _build_standalone_habits(db_conn, MONDAY, covered=set())
    assert slips == []


def test_build_standalone_habits_includes_developing(db_conn):
    """Developing habits with unmet quota appear in standalone slips with +1 energy bonus."""
    h = _make_habit('Yoga', stage='developing', quota=5)
    create_habit(db_conn, h)
    db_conn.commit()

    slips = _build_standalone_habits(db_conn, MONDAY, covered=set())
    assert len(slips) == 1
    assert slips[0][2] == min(h.energy_score + 1, 5)  # developing adds +1


def test_build_maintenance_block_single_slip_energy_one(db_conn):
    """All maintaining habits collapse into one block slip with energy=1."""
    h1 = _make_habit('Yoga', stage='maintaining')
    h2 = _make_habit('Meditate', stage='maintaining')
    create_habit(db_conn, h1)
    create_habit(db_conn, h2)
    db_conn.commit()

    slips = _build_maintenance_block(db_conn, MONDAY, covered=set(), maintaining_stacks=[])
    assert len(slips) == 1
    slip_text, _, energy = slips[0]
    assert energy == 1
    assert 'MAINTAIN' in slip_text


def test_build_maintenance_block_empty_without_maintaining(db_conn):
    """No maintenance block when there are no maintaining habits."""
    h = _make_habit('Yoga', stage='developing')
    create_habit(db_conn, h)
    db_conn.commit()

    slips = _build_maintenance_block(db_conn, MONDAY, covered=set(), maintaining_stacks=[])
    assert slips == []


def test_build_chains_all_maintaining_stack_goes_to_maintaining(db_conn):
    """An all-maintaining stack goes into maintaining_stacks, not chain_slips."""
    h1 = _make_habit('Meditate', stage='maintaining')
    h2 = _make_habit('Journal', stage='maintaining')
    create_habit(db_conn, h1)
    create_habit(db_conn, h2)
    stack = HabitStack(anchor_type='habit', anchor_id=h1.id, steps=[h1.id, h2.id])
    create_stack(db_conn, stack)
    db_conn.commit()

    chain_slips, covered, maintaining_stacks = _build_chains(db_conn, MONDAY)
    assert chain_slips == []
    assert len(maintaining_stacks) == 1
    stack_habits = maintaining_stacks[0][1]
    assert {h.id for h in stack_habits} == {h1.id, h2.id}


def test_build_chains_mixed_stack_is_chain(db_conn):
    """A stack with at least one developing habit produces a chain slip."""
    h1 = _make_habit('Meditate', stage='developing', quota=1)
    h2 = _make_habit('Journal', stage='maintaining', quota=1)
    create_habit(db_conn, h1)
    create_habit(db_conn, h2)
    stack = HabitStack(anchor_type='habit', anchor_id=h1.id, steps=[h1.id, h2.id])
    create_stack(db_conn, stack)
    db_conn.commit()

    chain_slips, covered, maintaining_stacks = _build_chains(db_conn, MONDAY)
    assert maintaining_stacks == []
    assert len(chain_slips) == 1


# ── anchor picks highest-priority low-energy task ─────────────────────────────

def test_select_batch_anchor_picks_highest_priority():
    """Anchor should be the highest-priority E≤2 task, not an arbitrary min-energy one."""
    low_prio = Task(title='low', energy_score=1, status='backlog', priority_score=0.0)
    high_prio = Task(title='high', energy_score=2, status='backlog', priority_score=9.0)
    filler = Task(title='filler', energy_score=4, status='backlog', priority_score=1.0)
    batch = select_batch([low_prio, high_prio, filler])
    assert batch[0].title == 'high'


def test_select_batch_anchor_still_low_energy():
    """Anchor is always E≤2 regardless of priority fix."""
    tasks = [
        Task(title='heavy', energy_score=5, status='backlog', priority_score=10.0),
        Task(title='easy', energy_score=1, status='backlog', priority_score=1.0),
    ]
    batch = select_batch(tasks)
    assert _eff_energy(batch[0]) <= 2


# ── due-today force-insert ────────────────────────────────────────────────────

def test_run_with_conn_due_today_force_inserted(db_conn):
    """Due-today task with low priority is printed even when budget is tight."""
    from datetime import datetime
    today = MONDAY

    # Due-today task: low priority — would be last pick in normal selection
    due_t = Task(
        title='Due today',
        energy_score=3,
        status='backlog',
        priority_score=0.0,
        due_date=datetime.combine(today, datetime.min.time()),
    )
    # High-priority fillers that exhaust the budget (7 × E=3 = 21 > 20)
    fillers = [
        Task(title=f'filler {i}', energy_score=3, status='backlog', priority_score=10.0)
        for i in range(7)
    ]
    create_task(db_conn, due_t)
    for t in fillers:
        create_task(db_conn, t)
    db_conn.commit()

    p = DummyPrinter()
    ok = _run_with_conn(db_conn, _printer=p, today=today)
    assert ok is True

    printed = list_tasks_by_status(db_conn, 'printed')
    assert any(t.title == 'Due today' for t in printed)


def test_run_with_conn_due_today_not_in_overflow(db_conn):
    """Force-inserted due-today tasks must not appear in the overflow notification."""
    from datetime import datetime
    from unittest.mock import patch

    today = MONDAY
    due_t = Task(
        title='Must do today',
        energy_score=2,
        status='backlog',
        priority_score=7.0,
        due_date=datetime.combine(today, datetime.min.time()),
    )
    create_task(db_conn, due_t)
    db_conn.commit()

    overflow_seen = []
    with patch('agents.morning._notify_overflow', side_effect=overflow_seen.append):
        _run_with_conn(db_conn, _printer=DummyPrinter(), today=today)

    # Either no overflow notification, or due-today task not in it
    for call_tasks in overflow_seen:
        assert not any(t.title == 'Must do today' for t in call_tasks)


# ── carry-over summary slip ───────────────────────────────────────────────────

from config.settings import CARRYOVER_ESCALATE_THRESHOLD
from db.queries import get_printed_today, get_task


def test_carryover_goes_on_summary_not_full_slip(db_conn):
    """A carried-over task is listed on a CARRY-OVER summary slip, not reprinted full."""
    t = Task(title='Do laundry', energy_score=2, status='backlog', carryover_count=1)
    create_task(db_conn, t)
    db_conn.commit()

    p = DummyPrinter()
    ok = _run_with_conn(db_conn, _printer=p, today=MONDAY)
    assert ok is True

    out = '\n'.join(p.texts)
    assert 'CARRY-OVER' in out
    assert 'Do laundry' in out
    # Not reprinted as its own full TASK slip
    assert not any(slip.startswith('-- TASK') and 'Do laundry' in slip for slip in p.texts)


def test_carryover_marked_printed_for_evening_keyboard(db_conn):
    """Summary-slip tasks must still be marked printed so evening check-in sees them."""
    t = Task(title='Do laundry', energy_score=2, status='backlog', carryover_count=1)
    create_task(db_conn, t)
    db_conn.commit()

    _run_with_conn(db_conn, _printer=DummyPrinter(), today=MONDAY)

    printed = get_printed_today(db_conn)
    assert any(x.title == 'Do laundry' for x in printed)


def test_carryover_excluded_from_budget(db_conn):
    """Carry-overs on the summary don't consume the energy budget meant for fresh tasks."""
    # One carry-over plus enough fresh E=3 tasks to fill the whole budget.
    create_task(db_conn, Task(title='carried', energy_score=5, status='backlog', carryover_count=1))
    for i in range(10):
        create_task(db_conn, Task(title=f'fresh {i}', energy_score=3, status='backlog'))
    db_conn.commit()

    p = DummyPrinter()
    _run_with_conn(db_conn, _printer=p, today=MONDAY)

    printed = get_printed_today(db_conn)
    fresh_printed = [t for t in printed if t.title.startswith('fresh')]
    fresh_energy = sum(_eff_energy(t) for t in fresh_printed)
    # Fresh selection uses the full budget; the carry-over's E=5 didn't eat into it.
    # If it had, only 20-5=15 pts would remain → at most 5 fresh tasks (15 pts).
    assert fresh_energy <= DAILY_ENERGY_BUDGET
    assert fresh_energy > DAILY_ENERGY_BUDGET - 5
    # And the carry-over itself was still printed (on the summary slip).
    assert any(t.title == 'carried' for t in printed)


def test_escalated_carryover_gets_full_slip(db_conn):
    """A carry-over at/over the escalation threshold prints a full CARRY slip, not summary."""
    t = Task(
        title='Avoided task',
        energy_score=2,
        status='backlog',
        carryover_count=CARRYOVER_ESCALATE_THRESHOLD,
    )
    create_task(db_conn, t)
    db_conn.commit()

    p = DummyPrinter()
    _run_with_conn(db_conn, _printer=p, today=MONDAY)

    # render_carryover labels the slip 'CARRY(n)' and uses the '[<]' marker.
    assert any('CARRY(' in slip and 'Avoided task' in slip for slip in p.texts)
    # Not on a CARRY-OVER summary slip
    assert not any(slip.startswith('-- CARRY-OVER') for slip in p.texts)


def test_summary_only_batch_prints(db_conn):
    """A batch with only carry-overs (no fresh tasks/habits) still prints the summary."""
    create_task(db_conn, Task(title='Lingering A', status='backlog', carryover_count=1))
    create_task(db_conn, Task(title='Lingering B', status='backlog', carryover_count=2))
    db_conn.commit()

    p = DummyPrinter()
    ok = _run_with_conn(db_conn, _printer=p, today=MONDAY)
    assert ok is True

    out = '\n'.join(p.texts)
    assert 'CARRY-OVER' in out
    assert 'Lingering A' in out and 'Lingering B' in out


def test_due_carryover_full_slip_not_summary(db_conn):
    """A due/overdue carry-over keeps its prominent full slip and is not double-listed."""
    from datetime import datetime
    t = Task(
        title='Overdue carry',
        energy_score=2,
        status='backlog',
        carryover_count=1,
        due_date=datetime.combine(MONDAY, datetime.min.time()),
    )
    create_task(db_conn, t)
    db_conn.commit()

    p = DummyPrinter()
    _run_with_conn(db_conn, _printer=p, today=MONDAY)

    # Printed as a full TASK slip (due-today path), not on the summary.
    assert any(slip.startswith('-- TASK') and 'Overdue carry' in slip for slip in p.texts)
    assert not any(slip.startswith('-- CARRY-OVER') for slip in p.texts)
