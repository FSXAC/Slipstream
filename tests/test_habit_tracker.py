"""Tests for agents/habit_tracker.py."""
from datetime import date, datetime

import pytest

from agents.habit_tracker import (
    days_left_in_window,
    get_pace,
    get_progress,
    get_window_start,
    is_quota_met,
    should_print_today,
)
from db.models import Habit
from db.queries import create_habit, log_completion


# ── Helpers ───────────────────────────────────────────────────────────────────

def _habit(**kwargs) -> Habit:
    defaults = dict(name="Meditate", prints_as="Meditate", quota=5, window="week")
    defaults.update(kwargs)
    return Habit(**defaults)


def _log(conn, habit: Habit, window_start: datetime, n: int = 1) -> None:
    for _ in range(n):
        log_completion(conn, habit.id, window_start=window_start)
    conn.commit()


# ── get_window_start ──────────────────────────────────────────────────────────

def test_window_start_weekly_on_monday():
    h = _habit(window='week')
    ws = get_window_start(h, date(2026, 6, 8))  # Monday
    assert ws == datetime(2026, 6, 8)


def test_window_start_weekly_midweek():
    h = _habit(window='week')
    ws = get_window_start(h, date(2026, 6, 10))  # Wednesday → Monday 8th
    assert ws == datetime(2026, 6, 8)


def test_window_start_weekly_sunday():
    h = _habit(window='week')
    ws = get_window_start(h, date(2026, 6, 14))  # Sunday → Monday 8th
    assert ws == datetime(2026, 6, 8)


def test_window_start_monthly():
    h = _habit(window='month')
    ws = get_window_start(h, date(2026, 6, 15))
    assert ws == datetime(2026, 6, 1)


def test_window_start_monthly_first_day():
    h = _habit(window='month')
    ws = get_window_start(h, date(2026, 6, 1))
    assert ws == datetime(2026, 6, 1)


# ── get_progress ──────────────────────────────────────────────────────────────

def test_get_progress_no_completions(db_conn):
    h = _habit(quota=5)
    create_habit(db_conn, h)
    db_conn.commit()

    done, quota = get_progress(db_conn, h, date(2026, 6, 10))
    assert done == 0
    assert quota == 5


def test_get_progress_with_completions(db_conn):
    h = _habit(quota=5, window='week')
    create_habit(db_conn, h)
    db_conn.commit()

    ws = get_window_start(h, date(2026, 6, 10))
    _log(db_conn, h, ws, 3)

    done, quota = get_progress(db_conn, h, date(2026, 6, 10))
    assert done == 3
    assert quota == 5


def test_get_progress_ignores_previous_window(db_conn):
    h = _habit(quota=5, window='week')
    create_habit(db_conn, h)
    db_conn.commit()

    # Log completions in the previous week
    prev_ws = datetime(2026, 6, 1)  # Monday of prior week
    _log(db_conn, h, prev_ws, 5)

    # Current week: no completions
    done, quota = get_progress(db_conn, h, date(2026, 6, 10))
    assert done == 0


# ── is_quota_met ──────────────────────────────────────────────────────────────

def test_is_quota_met_false_when_incomplete(db_conn):
    h = _habit(quota=5, window='week')
    create_habit(db_conn, h)
    db_conn.commit()

    ws = get_window_start(h, date(2026, 6, 10))
    _log(db_conn, h, ws, 3)

    assert is_quota_met(db_conn, h, date(2026, 6, 10)) is False


def test_is_quota_met_true_when_complete(db_conn):
    h = _habit(quota=3, window='week')
    create_habit(db_conn, h)
    db_conn.commit()

    ws = get_window_start(h, date(2026, 6, 10))
    _log(db_conn, h, ws, 3)

    assert is_quota_met(db_conn, h, date(2026, 6, 10)) is True


def test_is_quota_met_true_when_exceeded(db_conn):
    h = _habit(quota=3, window='week')
    create_habit(db_conn, h)
    db_conn.commit()

    ws = get_window_start(h, date(2026, 6, 10))
    _log(db_conn, h, ws, 5)

    assert is_quota_met(db_conn, h, date(2026, 6, 10)) is True


# ── get_pace ──────────────────────────────────────────────────────────────────

def test_get_pace_on_pace_wednesday(db_conn):
    # Wednesday (day 3 of 7) with 3/5 completions: 3/5 / 3/7 = 1.4 (above pace)
    h = _habit(quota=5, window='week')
    create_habit(db_conn, h)
    db_conn.commit()

    ws = get_window_start(h, date(2026, 6, 10))
    _log(db_conn, h, ws, 3)

    pace = get_pace(db_conn, h, date(2026, 6, 10))
    assert pace > 1.0


def test_get_pace_behind_pace(db_conn):
    # Wednesday with 0/5 completions: pace = 0.0
    h = _habit(quota=5, window='week')
    create_habit(db_conn, h)
    db_conn.commit()

    pace = get_pace(db_conn, h, date(2026, 6, 10))
    assert pace == 0.0


def test_get_pace_zero_quota_returns_zero(db_conn):
    h = _habit(quota=0, window='week')
    create_habit(db_conn, h)
    db_conn.commit()

    pace = get_pace(db_conn, h, date(2026, 6, 10))
    assert pace == 0.0


# ── days_left_in_window ───────────────────────────────────────────────────────

def test_days_left_weekly_monday():
    h = _habit(window='week')
    assert days_left_in_window(h, date(2026, 6, 8)) == 7  # Monday


