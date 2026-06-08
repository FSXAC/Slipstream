"""Habit quota tracking: window boundaries, progress, pace, print eligibility.

All functions are pure or read-only against the DB — no writes here.
The bot handler (habits.py) owns all write operations.
"""
from __future__ import annotations

import calendar
import sqlite3
from datetime import date, datetime, timedelta
from typing import Optional

from db.models import Habit
from db.queries import count_completions_in_window


def get_window_start(habit: Habit, today: date) -> datetime:
    """Monday 00:00 for weekly habits; 1st of month 00:00 for monthly."""
    if habit.window == 'week':
        monday = today - timedelta(days=today.weekday())
        return datetime(monday.year, monday.month, monday.day)
    else:  # month
        return datetime(today.year, today.month, 1)


def get_progress(
    conn: sqlite3.Connection,
    habit: Habit,
    today: Optional[date] = None,
) -> tuple[int, int]:
    """(completions_this_window, quota)."""
    _today = today or date.today()
    ws = get_window_start(habit, _today)
    done = count_completions_in_window(conn, habit.id, ws)
    return done, habit.quota


def is_quota_met(
    conn: sqlite3.Connection,
    habit: Habit,
    today: Optional[date] = None,
) -> bool:
    done, quota = get_progress(conn, habit, today)
    return done >= quota


def get_pace(
    conn: sqlite3.Connection,
    habit: Habit,
    today: Optional[date] = None,
) -> float:
    """fraction_complete / fraction_elapsed. 1.0 = on pace, <1.0 = behind.

    Returns 0.0 if no completions yet. Returns inf if window just started
    (elapsed fraction is 0), meaning we can't tell yet.
    """
    _today = today or date.today()
    done, quota = get_progress(conn, habit, _today)

    if habit.window == 'week':
        total_days = 7
        elapsed = _today.weekday() + 1  # Mon=1, Sun=7
    else:  # month
        total_days = calendar.monthrange(_today.year, _today.month)[1]
        elapsed = _today.day

    fraction_elapsed = elapsed / total_days
    if fraction_elapsed == 0:
        return float('inf')

    fraction_complete = done / quota if quota > 0 else 0.0
    return fraction_complete / fraction_elapsed


def days_left_in_window(habit: Habit, today: date) -> int:
    """Remaining days in the current quota window, inclusive of today."""
    if habit.window == 'week':
        return 7 - today.weekday()  # Mon=6d, Sun=1d
    else:  # month
        last = calendar.monthrange(today.year, today.month)[1]
        return last - today.day + 1


def should_print_today(
    conn: sqlite3.Connection,
    habit: Habit,
    today: Optional[date] = None,
) -> bool:
    """True if this habit should appear in today's morning batch."""
    _today = today or date.today()

    if is_quota_met(conn, habit, _today):
        return False

    day_abbrs = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
    today_abbr = day_abbrs[_today.weekday()]

    if habit.rest_days and today_abbr in habit.rest_days:
        return False

    if habit.preferred_days:
        return today_abbr in habit.preferred_days

    # No explicit schedule: suppress when on or ahead of pace so quota
    # is spread across the week rather than front-loaded.
    if get_pace(conn, habit, _today) >= 1.0:
        return False

    return True
