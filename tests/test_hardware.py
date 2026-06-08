"""
Hardware tests — require a physically connected printer.

Run with:
    pytest tests/test_hardware.py --hardware -v
"""
from __future__ import annotations

import pytest
from datetime import date

from agents.formatter import (
    render_carryover,
    render_chain,
    render_habit,
    render_oneoff,
    render_ondemand,
    render_recurring,
    render_shopping,
    render_subtask,
)
from agents.printer import check_reachable, print_slip, print_task, print_tasks
from db.models import Habit, HabitStack, Recurring, ShoppingItem, Task

from datetime import datetime

TODAY = date.today()


@pytest.fixture(scope='module', autouse=True)
def require_printer():
    if not check_reachable():
        pytest.skip('printer not reachable')


# ── Variety batch ─────────────────────────────────────────────────────────────

@pytest.mark.hardware
class TestHardwareMorningVariety:
    """Prints one slip per slip type to exercise the full formatter on real paper."""

    def test_oneoff_basic(self):
        slip = render_oneoff(Task(title='Quick task no metadata'), today=TODAY)
        assert print_slip(slip, qr_data='Quick task no metadata')

    def test_oneoff_with_energy_and_time(self):
        slip = render_oneoff(
            Task(title='Write architecture decision doc', energy_score=5, estimated_minutes=90),
            today=TODAY,
        )
        assert print_slip(slip, qr_data='Write architecture decision doc')

    def test_oneoff_long_title_wraps(self):
        slip = render_oneoff(
            Task(title='Review open pull requests and leave comments', energy_score=3, estimated_minutes=30),
            today=TODAY,
        )
        assert print_slip(slip, qr_data='Review open pull requests and leave comments')

    def test_oneoff_business_hours_constraint(self):
        slip = render_oneoff(
            Task(
                title='Call accountant re: Q2 invoices',
                energy_score=2, estimated_minutes=15,
                constraints={'type': 'business_hours', 'note': 'Mon-Fri 9am-5pm'},
            ),
            today=TODAY,
        )
        assert print_slip(slip, qr_data='Call accountant re: Q2 invoices')

    def test_oneoff_emoji_title(self):
        slip = render_oneoff(
            Task(title='\U0001F4B3 Pay Mastercard bill online', energy_score=2, estimated_minutes=5),
            today=TODAY,
        )
        assert print_slip(slip, qr_data='Pay Mastercard bill online')

    def test_carryover(self):
        slip = render_carryover(
            Task(title='Fix flaky DB migration test', energy_score=3, estimated_minutes=25, carryover_count=2),
            today=TODAY,
        )
        assert print_slip(slip, qr_data='Fix flaky DB migration test')

    def test_subtask(self):
        slip = render_subtask(
            Task(title='Write unit tests', energy_score=2, estimated_minutes=20),
            parent_title='Build triage module',
            today=TODAY,
        )
        assert print_slip(slip, qr_data='Write unit tests')

    def test_habit_with_progress(self):
        habit = Habit(name='run', prints_as='MORNING RUN', quota=5, window='week', show_progress=True)
        slip = render_habit(habit, completed=3, window_total=5, today=TODAY)
        assert print_slip(slip, qr_data='MORNING RUN')

    def test_chain(self):
        habits = [
            Habit(name='run',     prints_as='MORNING RUN',  quota=5, window='week'),
            Habit(name='stretch', prints_as='STRETCH 10min', quota=5, window='week'),
        ]
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        slip = render_chain(stack, habits, today=TODAY)
        assert print_slip(slip, qr_data='MORNING RUN')

    def test_recurring_high_priority(self):
        item = Recurring(
            name='Pay bill', prints_as='PAY MASTERCARD',
            due_date=datetime(TODAY.year, TODAY.month + 1, 1),
            recurrence='monthly', advance_days=3, priority='high',
        )
        slip = render_recurring(item, today=TODAY)
        assert print_slip(slip, qr_data='PAY MASTERCARD')

    def test_ondemand(self):
        slip = render_ondemand(
            Task(title='Read one chapter of current book', energy_score=1, estimated_minutes=25),
            today=TODAY,
        )
        assert print_slip(slip, qr_data='Read one chapter of current book')

    def test_shopping_list(self):
        items = [
            ShoppingItem(title='Oat milk'),
            ShoppingItem(title='Greek yogurt'),
            ShoppingItem(title='Chicken breast'),
            ShoppingItem(title='Cherry tomatoes'),
            ShoppingItem(title='Sourdough bread'),
        ]
        slip = render_shopping(items, today=TODAY)
        assert print_slip(slip, print_type='on_demand')


# ── Full batch in one connection ──────────────────────────────────────────────

@pytest.mark.hardware
def test_full_variety_batch():
    """Print all variety tasks in one connection via the task-level API."""
    tasks = [
        Task(title='Write daily journal entry',                    energy_score=1, estimated_minutes=10),
        Task(title='Review open pull requests and leave comments', energy_score=3, estimated_minutes=30),
        Task(title='Call accountant re: Q2 invoices',              energy_score=2, estimated_minutes=15,
             constraints={'type': 'business_hours', 'note': 'Mon-Fri 9am-5pm'}),
        Task(title='Deep work: finish triage module',              energy_score=4),
        Task(title='Take a 20-minute walk outside',                energy_score=1),
        Task(title='Write up architecture decision doc',           energy_score=5, estimated_minutes=90),
        Task(title='\U0001F4B3 Pay Mastercard bill online',        energy_score=2, estimated_minutes=5),
        Task(title='Fix flaky DB migration test',                  energy_score=3, estimated_minutes=25),
    ]
    assert print_tasks(tasks, print_type='morning')


@pytest.mark.hardware
def test_print_task_api():
    """Single-task convenience API."""
    assert print_task(Task(
        title='Call dentist to confirm appointment',
        energy_score=2, estimated_minutes=10,
        constraints={'type': 'business_hours', 'note': 'Mon-Fri 9am-5pm'},
    ))
