"""Tests for agents/scorer.py — score_priority."""
from datetime import date, datetime, timedelta

import pytest

from agents.scorer import score_priority
from db.models import Task


TODAY = date(2026, 6, 7)


def _task(**kwargs) -> Task:
    defaults = dict(title="Some task", status="backlog")
    defaults.update(kwargs)
    return Task(**defaults)


# ── urgent prefix ─────────────────────────────────────────────────────────────

def test_urgent_prefix_adds_large_bonus():
    t = _task(title="urgent: call doctor")
    score = score_priority(t, today=TODAY)
    assert score >= 10.0


def test_urgent_prefix_case_insensitive():
    t = _task(title="URGENT: submit report")
    score = score_priority(t, today=TODAY)
    assert score >= 10.0


def test_no_prefix_no_bonus():
    t = _task(title="Buy milk")
    score = score_priority(t, today=TODAY)
    assert score < 10.0


# ── due date proximity ────────────────────────────────────────────────────────

def test_due_today_score():
    t = _task(due_date=datetime.combine(TODAY, datetime.min.time()))
    score = score_priority(t, today=TODAY)
    assert score == pytest.approx(7.0)


def test_due_today_higher_than_tomorrow():
    due_today = _task(due_date=datetime.combine(TODAY, datetime.min.time()))
    due_tmrw = _task(due_date=datetime.combine(TODAY + timedelta(days=1), datetime.min.time()))
    assert score_priority(due_today, today=TODAY) > score_priority(due_tmrw, today=TODAY)


def test_overdue_score():
    t = _task(due_date=datetime.combine(TODAY - timedelta(days=2), datetime.min.time()))
    score = score_priority(t, today=TODAY)
    assert score == pytest.approx(7.0)


def test_due_tomorrow_high_score():
    t = _task(due_date=datetime.combine(TODAY + timedelta(days=1), datetime.min.time()))
    score = score_priority(t, today=TODAY)
    assert score == pytest.approx(5.0)


def test_due_in_three_days():
    t = _task(due_date=datetime.combine(TODAY + timedelta(days=3), datetime.min.time()))
    score = score_priority(t, today=TODAY)
    assert 3.0 <= score < 5.0


def test_due_in_seven_days():
    t = _task(due_date=datetime.combine(TODAY + timedelta(days=7), datetime.min.time()))
    score = score_priority(t, today=TODAY)
    assert 1.5 <= score < 3.0


def test_due_in_fourteen_days():
    t = _task(due_date=datetime.combine(TODAY + timedelta(days=14), datetime.min.time()))
    score = score_priority(t, today=TODAY)
    assert 0.5 <= score < 1.5


def test_no_due_date_no_date_bonus():
    t = _task(due_date=None)
    score = score_priority(t, today=TODAY)
    assert score == 0.0


# ── carryover count ───────────────────────────────────────────────────────────

def test_carryover_adds_score():
    t = _task(carryover_count=3)
    score = score_priority(t, today=TODAY)
    assert score == pytest.approx(3.0)


def test_zero_carryover_no_bonus():
    t = _task(carryover_count=0)
    score = score_priority(t, today=TODAY)
    assert score == 0.0


# ── ordering guarantees ───────────────────────────────────────────────────────

def test_due_tomorrow_outranks_no_due_date():
    due_soon = _task(title="Pay bill", due_date=datetime.combine(TODAY + timedelta(days=1), datetime.min.time()))
    no_due = _task(title="Clean kitchen")
    assert score_priority(due_soon, today=TODAY) > score_priority(no_due, today=TODAY)


def test_three_carryovers_outranks_zero():
    carried = _task(title="Sort mail", carryover_count=3)
    fresh = _task(title="Sort mail", carryover_count=0)
    assert score_priority(carried, today=TODAY) > score_priority(fresh, today=TODAY)


def test_urgent_outranks_due_soon():
    urgent = _task(title="urgent: respond to landlord")
    due_soon = _task(title="Reply to landlord", due_date=datetime.combine(TODAY + timedelta(days=1), datetime.min.time()))
    assert score_priority(urgent, today=TODAY) > score_priority(due_soon, today=TODAY)
