"""Live morning agent — selects tasks from SQLite and prints the daily batch.

Energy budget: DAILY_ENERGY_BUDGET pts, hard cap MAX_SLIPS slips.
Rules:
  - At least one task with energy_score ≤ 2 (anchor)
  - At most two tasks with energy_score = 5
  - NULL energy treated as DEFAULT_ENERGY_SCORE (3)

Run directly:  python agents/morning.py
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from loguru import logger

from agents.printer import check_reachable, print_tasks
from config.log_setup import setup
from config.settings import (
    DAILY_ENERGY_BUDGET,
    DB_PATH,
    DEFAULT_ENERGY_SCORE,
    MAX_SLIPS,
)
from db.init import get_connection
from db.models import Task
from db.queries import list_tasks_by_status, mark_task_printed


def _eff_energy(task: Task) -> int:
    return task.energy_score if task.energy_score is not None else DEFAULT_ENERGY_SCORE


def select_batch(tasks: list[Task]) -> list[Task]:
    """Select tasks for the morning batch under energy/count constraints.

    Returns an ordered list: anchor (lowest energy ≤ 2) first, then
    greedy fill sorted by priority_score descending.
    """
    if not tasks:
        return []

    low = [t for t in tasks if _eff_energy(t) <= 2]
    rest = [t for t in tasks if _eff_energy(t) > 2]

    if not low:
        anchor = None
        candidates = list(tasks)
    else:
        anchor = min(low, key=_eff_energy)
        candidates = [t for t in tasks if t is not anchor]

    batch: list[Task] = []
    energy_used = 0
    e5_count = 0

    if anchor is not None:
        batch.append(anchor)
        energy_used += _eff_energy(anchor)

    for task in candidates:
        if len(batch) >= MAX_SLIPS:
            break
        e = _eff_energy(task)
        if e == 5:
            if e5_count >= 2:
                continue
        if energy_used + e > DAILY_ENERGY_BUDGET:
            continue
        batch.append(task)
        energy_used += e
        if e == 5:
            e5_count += 1

    return batch


def _defer_business_hours(tasks: list[Task], today: date) -> list[Task]:
    """Remove business-hours tasks on weekends (Sat=5, Sun=6)."""
    if today.weekday() < 5:
        return tasks
    return [
        t for t in tasks
        if not (t.constraints and t.constraints.get('type') == 'business_hours')
    ]


def _run_with_conn(conn, *, _printer=None, today: date | None = None) -> bool:
    """Core logic: select batch from DB, print, mark printed. Returns True on success."""
    _today = today or date.today()
    backlog = list_tasks_by_status(conn, 'backlog')
    if not backlog:
        logger.info('morning: backlog empty — nothing to print')
        return True

    backlog = _defer_business_hours(backlog, _today)
    batch = select_batch(backlog)
    if not batch:
        logger.info('morning: select_batch returned empty — nothing to print')
        return True

    energy_used = sum(_eff_energy(t) for t in batch)
    logger.info(f'morning: selected {len(batch)} tasks, {energy_used} energy pts')

    ok = print_tasks(batch, print_type='morning', conn=conn, _printer=_printer)
    if not ok:
        return False

    for task in batch:
        if task.id:
            mark_task_printed(conn, task.id, 'morning')

    return True


def run() -> None:
    setup('morning')

    conn = get_connection(DB_PATH)
    ok = False
    try:
        if not check_reachable():
            logger.error('morning: printer not reachable')
            from agents.notify import notify_failure
            notify_failure([], 'morning', conn)
            conn.commit()
            sys.exit(1)

        ok = _run_with_conn(conn)
        if not ok:
            from agents.notify import notify_failure
            notify_failure([], 'morning', conn)
        conn.commit()
    except Exception as exc:
        logger.exception(f'morning: unexpected error: {exc}')
        conn.rollback()
    finally:
        conn.close()

    if not ok:
        sys.exit(1)

    logger.info('morning: done')


if __name__ == '__main__':
    run()
