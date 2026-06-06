from datetime import datetime, timedelta
from pathlib import Path

import pytest

from db.init import init_db, get_connection, MIGRATIONS
from db.models import Task, Habit, HabitCompletion, HabitStack, Recurring, PrintLog, ShoppingItem
from db.queries import (
    create_task, get_task, list_tasks_by_status, update_task_status,
    mark_task_printed, update_task_priority, update_task_energy, get_stale_tasks,
    get_tasks_for_morning, delete_task,
    create_habit, get_habit, get_habit_by_name, list_active_habits,
    update_habit, deactivate_habit,
    log_completion, count_completions_in_window, list_completions_in_window,
    create_stack, get_stack, list_active_stacks, update_stack, deactivate_stack,
    create_recurring, get_recurring, list_due_soon, list_active_recurring,
    mark_recurring_completed,
    log_print, get_todays_prints, update_print_outcome, get_print_log_by_task,
    add_shopping_item, list_unpurchased, mark_purchased, delete_shopping_item,
)


# ── Schema / init ─────────────────────────────────────────────────────────────

def test_schema_initializes_on_fresh_db(tmp_path):
    db_path = tmp_path / "fresh.db"
    init_db(db_path)
    conn = get_connection(db_path)
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()}
    expected = {"tasks", "habits", "habit_completions", "habit_stacks",
                "recurring", "print_log", "shopping_items", "schema_version"}
    assert expected.issubset(tables)
    conn.close()


def test_init_is_idempotent(tmp_path):
    db_path = tmp_path / "idempotent.db"
    init_db(db_path)
    init_db(db_path)  # second call must not raise or corrupt
    conn = get_connection(db_path)
    count = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    assert count == 0
    conn.close()


def test_migrations_tracked_in_schema_version(tmp_path):
    db_path = tmp_path / "migrations.db"
    init_db(db_path)
    conn = get_connection(db_path)
    applied = {r[0] for r in conn.execute("SELECT version FROM schema_version").fetchall()}
    expected_versions = {v for v, _, _ in MIGRATIONS}
    assert expected_versions == applied
    conn.close()


# ── Task CRUD ─────────────────────────────────────────────────────────────────

def test_task_create_and_read(db_conn):
    task = Task(title="Buy oat milk")
    create_task(db_conn, task)
    db_conn.commit()

    fetched = get_task(db_conn, task.id)
    assert fetched is not None
    assert fetched.title == "Buy oat milk"
    assert fetched.status == "inbox"
    assert fetched.id == task.id


def test_task_update_status(db_conn):
    task = Task(title="Call dentist")
    create_task(db_conn, task)
    db_conn.commit()

    update_task_status(db_conn, task.id, "backlog")
    db_conn.commit()

    fetched = get_task(db_conn, task.id)
    assert fetched.status == "backlog"


def test_task_mark_printed(db_conn):
    task = Task(title="Fix bike tire")
    create_task(db_conn, task)
    db_conn.commit()

    mark_task_printed(db_conn, task.id, "morning")
    db_conn.commit()

    fetched = get_task(db_conn, task.id)
    assert fetched.status == "printed"
    assert fetched.print_type == "morning"
    assert fetched.last_printed is not None


def test_task_carryover_increments(db_conn):
    task = Task(title="Review docs", status="printed")
    create_task(db_conn, task)
    db_conn.commit()

    update_task_status(db_conn, task.id, "backlog", increment_carryover=True)
    db_conn.commit()

    fetched = get_task(db_conn, task.id)
    assert fetched.carryover_count == 1


def test_task_delete(db_conn):
    task = Task(title="Temp task")
    create_task(db_conn, task)
    db_conn.commit()

    delete_task(db_conn, task.id)
    db_conn.commit()

    assert get_task(db_conn, task.id) is None


def test_task_with_constraints(db_conn):
    task = Task(
        title="Call immunologist",
        constraints={"type": "business_hours", "note": "Mon–Fri 9am–5pm"},
    )
    create_task(db_conn, task)
    db_conn.commit()

    fetched = get_task(db_conn, task.id)
    assert fetched.constraints == {"type": "business_hours", "note": "Mon–Fri 9am–5pm"}


def test_list_tasks_by_status(db_conn):
    t1 = Task(title="Task A", status="backlog")
    t2 = Task(title="Task B", status="backlog")
    t3 = Task(title="Task C", status="done")
    for t in (t1, t2, t3):
        create_task(db_conn, t)
    db_conn.commit()

    backlog = list_tasks_by_status(db_conn, "backlog")
    assert len(backlog) == 2
    assert all(t.status == "backlog" for t in backlog)


def test_get_stale_tasks(db_conn):
    old_task = Task(title="Old task")
    create_task(db_conn, old_task)
    db_conn.execute(
        "UPDATE tasks SET created_at = ? WHERE id = ?",
        ((datetime.now() - timedelta(days=20)).isoformat(), old_task.id),
    )
    fresh_task = Task(title="Fresh task")
    create_task(db_conn, fresh_task)
    db_conn.commit()

    stale = get_stale_tasks(db_conn, days=14)
    ids = [t.id for t in stale]
    assert old_task.id in ids
    assert fresh_task.id not in ids


