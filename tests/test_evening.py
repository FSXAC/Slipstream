"""Tests for agents/evening.py — keyboard builder, timeout, run_send."""
from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytest

from agents.evening import (
    _build_habit_keyboard,
    _build_keyboard,
    _check_window_promotions,
    _get_checkin_habits,
    _run_timeout_with_conn,
    run_send,
)
from agents.habit_tracker import get_window_start
from config.settings import HABIT_PROMOTION_THRESHOLD
from db.models import Habit, Task
from db.queries import create_habit, create_task, get_task, list_tasks_by_status, log_completion

MONDAY = date(2026, 6, 1)


# ── _build_keyboard ───────────────────────────────────────────────────────────

def _make_tasks(*titles) -> list[Task]:
    return [Task(title=t, status='printed') for t in titles]


def test_build_keyboard_empty_tasks():
    kb = _build_keyboard([])
    assert len(kb.inline_keyboard) == 1
    assert kb.inline_keyboard[0][0].callback_data == 'done_all'


def test_build_keyboard_has_one_row_per_task_plus_done_all():
    kb = _build_keyboard(_make_tasks('a', 'b', 'c'))
    assert len(kb.inline_keyboard) == 4  # 3 tasks + done_all


def test_build_keyboard_carry_callback_data():
    task = Task(title='Buy milk', status='printed')
    kb = _build_keyboard([task])
    assert kb.inline_keyboard[0][0].callback_data == f'carry:{task.id}'


def test_build_keyboard_done_all_is_last_row():
    kb = _build_keyboard(_make_tasks('x', 'y'))
    assert kb.inline_keyboard[-1][0].callback_data == 'done_all'


def test_build_keyboard_long_title_truncated():
    long_title = 'A' * 50
    kb = _build_keyboard([Task(title=long_title, status='printed')])
    label = kb.inline_keyboard[0][0].text
    assert len(label) <= 36  # '↩ ' + up to 34 chars max with ellipsis


# ── _run_timeout_with_conn ────────────────────────────────────────────────────

def _insert_printed(conn, title: str) -> Task:
    t = Task(title=title, status='printed', last_printed=datetime.now())
    create_task(conn, t)
    conn.execute(
        "UPDATE tasks SET status='printed', last_printed=? WHERE id=?",
        (datetime.now().isoformat(), t.id),
    )
    conn.commit()
    return t


def test_run_timeout_marks_printed_as_done(db_conn):
    _insert_printed(db_conn, 'Task A')
    _insert_printed(db_conn, 'Task B')

    count = _run_timeout_with_conn(db_conn)
    db_conn.commit()

    assert count == 2
    done = list_tasks_by_status(db_conn, 'done')
    assert len(done) == 2


def test_run_timeout_empty_db_returns_zero(db_conn):
    count = _run_timeout_with_conn(db_conn)
    assert count == 0


def test_run_timeout_only_clears_printed_today(db_conn):
    # A task printed yesterday should not be cleared
    old_task = Task(title='Old task', status='printed')
    create_task(db_conn, old_task)
    db_conn.execute(
        "UPDATE tasks SET status='printed', last_printed='2000-01-01T00:00:00' WHERE id=?",
        (old_task.id,),
    )
    _insert_printed(db_conn, 'Today task')
    db_conn.commit()

    count = _run_timeout_with_conn(db_conn)
    assert count == 1


# ── nightly re-scoring ────────────────────────────────────────────────────────

def test_run_timeout_rescores_backlog(db_conn):
    backlog_task = Task(title='Buy milk', status='backlog', carryover_count=2)
    create_task(db_conn, backlog_task)
    db_conn.commit()

    _run_timeout_with_conn(db_conn)
    db_conn.commit()

    refreshed = get_task(db_conn, backlog_task.id)
    assert refreshed.priority_score is not None
    assert refreshed.priority_score == pytest.approx(2.0)  # 2 carryovers × 1.0


def test_run_timeout_urgent_prefix_scored(db_conn):
    t = Task(title='urgent: submit form', status='backlog', carryover_count=0)
    create_task(db_conn, t)
    db_conn.commit()

    _run_timeout_with_conn(db_conn)
    db_conn.commit()

    refreshed = get_task(db_conn, t.id)
    assert refreshed.priority_score >= 10.0