def test_days_left_weekly_sunday():
    h = _habit(window='week')
    assert days_left_in_window(h, date(2026, 6, 14)) == 1  # Sunday


def test_days_left_monthly_first():
    h = _habit(window='month')
    assert days_left_in_window(h, date(2026, 6, 1)) == 30


def test_days_left_monthly_last():
    h = _habit(window='month')
    assert days_left_in_window(h, date(2026, 6, 30)) == 1


# ── should_print_today ────────────────────────────────────────────────────────

def test_should_print_quota_not_met(db_conn):
    h = _habit(quota=5, window='week')
    create_habit(db_conn, h)
    db_conn.commit()

    assert should_print_today(db_conn, h, date(2026, 6, 10)) is True


def test_should_not_print_quota_met(db_conn):
    h = _habit(quota=3, window='week')
    create_habit(db_conn, h)
    db_conn.commit()

    ws = get_window_start(h, date(2026, 6, 10))
    _log(db_conn, h, ws, 3)

    assert should_print_today(db_conn, h, date(2026, 6, 10)) is False


def test_should_not_print_on_rest_day(db_conn):
    h = _habit(quota=5, window='week', rest_days=['Wed'])
    create_habit(db_conn, h)
    db_conn.commit()

    # 2026-06-10 is Wednesday
    assert should_print_today(db_conn, h, date(2026, 6, 10)) is False


def test_should_print_on_preferred_day(db_conn):
    h = _habit(quota=5, window='week', preferred_days=['Wed', 'Fri'])
    create_habit(db_conn, h)
    db_conn.commit()

    assert should_print_today(db_conn, h, date(2026, 6, 10)) is True  # Wednesday


def test_should_not_print_off_preferred_day(db_conn):
    h = _habit(quota=5, window='week', preferred_days=['Fri'])
    create_habit(db_conn, h)
    db_conn.commit()

    # Wednesday is not a preferred day
    assert should_print_today(db_conn, h, date(2026, 6, 10)) is False


# ── pace-based spreading ──────────────────────────────────────────────────────

def test_should_not_print_when_on_pace(db_conn):
    # 2×/week, 1 done by Tuesday, check on Wednesday: pace=(1/2)/(3/7)=1.17 → skip
    h = _habit(quota=2, window='week')
    create_habit(db_conn, h)
    db_conn.commit()

    ws = get_window_start(h, date(2026, 6, 8))  # week starts Monday 8th
    _log(db_conn, h, ws, 1)

    # Wednesday (day 3): on pace → suppress
    assert should_print_today(db_conn, h, date(2026, 6, 10)) is False


def test_should_print_when_behind_pace(db_conn):
    # 2×/week, 0 done on Thursday: behind pace → must print
    h = _habit(quota=2, window='week')
    create_habit(db_conn, h)
    db_conn.commit()

    # Thursday (day 4): pace=0/(4/7)=0 → behind → print
    assert should_print_today(db_conn, h, date(2026, 6, 12)) is True  # Thursday


def test_pace_spreads_2x_week_naturally(db_conn):
    # Monday: done=0 → prints. Tuesday: done=1, pace≥1 → skips. Thursday: done=1, pace<1 → prints.
    h = _habit(quota=2, window='week')
    create_habit(db_conn, h)
    db_conn.commit()

    monday = date(2026, 6, 8)
    ws = get_window_start(h, monday)

    # Monday: behind → print
    assert should_print_today(db_conn, h, monday) is True

    # Log Monday's completion
    _log(db_conn, h, ws, 1)

    # Tuesday: on pace → skip
    assert should_print_today(db_conn, h, date(2026, 6, 9)) is False

    # Wednesday: still on pace with 1/2 done → skip
    assert should_print_today(db_conn, h, date(2026, 6, 10)) is False

    # Thursday (day 4): pace=(1/2)/(4/7)=0.875 → behind → print
    assert should_print_today(db_conn, h, date(2026, 6, 11)) is True


def test_preferred_days_override_pace(db_conn):
    # 2×/week with preferred days set; even if on pace, should still print on a preferred day
    h = _habit(quota=2, window='week', preferred_days=['Mon', 'Thu'])
    create_habit(db_conn, h)
    db_conn.commit()

    monday = date(2026, 6, 8)
    ws = get_window_start(h, monday)
    _log(db_conn, h, ws, 1)

    # Monday logged → pace high, but Thursday is preferred → still prints
    assert should_print_today(db_conn, h, date(2026, 6, 11)) is True  # Thursday


def test_pace_gate_does_not_apply_with_preferred_days_on_non_preferred_day(db_conn):
    # With preferred_days, non-preferred days are always skipped regardless of pace
    h = _habit(quota=2, window='week', preferred_days=['Mon', 'Thu'])
    create_habit(db_conn, h)
    db_conn.commit()

    # Wednesday is not preferred → False (preferred_days gate, not pace gate)
    assert should_print_today(db_conn, h, date(2026, 6, 10)) is False


def test_should_print_on_sunday_if_quota_at_risk(db_conn):
    # 2×/week, Sunday (day 7), only 1 done: behind pace → must print
    h = _habit(quota=2, window='week')
    create_habit(db_conn, h)
    db_conn.commit()

    ws = get_window_start(h, date(2026, 6, 14))  # Sunday → week starts Mon June 8
    _log(db_conn, h, ws, 1)

    # pace = (1/2) / (7/7) = 0.5 → behind → should print
    assert should_print_today(db_conn, h, date(2026, 6, 14)) is True