def test_get_tasks_for_morning_respects_limit(db_conn):
    for i in range(10):
        t = Task(title=f"Task {i}", status="backlog", priority_score=float(i))
        create_task(db_conn, t)
    db_conn.commit()

    batch = get_tasks_for_morning(db_conn, limit=6)
    assert len(batch) == 6


def test_get_tasks_for_morning_orders_by_priority(db_conn):
    low = Task(title="Low priority", status="backlog", priority_score=1.0)
    high = Task(title="High priority", status="backlog", priority_score=9.0)
    create_task(db_conn, low)
    create_task(db_conn, high)
    db_conn.commit()

    batch = get_tasks_for_morning(db_conn, limit=10)
    assert batch[0].title == "High priority"


def test_update_task_energy(db_conn):
    task = Task(title="Write report")
    create_task(db_conn, task)
    db_conn.commit()

    update_task_energy(db_conn, task.id, 4, 90)
    db_conn.commit()

    fetched = get_task(db_conn, task.id)
    assert fetched.energy_score == 4
    assert fetched.estimated_minutes == 90


def test_update_task_energy_null_minutes(db_conn):
    task = Task(title="Quick call")
    create_task(db_conn, task)
    db_conn.commit()

    update_task_energy(db_conn, task.id, 1, None)
    db_conn.commit()

    fetched = get_task(db_conn, task.id)
    assert fetched.energy_score == 1
    assert fetched.estimated_minutes is None


def test_update_task_priority(db_conn):
    task = Task(title="Urgent task")
    create_task(db_conn, task)
    db_conn.commit()

    update_task_priority(db_conn, task.id, 8.5)
    db_conn.commit()

    fetched = get_task(db_conn, task.id)
    assert fetched.priority_score == 8.5


def test_subtasks_linked_via_parent_id(db_conn):
    parent = Task(title="Clean the apartment", status="cancelled")
    create_task(db_conn, parent)
    subtasks = [
        Task(title=t, source="telegram", status="backlog", parent_id=parent.id)
        for t in ["Clean kitchen", "Vacuum living room", "Clean bathroom"]
    ]
    for st in subtasks:
        create_task(db_conn, st)
    db_conn.commit()

    backlog = list_tasks_by_status(db_conn, "backlog")
    assert len(backlog) == 3
    assert all(t.parent_id == parent.id for t in backlog)


def test_parent_cancelled_not_in_backlog(db_conn):
    parent = Task(title="Sort out finances", status="cancelled")
    create_task(db_conn, parent)
    subtask = Task(title="Pay overdue bills", status="backlog", parent_id=parent.id)
    create_task(db_conn, subtask)
    db_conn.commit()

    backlog = list_tasks_by_status(db_conn, "backlog")
    titles = [t.title for t in backlog]
    assert "Sort out finances" not in titles
    assert "Pay overdue bills" in titles


def test_energy_score_null_by_default(db_conn):
    task = Task(title="Untriaged task")
    create_task(db_conn, task)
    db_conn.commit()

    fetched = get_task(db_conn, task.id)
    assert fetched.energy_score is None
    assert fetched.estimated_minutes is None


# ── Habit CRUD ────────────────────────────────────────────────────────────────

def test_habit_create_and_read(db_conn):
    habit = Habit(
        name="Gym session",
        prints_as="🏋️  GYM SESSION",
        quota=4,
        window="week",
        preferred_days=["monday", "thursday"],
    )
    create_habit(db_conn, habit)
    db_conn.commit()

    fetched = get_habit(db_conn, habit.id)
    assert fetched is not None
    assert fetched.quota == 4
    assert fetched.preferred_days == ["monday", "thursday"]


def test_habit_get_by_name_case_insensitive(db_conn):
    habit = Habit(name="Run", prints_as="🏃 RUN", quota=3, window="week")
    create_habit(db_conn, habit)
    db_conn.commit()

    assert get_habit_by_name(db_conn, "run") is not None
    assert get_habit_by_name(db_conn, "RUN") is not None


def test_deactivate_habit(db_conn):
    habit = Habit(name="Meditate", prints_as="🧘 MEDITATE", quota=5, window="week")
    create_habit(db_conn, habit)
    db_conn.commit()

    deactivate_habit(db_conn, habit.id)
    db_conn.commit()

    active = list_active_habits(db_conn)
    assert all(h.id != habit.id for h in active)


# ── HabitCompletion ───────────────────────────────────────────────────────────

def test_log_completion_and_count(db_conn):
    habit = Habit(name="Gym", prints_as="GYM", quota=4, window="week")
    create_habit(db_conn, habit)
    db_conn.commit()

    window_start = datetime(2026, 6, 1)
    log_completion(db_conn, habit.id, window_start=window_start)
    log_completion(db_conn, habit.id, window_start=window_start)
    db_conn.commit()

    count = count_completions_in_window(db_conn, habit.id, window_start)
    assert count == 2

    entries = list_completions_in_window(db_conn, habit.id, window_start)
    assert len(entries) == 2