def test_run_timeout_rescoring_does_not_affect_non_backlog(db_conn):
    done_task = Task(title='Finished task', status='done', carryover_count=0)
    create_task(db_conn, done_task)
    db_conn.commit()

    _run_timeout_with_conn(db_conn)
    db_conn.commit()

    refreshed = get_task(db_conn, done_task.id)
    assert refreshed.priority_score is None


# ── run_send ──────────────────────────────────────────────────────────────────

def test_run_send_no_tasks_does_not_call_sender(db_conn):
    calls = []
    run_send(_sender=calls.append, _conn=db_conn)
    assert calls == []


def test_run_send_calls_sender_with_printed_tasks(db_conn):
    _insert_printed(db_conn, 'Alpha')
    _insert_printed(db_conn, 'Beta')

    received = []
    run_send(_sender=received.append, _conn=db_conn)

    assert len(received) == 1  # sender called once with the task list
    tasks = received[0]
    assert len(tasks) == 2
    assert {t.title for t in tasks} == {'Alpha', 'Beta'}


def test_run_send_surfaces_stale_tasks(db_conn):
    stale = Task(title='Old backlog task', status='backlog',
                 created_at=datetime.now() - timedelta(days=20))
    create_task(db_conn, stale)
    db_conn.commit()

    received_stale = []
    run_send(_stale_sender=received_stale.append, _conn=db_conn)

    assert len(received_stale) == 1
    stale_list = received_stale[0]
    assert len(stale_list) == 1
    assert stale_list[0].title == 'Old backlog task'


def test_run_send_does_not_surface_fresh_tasks_as_stale(db_conn):
    fresh = Task(title='Fresh task', status='backlog')
    create_task(db_conn, fresh)
    db_conn.commit()

    received_stale = []
    run_send(_stale_sender=received_stale.append, _conn=db_conn)

    assert received_stale == []


def test_run_send_printed_tasks_excluded_from_stale(db_conn):
    # last_printed IS NOT NULL → not returned by get_stale_tasks
    _insert_printed(db_conn, 'Recent printed task')

    received_stale = []
    run_send(_sender=lambda _: None, _stale_sender=received_stale.append, _conn=db_conn)

    assert received_stale == []


# ── habit check-in keyboard ───────────────────────────────────────────────────

def _make_habit(name='Meditate', quota=5) -> Habit:
    return Habit(
        name=name, prints_as=name, quota=quota, window='week',
        preferred_days=[], rest_days=[], nudge_threshold=0.5,
        show_progress=True, notes='', active=True,
    )


def test_build_habit_keyboard_optimistic_has_missed_buttons():
    habits = [_make_habit('Run'), _make_habit('Read')]
    kb = _build_habit_keyboard(habits, 'optimistic')
    all_data = [btn.callback_data for row in kb.inline_keyboard for btn in row]
    assert any(d.startswith('habit_missed:') for d in all_data)
    assert 'habit_alldone' in all_data
    assert not any(d.startswith('habit_done:') for d in all_data)


def test_build_habit_keyboard_pessimistic_has_done_buttons():
    habits = [_make_habit('Run')]
    kb = _build_habit_keyboard(habits, 'pessimistic')
    all_data = [btn.callback_data for row in kb.inline_keyboard for btn in row]
    assert any(d.startswith('habit_done:') for d in all_data)
    assert 'habit_nonedone' in all_data
    assert not any(d.startswith('habit_missed:') for d in all_data)


def test_build_habit_keyboard_long_name_truncated():
    habit = _make_habit('A' * 50)
    kb = _build_habit_keyboard([habit], 'optimistic')
    label = kb.inline_keyboard[0][0].text
    assert len(label) <= 42  # '✗ Missed: ' (10) + 30 chars + '…'


# ── _get_checkin_habits ───────────────────────────────────────────────────────

def test_get_checkin_habits_returns_behind_pace_habit(db_conn):
    habit = _make_habit('Meditate', quota=5)
    create_habit(db_conn, habit)
    db_conn.commit()

    result = _get_checkin_habits(db_conn, MONDAY)
    assert any(h.id == habit.id for h in result)


def test_get_checkin_habits_excludes_quota_met_habit(db_conn):
    habit = _make_habit('Quick', quota=1)
    create_habit(db_conn, habit)
    db_conn.commit()
    # Log one completion (meets quota=1)
    ws = get_window_start(habit, MONDAY)
    log_completion(db_conn, habit.id, window_start=ws)
    db_conn.commit()

    result = _get_checkin_habits(db_conn, MONDAY)
    assert not any(h.id == habit.id for h in result)


