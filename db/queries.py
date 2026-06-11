"""CRUD helpers for all Slipstream entities.

All functions accept a sqlite3.Connection as the first argument.
Callers are responsible for obtaining a connection via db.init.get_connection()
and committing/closing when done.
"""
import json
import sqlite3
from datetime import datetime, timedelta
from typing import Optional

from db.models import (
    Habit, HabitCompletion, HabitStack, PrintLog, Recurring, ShoppingItem, Task,
)


# ── Datetime helpers ──────────────────────────────────────────────────────────

def _dt(value: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(value) if value else None


def _ts(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


# ── Task ──────────────────────────────────────────────────────────────────────

def _row_to_task(row: sqlite3.Row) -> Task:
    d = dict(row)
    return Task(
        id=d["id"],
        title=d["title"],
        description=d["description"],
        status=d["status"],
        print_type=d["print_type"],
        parent_id=d["parent_id"],
        source=d["source"],
        created_at=_dt(d["created_at"]),
        due_date=_dt(d["due_date"]),
        last_printed=_dt(d["last_printed"]),
        carryover_count=d["carryover_count"],
        constraints=json.loads(d["constraints"]) if d["constraints"] else None,
        priority_score=d["priority_score"],
        energy_score=d.get("energy_score"),
        estimated_minutes=d.get("estimated_minutes"),
        url=d.get("url"),
    )


def create_task(conn: sqlite3.Connection, task: Task) -> Task:
    if task.created_at is None:
        task.created_at = datetime.now()
    conn.execute(
        """INSERT INTO tasks
           (id, title, description, status, print_type, parent_id, source,
            created_at, due_date, last_printed, carryover_count, constraints,
            priority_score, energy_score, estimated_minutes, url)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (task.id, task.title, task.description, task.status, task.print_type,
         task.parent_id, task.source, _ts(task.created_at), _ts(task.due_date),
         _ts(task.last_printed), task.carryover_count,
         json.dumps(task.constraints) if task.constraints else None,
         task.priority_score, task.energy_score, task.estimated_minutes, task.url),
    )
    return task


def update_task_url(conn: sqlite3.Connection, task_id: str, url: Optional[str]) -> None:
    conn.execute("UPDATE tasks SET url = ? WHERE id = ?", (url, task_id))


def update_task_energy(
    conn: sqlite3.Connection,
    task_id: str,
    energy_score: int,
    estimated_minutes: Optional[int] = None,
) -> None:
    conn.execute(
        "UPDATE tasks SET energy_score = ?, estimated_minutes = ? WHERE id = ?",
        (energy_score, estimated_minutes, task_id),
    )


def get_task(conn: sqlite3.Connection, task_id: str) -> Optional[Task]:
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return _row_to_task(row) if row else None


def list_tasks_by_status(conn: sqlite3.Connection, status: str) -> list[Task]:
    rows = conn.execute(
        "SELECT * FROM tasks WHERE status = ? ORDER BY priority_score DESC NULLS LAST, created_at ASC",
        (status,),
    ).fetchall()
    return [_row_to_task(r) for r in rows]


def update_task_status(
    conn: sqlite3.Connection,
    task_id: str,
    status: str,
    *,
    print_type: Optional[str] = None,
    increment_carryover: bool = False,
) -> None:
    if print_type is not None:
        conn.execute(
            "UPDATE tasks SET status = ?, print_type = ? WHERE id = ?",
            (status, print_type, task_id),
        )
    elif increment_carryover:
        conn.execute(
            "UPDATE tasks SET status = ?, carryover_count = carryover_count + 1 WHERE id = ?",
            (status, task_id),
        )
    else:
        conn.execute("UPDATE tasks SET status = ? WHERE id = ?", (status, task_id))


def mark_task_printed(conn: sqlite3.Connection, task_id: str, print_type: str) -> None:
    conn.execute(
        "UPDATE tasks SET status = 'printed', print_type = ?, last_printed = ? WHERE id = ?",
        (print_type, _ts(datetime.now()), task_id),
    )


def update_task_priority(conn: sqlite3.Connection, task_id: str, score: float) -> None:
    conn.execute("UPDATE tasks SET priority_score = ? WHERE id = ?", (score, task_id))


def update_task_title(conn: sqlite3.Connection, task_id: str, title: str) -> None:
    conn.execute("UPDATE tasks SET title = ? WHERE id = ?", (title, task_id))


def update_task_time_estimate(
    conn: sqlite3.Connection, task_id: str, minutes: int
) -> None:
    conn.execute(
        "UPDATE tasks SET estimated_minutes = ? WHERE id = ?", (minutes, task_id)
    )


def update_task_due_date(conn: sqlite3.Connection, task_id: str, due_date: datetime) -> None:
    conn.execute("UPDATE tasks SET due_date = ? WHERE id = ?", (_ts(due_date), task_id))


def update_task_constraints(
    conn: sqlite3.Connection,
    task_id: str,
    constraints: Optional[dict],
) -> None:
    conn.execute(
        "UPDATE tasks SET constraints = ? WHERE id = ?",
        (json.dumps(constraints) if constraints else None, task_id),
    )


def reset_task_age(conn: sqlite3.Connection, task_id: str) -> None:
    """Reset created_at to now so the task stops appearing as stale."""
    conn.execute(
        "UPDATE tasks SET created_at = ? WHERE id = ?",
        (_ts(datetime.now()), task_id),
    )


def get_stale_tasks(conn: sqlite3.Connection, days: int = 14) -> list[Task]:
    threshold = _ts(datetime.now() - timedelta(days=days))
    rows = conn.execute(
        """SELECT * FROM tasks
           WHERE status IN ('inbox','backlog')
             AND (last_printed IS NULL)
             AND created_at < ?
           ORDER BY created_at ASC""",
        (threshold,),
    ).fetchall()
    return [_row_to_task(r) for r in rows]


def get_tasks_for_morning(conn: sqlite3.Connection, limit: int = 6) -> list[Task]:
    rows = conn.execute(
        """SELECT * FROM tasks
           WHERE status = 'backlog'
           ORDER BY priority_score DESC NULLS LAST, due_date ASC NULLS LAST
           LIMIT ?""",
        (limit,),
    ).fetchall()
    return [_row_to_task(r) for r in rows]


def delete_task(conn: sqlite3.Connection, task_id: str) -> None:
    conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))


# ── Habit ─────────────────────────────────────────────────────────────────────

def _row_to_habit(row: sqlite3.Row) -> Habit:
    d = dict(row)
    return Habit(
        id=d["id"],
        name=d["name"],
        prints_as=d["prints_as"],
        quota=d["quota"],
        window=d["window"],
        preferred_days=json.loads(d["preferred_days"]),
        rest_days=json.loads(d["rest_days"]),
        nudge_threshold=d["nudge_threshold"],
        show_progress=bool(d["show_progress"]),
        energy_score=d.get("energy_score", 3),
        stage=d.get("stage", "developing"),
        consecutive_windows=d.get("consecutive_windows", 0),
        promoted_at=d.get("promoted_at"),
        notes=d["notes"],
        active=bool(d["active"]),
    )


def create_habit(conn: sqlite3.Connection, habit: Habit) -> Habit:
    conn.execute(
        """INSERT INTO habits
           (id, name, prints_as, quota, window, preferred_days, rest_days,
            nudge_threshold, show_progress, energy_score, stage, consecutive_windows,
            promoted_at, notes, active)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (habit.id, habit.name, habit.prints_as, habit.quota, habit.window,
         json.dumps(habit.preferred_days), json.dumps(habit.rest_days),
         habit.nudge_threshold, int(habit.show_progress), habit.energy_score,
         habit.stage, habit.consecutive_windows, habit.promoted_at,
         habit.notes, int(habit.active)),
    )
    return habit


def get_habit(conn: sqlite3.Connection, habit_id: str) -> Optional[Habit]:
    row = conn.execute("SELECT * FROM habits WHERE id = ?", (habit_id,)).fetchone()
    return _row_to_habit(row) if row else None


def get_habit_by_name(conn: sqlite3.Connection, name: str) -> Optional[Habit]:
    row = conn.execute(
        "SELECT * FROM habits WHERE lower(name) = lower(?)", (name,)
    ).fetchone()
    return _row_to_habit(row) if row else None


def list_active_habits(conn: sqlite3.Connection) -> list[Habit]:
    rows = conn.execute("SELECT * FROM habits WHERE active = 1").fetchall()
    return [_row_to_habit(r) for r in rows]


def update_habit(conn: sqlite3.Connection, habit: Habit) -> None:
    conn.execute(
        """UPDATE habits SET name=?, prints_as=?, quota=?, window=?,
           preferred_days=?, rest_days=?, nudge_threshold=?, show_progress=?,
           energy_score=?, stage=?, consecutive_windows=?, promoted_at=?,
           notes=?, active=?
           WHERE id=?""",
        (habit.name, habit.prints_as, habit.quota, habit.window,
         json.dumps(habit.preferred_days), json.dumps(habit.rest_days),
         habit.nudge_threshold, int(habit.show_progress), habit.energy_score,
         habit.stage, habit.consecutive_windows, habit.promoted_at,
         habit.notes, int(habit.active), habit.id),
    )


def update_habit_energy(conn: sqlite3.Connection, habit_id: str, energy_score: int) -> None:
    conn.execute("UPDATE habits SET energy_score = ? WHERE id = ?", (energy_score, habit_id))


def update_habit_stage(
    conn: sqlite3.Connection,
    habit_id: str,
    stage: str,
    promoted_at: Optional[str] = None,
) -> None:
    conn.execute(
        "UPDATE habits SET stage = ?, promoted_at = ? WHERE id = ?",
        (stage, promoted_at, habit_id),
    )


def count_developing_habits(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM habits WHERE active = 1 AND stage = 'developing'"
    ).fetchone()
    return row[0]


def increment_habit_consecutive_windows(conn: sqlite3.Connection, habit_id: str) -> None:
    conn.execute(
        "UPDATE habits SET consecutive_windows = consecutive_windows + 1 WHERE id = ?",
        (habit_id,),
    )


def reset_habit_consecutive_windows(conn: sqlite3.Connection, habit_id: str) -> None:
    conn.execute(
        "UPDATE habits SET consecutive_windows = 0 WHERE id = ?",
        (habit_id,),
    )


def deactivate_habit(conn: sqlite3.Connection, habit_id: str) -> None:
    conn.execute("UPDATE habits SET active = 0 WHERE id = ?", (habit_id,))


# ── HabitCompletion ───────────────────────────────────────────────────────────

def _row_to_completion(row: sqlite3.Row) -> HabitCompletion:
    return HabitCompletion(
        id=row["id"],
        habit_id=row["habit_id"],
        completed_at=_dt(row["completed_at"]),  # type: ignore[arg-type]
        window_start=_dt(row["window_start"]),  # type: ignore[arg-type]
    )


def log_completion(
    conn: sqlite3.Connection,
    habit_id: str,
    completed_at: Optional[datetime] = None,
    window_start: Optional[datetime] = None,
) -> HabitCompletion:
    now = datetime.now()
    entry = HabitCompletion(
        habit_id=habit_id,
        completed_at=completed_at or now,
        window_start=window_start or now,
    )
    conn.execute(
        "INSERT INTO habit_completions (id, habit_id, completed_at, window_start) VALUES (?,?,?,?)",
        (entry.id, entry.habit_id, _ts(entry.completed_at), _ts(entry.window_start)),
    )
    return entry


def count_completions_in_window(
    conn: sqlite3.Connection, habit_id: str, window_start: datetime
) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM habit_completions WHERE habit_id = ? AND window_start = ?",
        (habit_id, _ts(window_start)),
    ).fetchone()
    return row[0]


def list_completions_in_window(
    conn: sqlite3.Connection, habit_id: str, window_start: datetime
) -> list[HabitCompletion]:
    rows = conn.execute(
        "SELECT * FROM habit_completions WHERE habit_id = ? AND window_start = ? ORDER BY completed_at",
        (habit_id, _ts(window_start)),
    ).fetchall()
    return [_row_to_completion(r) for r in rows]


# ── HabitStack ────────────────────────────────────────────────────────────────

def _row_to_stack(row: sqlite3.Row) -> HabitStack:
    return HabitStack(
        id=row["id"],
        anchor_type=row["anchor_type"],
        anchor_id=row["anchor_id"],
        steps=json.loads(row["steps"]),
        active=bool(row["active"]),
    )


def create_stack(conn: sqlite3.Connection, stack: HabitStack) -> HabitStack:
    conn.execute(
        "INSERT INTO habit_stacks (id, anchor_type, anchor_id, steps, active) VALUES (?,?,?,?,?)",
        (stack.id, stack.anchor_type, stack.anchor_id, json.dumps(stack.steps), int(stack.active)),
    )
    return stack


def get_stack(conn: sqlite3.Connection, stack_id: str) -> Optional[HabitStack]:
    row = conn.execute("SELECT * FROM habit_stacks WHERE id = ?", (stack_id,)).fetchone()
    return _row_to_stack(row) if row else None


def list_active_stacks(conn: sqlite3.Connection) -> list[HabitStack]:
    rows = conn.execute("SELECT * FROM habit_stacks WHERE active = 1").fetchall()
    return [_row_to_stack(r) for r in rows]


def update_stack(conn: sqlite3.Connection, stack: HabitStack) -> None:
    conn.execute(
        "UPDATE habit_stacks SET anchor_type=?, anchor_id=?, steps=?, active=? WHERE id=?",
        (stack.anchor_type, stack.anchor_id, json.dumps(stack.steps), int(stack.active), stack.id),
    )


def deactivate_stack(conn: sqlite3.Connection, stack_id: str) -> None:
    conn.execute("UPDATE habit_stacks SET active = 0 WHERE id = ?", (stack_id,))


# ── Recurring ─────────────────────────────────────────────────────────────────

def _row_to_recurring(row: sqlite3.Row) -> Recurring:
    return Recurring(
        id=row["id"],
        name=row["name"],
        prints_as=row["prints_as"],
        due_date=_dt(row["due_date"]),  # type: ignore[arg-type]
        recurrence=row["recurrence"],
        advance_days=row["advance_days"],
        priority=row["priority"],
        constraints=json.loads(row["constraints"]) if row["constraints"] else None,
        last_completed=_dt(row["last_completed"]),
        active=bool(row["active"]),
    )


def create_recurring(conn: sqlite3.Connection, item: Recurring) -> Recurring:
    conn.execute(
        """INSERT INTO recurring
           (id, name, prints_as, due_date, recurrence, advance_days, priority,
            constraints, last_completed, active)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (item.id, item.name, item.prints_as, _ts(item.due_date), item.recurrence,
         item.advance_days, item.priority,
         json.dumps(item.constraints) if item.constraints else None,
         _ts(item.last_completed), int(item.active)),
    )
    return item


def get_recurring(conn: sqlite3.Connection, item_id: str) -> Optional[Recurring]:
    row = conn.execute("SELECT * FROM recurring WHERE id = ?", (item_id,)).fetchone()
    return _row_to_recurring(row) if row else None


def list_due_soon(conn: sqlite3.Connection, days_ahead: int = 14) -> list[Recurring]:
    cutoff = _ts(datetime.now() + timedelta(days=days_ahead))
    rows = conn.execute(
        """SELECT * FROM recurring
           WHERE active = 1
             AND due_date <= ?
           ORDER BY due_date ASC""",
        (cutoff,),
    ).fetchall()
    return [_row_to_recurring(r) for r in rows]


def mark_recurring_completed(
    conn: sqlite3.Connection, item_id: str, next_due: datetime
) -> None:
    conn.execute(
        "UPDATE recurring SET last_completed = ?, due_date = ? WHERE id = ?",
        (_ts(datetime.now()), _ts(next_due), item_id),
    )


def list_active_recurring(conn: sqlite3.Connection) -> list[Recurring]:
    rows = conn.execute("SELECT * FROM recurring WHERE active = 1").fetchall()
    return [_row_to_recurring(r) for r in rows]


# ── PrintLog ──────────────────────────────────────────────────────────────────

def _row_to_print_log(row: sqlite3.Row) -> PrintLog:
    return PrintLog(
        id=row["id"],
        task_id=row["task_id"],
        printed_at=_dt(row["printed_at"]),  # type: ignore[arg-type]
        slip_text=row["slip_text"],
        print_type=row["print_type"],
        outcome=row["outcome"],
    )


def log_print(conn: sqlite3.Connection, entry: PrintLog) -> PrintLog:
    if entry.printed_at is None:
        entry.printed_at = datetime.now()
    conn.execute(
        "INSERT INTO print_log (id, task_id, printed_at, slip_text, print_type, outcome) VALUES (?,?,?,?,?,?)",
        (entry.id, entry.task_id, _ts(entry.printed_at), entry.slip_text,
         entry.print_type, entry.outcome),
    )
    return entry


def get_printed_today(conn: sqlite3.Connection) -> list[Task]:
    """Tasks with status='printed' that were last_printed today."""
    today = datetime.now().date().isoformat()
    rows = conn.execute(
        """SELECT * FROM tasks
           WHERE status = 'printed'
             AND date(last_printed) = ?
           ORDER BY last_printed""",
        (today,),
    ).fetchall()
    return [_row_to_task(r) for r in rows]


def get_todays_prints(conn: sqlite3.Connection) -> list[PrintLog]:
    today = datetime.now().date().isoformat()
    rows = conn.execute(
        "SELECT * FROM print_log WHERE date(printed_at) = ? ORDER BY printed_at",
        (today,),
    ).fetchall()
    return [_row_to_print_log(r) for r in rows]


def update_print_outcome(
    conn: sqlite3.Connection, log_id: str, outcome: str
) -> None:
    conn.execute(
        "UPDATE print_log SET outcome = ? WHERE id = ?", (outcome, log_id)
    )


def get_print_log_by_task(
    conn: sqlite3.Connection, task_id: str
) -> Optional[PrintLog]:
    row = conn.execute(
        "SELECT * FROM print_log WHERE task_id = ? ORDER BY printed_at DESC LIMIT 1",
        (task_id,),
    ).fetchone()
    return _row_to_print_log(row) if row else None


# ── ShoppingItem ──────────────────────────────────────────────────────────────

def _row_to_shopping(row: sqlite3.Row) -> ShoppingItem:
    return ShoppingItem(
        id=row["id"],
        title=row["title"],
        added_at=_dt(row["added_at"]),
        purchased_at=_dt(row["purchased_at"]),
    )


def add_shopping_item(conn: sqlite3.Connection, title: str) -> ShoppingItem:
    item = ShoppingItem(title=title, added_at=datetime.now())
    conn.execute(
        "INSERT INTO shopping_items (id, title, added_at) VALUES (?,?,?)",
        (item.id, item.title, _ts(item.added_at)),
    )
    return item


def list_unpurchased(conn: sqlite3.Connection) -> list[ShoppingItem]:
    rows = conn.execute(
        "SELECT * FROM shopping_items WHERE purchased_at IS NULL ORDER BY added_at",
    ).fetchall()
    return [_row_to_shopping(r) for r in rows]


def mark_purchased(conn: sqlite3.Connection, item_id: str) -> None:
    conn.execute(
        "UPDATE shopping_items SET purchased_at = ? WHERE id = ?",
        (_ts(datetime.now()), item_id),
    )


def mark_all_purchased(conn: sqlite3.Connection) -> int:
    """Mark every unpurchased item as purchased. Returns count updated."""
    cursor = conn.execute(
        "UPDATE shopping_items SET purchased_at = ? WHERE purchased_at IS NULL",
        (_ts(datetime.now()),),
    )
    return cursor.rowcount


def delete_shopping_item(conn: sqlite3.Connection, item_id: str) -> None:
    conn.execute("DELETE FROM shopping_items WHERE id = ?", (item_id,))


# ── HabitCompletion helpers ───────────────────────────────────────────────────

def delete_todays_completion(
    conn: sqlite3.Connection,
    habit_id: str,
    today,
) -> bool:
    """Delete the most recent completion for habit_id logged today. Returns True if deleted."""
    today_str = today.isoformat() if hasattr(today, 'isoformat') else str(today)
    row = conn.execute(
        """SELECT id FROM habit_completions
           WHERE habit_id = ? AND date(completed_at) = ?
           ORDER BY completed_at DESC LIMIT 1""",
        (habit_id, today_str),
    ).fetchone()
    if row:
        conn.execute("DELETE FROM habit_completions WHERE id = ?", (row[0],))
        return True
    return False