# ── HabitStack ────────────────────────────────────────────────────────────────

def test_stack_create_and_deactivate(db_conn):
    stack = HabitStack(
        anchor_type="habit",
        anchor_id="some-habit-id",
        steps=["habit-a", "habit-b"],
    )
    create_stack(db_conn, stack)
    db_conn.commit()

    fetched = get_stack(db_conn, stack.id)
    assert fetched.steps == ["habit-a", "habit-b"]

    deactivate_stack(db_conn, stack.id)
    db_conn.commit()

    active = list_active_stacks(db_conn)
    assert all(s.id != stack.id for s in active)


# ── Recurring ─────────────────────────────────────────────────────────────────

def test_recurring_due_soon(db_conn):
    soon = Recurring(
        name="Pay Mastercard",
        prints_as="💳 PAY MASTERCARD",
        due_date=datetime.now() + timedelta(days=3),
        recurrence="monthly",
        advance_days=5,
    )
    later = Recurring(
        name="Renew insurance",
        prints_as="📋 RENEW INSURANCE",
        due_date=datetime.now() + timedelta(days=60),
        recurrence="annual",
        advance_days=30,
    )
    create_recurring(db_conn, soon)
    create_recurring(db_conn, later)
    db_conn.commit()

    due = list_due_soon(db_conn, days_ahead=14)
    ids = [r.id for r in due]
    assert soon.id in ids
    assert later.id not in ids


def test_mark_recurring_completed(db_conn):
    item = Recurring(
        name="Oil change",
        prints_as="🔧 OIL CHANGE",
        due_date=datetime.now() + timedelta(days=2),
        recurrence="quarterly",
        advance_days=7,
    )
    create_recurring(db_conn, item)
    db_conn.commit()

    next_due = datetime.now() + timedelta(days=90)
    mark_recurring_completed(db_conn, item.id, next_due)
    db_conn.commit()

    fetched = get_recurring(db_conn, item.id)
    assert fetched.last_completed is not None
    assert abs((fetched.due_date - next_due).total_seconds()) < 2


# ── PrintLog ──────────────────────────────────────────────────────────────────

def test_print_log_create_and_outcome(db_conn):
    entry = PrintLog(
        task_id="task-123",
        printed_at=datetime.now(),
        slip_text="☐  BUY OAT MILK",
        print_type="morning",
    )
    log_print(db_conn, entry)
    db_conn.commit()

    today = get_todays_prints(db_conn)
    assert any(p.id == entry.id for p in today)

    update_print_outcome(db_conn, entry.id, "cleared")
    db_conn.commit()

    fetched = get_print_log_by_task(db_conn, "task-123")
    assert fetched.outcome == "cleared"


# ── ShoppingItem ──────────────────────────────────────────────────────────────

def test_shopping_item_lifecycle(db_conn):
    item = add_shopping_item(db_conn, "Oat milk")
    db_conn.commit()

    unpurchased = list_unpurchased(db_conn)
    assert any(i.id == item.id for i in unpurchased)

    mark_purchased(db_conn, item.id)
    db_conn.commit()

    unpurchased_after = list_unpurchased(db_conn)
    assert all(i.id != item.id for i in unpurchased_after)


def test_delete_shopping_item(db_conn):
    item = add_shopping_item(db_conn, "Collagen")
    db_conn.commit()

    delete_shopping_item(db_conn, item.id)
    db_conn.commit()

    assert not any(i.id == item.id for i in list_unpurchased(db_conn))


def test_update_habit(db_conn):
    habit = Habit(name="Read", prints_as="📖 READ", quota=5, window="week")
    create_habit(db_conn, habit)
    db_conn.commit()

    habit.quota = 7
    habit.preferred_days = ["sunday"]
    update_habit(db_conn, habit)
    db_conn.commit()

    fetched = get_habit(db_conn, habit.id)
    assert fetched.quota == 7
    assert fetched.preferred_days == ["sunday"]


def test_update_stack(db_conn):
    stack = HabitStack(anchor_type="habit", anchor_id="h1", steps=["a", "b"])
    create_stack(db_conn, stack)
    db_conn.commit()

    stack.steps = ["a", "b", "c"]
    update_stack(db_conn, stack)
    db_conn.commit()

    fetched = get_stack(db_conn, stack.id)
    assert fetched.steps == ["a", "b", "c"]


def test_list_active_recurring(db_conn):
    active = Recurring(
        name="Monthly review",
        prints_as="📋 MONTHLY REVIEW",
        due_date=datetime.now() + timedelta(days=10),
        recurrence="monthly",
        advance_days=5,
    )
    inactive = Recurring(
        name="Old task",
        prints_as="OLD",
        due_date=datetime.now() + timedelta(days=10),
        recurrence="monthly",
        advance_days=5,
        active=False,
    )
    create_recurring(db_conn, active)
    create_recurring(db_conn, inactive)
    db_conn.commit()

    results = list_active_recurring(db_conn)
    ids = [r.id for r in results]
    assert active.id in ids
    assert inactive.id not in ids