def test_get_checkin_habits_empty_when_no_habits(db_conn):
    result = _get_checkin_habits(db_conn, MONDAY)
    assert result == []


# ── run_send with habit check-in ──────────────────────────────────────────────

def test_run_send_pessimistic_does_not_auto_log(db_conn):
    habit = _make_habit('Yoga', quota=3)
    create_habit(db_conn, habit)
    db_conn.commit()

    with patch('agents.evening.HABIT_COMPLETION_MODE', 'pessimistic'):
        run_send(_habit_sender=lambda h, m: None, _nudge_sender=lambda _: None, _conn=db_conn, _today=MONDAY)

    count = db_conn.execute(
        "SELECT COUNT(*) FROM habit_completions WHERE habit_id = ?", (habit.id,)
    ).fetchone()[0]
    assert count == 0


def test_run_send_optimistic_auto_logs_completion(db_conn):
    habit = _make_habit('Yoga', quota=3)
    create_habit(db_conn, habit)
    db_conn.commit()

    with patch('agents.evening.HABIT_COMPLETION_MODE', 'optimistic'):
        run_send(_habit_sender=lambda h, m: None, _conn=db_conn, _today=MONDAY)

    count = db_conn.execute(
        "SELECT COUNT(*) FROM habit_completions WHERE habit_id = ?", (habit.id,)
    ).fetchone()[0]
    assert count == 1


def test_run_send_optimistic_does_not_double_log(db_conn):
    habit = _make_habit('Yoga', quota=5)
    create_habit(db_conn, habit)
    db_conn.commit()

    with patch('agents.evening.HABIT_COMPLETION_MODE', 'optimistic'):
        run_send(_habit_sender=lambda h, m: None, _conn=db_conn, _today=MONDAY)
        run_send(_habit_sender=lambda h, m: None, _conn=db_conn, _today=MONDAY)

    count = db_conn.execute(
        "SELECT COUNT(*) FROM habit_completions WHERE habit_id = ?", (habit.id,)
    ).fetchone()[0]
    assert count == 1


def test_run_send_habit_sender_receives_habits_and_mode(db_conn):
    habit = _make_habit('Run', quota=3)
    create_habit(db_conn, habit)
    db_conn.commit()

    received = []
    with patch('agents.evening.HABIT_COMPLETION_MODE', 'pessimistic'):
        run_send(_habit_sender=lambda h, m: received.append((h, m)), _nudge_sender=lambda _: None, _conn=db_conn, _today=MONDAY)

    assert len(received) == 1
    habits_sent, mode_sent = received[0]
    assert mode_sent == 'pessimistic'
    assert any(h.id == habit.id for h in habits_sent)


def test_run_send_defers_habit_checkin_when_tasks_present(db_conn, tmp_path):
    _insert_printed(db_conn, 'Task A')
    habit = _make_habit('Yoga', quota=3)
    create_habit(db_conn, habit)
    db_conn.commit()

    received = []
    state_file = tmp_path / 'checkin.json'
    with patch('agents.evening.HABIT_COMPLETION_MODE', 'pessimistic'):
        with patch('agents.evening._HABIT_CHECKIN_FILE', state_file):
            run_send(
                _sender=lambda _: None,
                _habit_sender=lambda h, m: received.append((h, m)),
                _nudge_sender=lambda _: None,
                _conn=db_conn,
                _today=MONDAY,
            )

    assert received == [], '_habit_sender must not fire when carry-over is pending'
    assert state_file.exists(), 'state file must be written for deferred send'


def test_run_send_nudge_computed_after_optimistic_logging(db_conn):
    habit = _make_habit('Swim', quota=5)
    create_habit(db_conn, habit)
    db_conn.commit()

    nudges = []
    with patch('agents.evening.HABIT_COMPLETION_MODE', 'optimistic'):
        run_send(
            _habit_sender=lambda h, m: None,
            _nudge_sender=nudges.append,
            _conn=db_conn,
            _today=MONDAY,
        )

    # Habit was just auto-logged; nudge should NOT fire for it on Monday (start of window)
    assert nudges == [], 'nudge must not fire for a habit just auto-logged at window start'


# ── _check_window_promotions ──────────────────────────────────────────────────

SUNDAY_JUN7 = date(2026, 6, 7)    # Sunday — weekly window boundary
WED_JUN3 = date(2026, 6, 3)       # Wednesday — not a boundary
JUN_30 = date(2026, 6, 30)        # Last day of June — monthly window boundary (Tuesday)


def _weekly_habit(name='Run', quota=2, consecutive_windows=0) -> Habit:
    return Habit(name=name, prints_as=name, quota=quota, window='week',
                 consecutive_windows=consecutive_windows)


def _monthly_habit(name='Read', quota=5, consecutive_windows=0) -> Habit:
    return Habit(name=name, prints_as=name, quota=quota, window='month',
                 consecutive_windows=consecutive_windows)


def _meet_quota(conn, habit: Habit, today: date) -> None:
    ws = get_window_start(habit, today)
    for _ in range(habit.quota):
        log_completion(conn, habit.id, window_start=ws)


def test_window_promotions_no_op_on_non_boundary_day(db_conn):
    h = _weekly_habit(quota=2, consecutive_windows=0)
    create_habit(db_conn, h)
    _meet_quota(db_conn, h, WED_JUN3)
    db_conn.commit()

    promoted = _check_window_promotions(db_conn, WED_JUN3)

    assert promoted == []
    row = db_conn.execute("SELECT consecutive_windows FROM habits WHERE id=?", (h.id,)).fetchone()
    assert row['consecutive_windows'] == 0


def test_window_promotions_increments_streak_on_quota_met(db_conn):
    h = _weekly_habit(quota=2, consecutive_windows=0)
    create_habit(db_conn, h)
    _meet_quota(db_conn, h, SUNDAY_JUN7)
    db_conn.commit()

    promoted = _check_window_promotions(db_conn, SUNDAY_JUN7)

    assert promoted == []  # below threshold, no promotion
    row = db_conn.execute("SELECT consecutive_windows FROM habits WHERE id=?", (h.id,)).fetchone()
    assert row['consecutive_windows'] == 1


def test_window_promotions_resets_streak_on_quota_missed(db_conn):
    h = _weekly_habit(quota=2, consecutive_windows=3)
    create_habit(db_conn, h)
    ws = get_window_start(h, SUNDAY_JUN7)
    log_completion(db_conn, h.id, window_start=ws)  # only 1 of 2 required
    db_conn.commit()

    _check_window_promotions(db_conn, SUNDAY_JUN7)

    row = db_conn.execute("SELECT consecutive_windows FROM habits WHERE id=?", (h.id,)).fetchone()
    assert row['consecutive_windows'] == 0


def test_window_promotions_auto_promotes_at_threshold(db_conn):
    h = _weekly_habit(quota=2, consecutive_windows=HABIT_PROMOTION_THRESHOLD - 1)
    create_habit(db_conn, h)
    _meet_quota(db_conn, h, SUNDAY_JUN7)
    db_conn.commit()

    promoted = _check_window_promotions(db_conn, SUNDAY_JUN7)

    assert h.name in promoted
    row = db_conn.execute("SELECT stage, consecutive_windows FROM habits WHERE id=?", (h.id,)).fetchone()
    assert row['stage'] == 'maintaining'
    assert row['consecutive_windows'] == 0  # reset after promotion


def test_window_promotions_monthly_habit_triggered_on_month_end(db_conn):
    h = _monthly_habit(quota=5, consecutive_windows=0)
    create_habit(db_conn, h)
    _meet_quota(db_conn, h, JUN_30)
    db_conn.commit()

    promoted = _check_window_promotions(db_conn, JUN_30)

    assert promoted == []
    row = db_conn.execute("SELECT consecutive_windows FROM habits WHERE id=?", (h.id,)).fetchone()
    assert row['consecutive_windows'] == 1


def test_window_promotions_weekly_habit_skipped_on_non_sunday_month_end(db_conn):
    """Monthly boundary (JUN_30 = Tuesday) does not trigger weekly habits."""
    h = _weekly_habit(quota=2, consecutive_windows=0)
    create_habit(db_conn, h)
    _meet_quota(db_conn, h, JUN_30)
    db_conn.commit()

    _check_window_promotions(db_conn, JUN_30)

    row = db_conn.execute("SELECT consecutive_windows FROM habits WHERE id=?", (h.id,)).fetchone()
    assert row['consecutive_windows'] == 0  # unchanged — not a Sunday
