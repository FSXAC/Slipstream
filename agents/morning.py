"""Live morning agent — selects tasks, habits, and chains for the daily batch.

Assembly order:
  1. Habit chains (active stacks whose habits are all printable today)
  2. Standalone habits not covered by a chain
  3. High-priority recurring items inside their advance window
  4. Due-today / overdue tasks — force-inserted, budget exception allowed
  4b. Carry-overs — one disposable summary slip; escalated ones (carryover_count
      >= CARRYOVER_ESCALATE_THRESHOLD) print as full slips instead
  5. Fresh (never-carried) one-off backlog tasks (greedy by priority, under budget)

Energy budget: DAILY_ENERGY_BUDGET pts; hard cap: MAX_SLIPS slips.
Task selection rules:
  - Due-today/overdue tasks are always printed (budget override)
  - Anchor: highest-priority E≤2 task (ensures quick-win goes to most urgent)
  - At most two tasks with energy_score = 5
  - NULL energy treated as DEFAULT_ENERGY_SCORE (3)

After printing, send a Telegram overflow notice if high-priority tasks
couldn't fit (priority_score ≥ OVERFLOW_PRIORITY_THRESHOLD).

Run directly:  python agents/morning.py
"""
from __future__ import annotations

import asyncio
import os
import sys
from datetime import date
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from loguru import logger

from agents.formatter import (
    render_carryover,
    render_carryover_summary,
    render_chain,
    render_habit,
    render_maintenance_block,
    render_oneoff,
    render_recurring,
    render_subtask,
)
from agents.habit_tracker import get_progress, should_print_today
from agents.printer import check_reachable, print_batch
from config.log_setup import setup
from config.settings import (
    CARRYOVER_ESCALATE_THRESHOLD,
    DAILY_ENERGY_BUDGET,
    DB_PATH,
    DEFAULT_ENERGY_SCORE,
    MAX_SLIPS,
    OVERFLOW_PRIORITY_THRESHOLD,
)
from db.init import get_connection
from db.models import Task
from db.queries import (
    get_habit,
    get_task,
    list_active_habits,
    list_active_stacks,
    list_due_soon,
    list_tasks_by_status,
    mark_task_printed,
)


# ── Energy helpers ────────────────────────────────────────────────────────────

def _eff_energy(task: Task) -> int:
    return task.energy_score if task.energy_score is not None else DEFAULT_ENERGY_SCORE


def _habit_eff_energy(habit) -> int:
    """Effective energy for a habit: stored score +1 if developing, clamped to 5."""
    bonus = 1 if habit.stage == 'developing' else 0
    return min(habit.energy_score + bonus, 5)


# ── Constraint filtering ──────────────────────────────────────────────────────

def _defer_business_hours(tasks: list[Task], today: date) -> list[Task]:
    """Remove business-hours tasks on weekends (Sat=5, Sun=6)."""
    if today.weekday() < 5:
        return tasks
    return [
        t for t in tasks
        if not (t.constraints and t.constraints.get('type') == 'business_hours')
    ]


# ── Task selection ────────────────────────────────────────────────────────────

def select_batch(
    tasks: list[Task],
    budget: int = DAILY_ENERGY_BUDGET,
    max_slips: int = MAX_SLIPS,
) -> list[Task]:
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
        # Highest-priority E≤2 task is the anchor — ensures the quick-win slot
        # goes to the most urgent easy task, not an arbitrary min-energy one.
        anchor = max(low, key=lambda t: (t.priority_score or 0))
        candidates = [t for t in tasks if t is not anchor]

    batch: list[Task] = []
    energy_used = 0
    e5_count = 0

    if anchor is not None:
        batch.append(anchor)
        energy_used += _eff_energy(anchor)

    for task in candidates:
        if len(batch) >= max_slips:
            break
        e = _eff_energy(task)
        if e == 5 and e5_count >= 2:
            continue
        if energy_used + e > budget:
            continue
        batch.append(task)
        energy_used += e
        if e == 5:
            e5_count += 1

    return batch


# ── Task slip rendering ───────────────────────────────────────────────────────

def _render_task_slip(task: Task, conn, today: date) -> str:
    """Render a task as SUBTASK slip if it has a parent, else TASK slip."""
    if task.parent_id:
        parent = get_task(conn, task.parent_id)
        if parent:
            return render_subtask(task, parent.title, today)
    return render_oneoff(task, today)


# ── Habit/chain assembly ──────────────────────────────────────────────────────

def _build_chains(
    conn, today: date
) -> tuple[list[tuple], set[str], list[tuple]]:
    """Return (chain_slips, covered_habit_ids, maintaining_stacks).

    chain_slips: (slip_text, None, energy) for printable developing/mixed stacks.
    covered_habit_ids: habit IDs spoken for by any stack today.
    maintaining_stacks: (HabitStack, list[Habit]) for all-maintaining stacks.
    """
    chain_slips = []
    covered: set[str] = set()
    maintaining_stacks = []

    for stack in list_active_stacks(conn):
        if not stack.steps:
            continue
        habits = [get_habit(conn, hid) for hid in stack.steps]
        habits = [h for h in habits if h and h.active]
        if len(habits) != len(stack.steps):
            continue  # some habits missing/deactivated
        covered.update(h.id for h in habits)

        all_maintaining = all(h.stage == 'maintaining' for h in habits)
        if all_maintaining:
            maintaining_stacks.append((stack, habits))
            logger.info(
                f'morning: maintaining chain — {" → ".join(h.name for h in habits)}'
            )
            continue

        if not all(should_print_today(conn, h, today) for h in habits):
            continue
        habit_progress = [get_progress(conn, h, today) for h in habits]
        slip = render_chain(stack, habits, today, progress=habit_progress)
        energy = sum(_habit_eff_energy(h) for h in habits)
        chain_slips.append((slip, None, energy))
        logger.info(
            f'morning: chain — {" → ".join(h.name for h in habits)} ({energy} pts)'
        )

    return chain_slips, covered, maintaining_stacks


def _build_standalone_habits(conn, today: date, covered: set[str]) -> list[tuple]:
    """Return (slip_text, None, energy) for printable developing habits not in a chain."""
    slips = []
    for habit in list_active_habits(conn):
        if habit.id in covered:
            continue
        if habit.stage == 'maintaining':
            continue  # maintaining habits go in the maintenance block
        if not should_print_today(conn, habit, today):
            continue
        done, quota = get_progress(conn, habit, today)
        slip = render_habit(habit, done, quota, today)
        slips.append((slip, None, _habit_eff_energy(habit)))
        logger.info(f'morning: standalone habit — {habit.name!r} ({done}/{quota})')
    return slips


def _build_maintenance_block(
    conn,
    today: date,
    covered: set[str],
    maintaining_stacks: list[tuple],
) -> list[tuple]:
    """Return [(slip, None, 1)] if any maintaining items exist, else []."""
    m_habits = []
    m_habits_progress = []
    for habit in list_active_habits(conn):
        if habit.id in covered:
            continue
        if habit.stage != 'maintaining':
            continue
        done, quota = get_progress(conn, habit, today)
        m_habits.append(habit)
        m_habits_progress.append((done, quota))
        logger.info(f'morning: maintaining habit — {habit.name!r} ({done}/{quota})')

    m_stacks = []
    m_stack_progress = []
    for stack, habits in maintaining_stacks:
        prog = [get_progress(conn, h, today) for h in habits]
        m_stacks.append((stack, habits))
        m_stack_progress.append(prog)

    if not m_habits and not m_stacks:
        return []

    slip = render_maintenance_block(
        habits=m_habits,
        stacks=m_stacks,
        today=today,
        habit_progress=m_habits_progress,
        stack_progress=m_stack_progress,
    )
    logger.info(
        f'morning: maintenance block — {len(m_habits)} habit(s), {len(m_stacks)} stack(s)'
    )
    return [(slip, None, 1)]


def _build_recurring_slips(conn, today: date) -> list[tuple]:
    """Return (slip_text, None, energy) for recurring items in advance window."""
    from config.settings import MAX_RECURRING_ADVANCE_DAYS
    slips = []
    for item in list_due_soon(conn, days_ahead=MAX_RECURRING_ADVANCE_DAYS):
        slip = render_recurring(item, today)
        slips.append((slip, None, DEFAULT_ENERGY_SCORE))
        logger.info(f'morning: recurring — {item.name!r}')
    return slips


# ── Overflow notification ─────────────────────────────────────────────────────

def _overflow_tasks(backlog: list[Task], printed_ids: set[str]) -> list[Task]:
    """Tasks that didn't make the batch and have high priority."""
    return [
        t for t in backlog
        if t.id not in printed_ids
        and (
            (t.priority_score or 0) >= OVERFLOW_PRIORITY_THRESHOLD
            or t.title.lower().startswith('urgent:')
        )
    ]


async def _send_overflow_async(tasks: list[Task], token: str, chat_id: int) -> None:
    from telegram import Bot
    lines = [f"*{len(tasks)} task{'s' if len(tasks) != 1 else ''} couldn't fit today:*"]
    for t in tasks[:8]:
        due_str = ''
        if t.due_date:
            delta = (t.due_date.date() - date.today()).days
            if delta <= 0:
                due_str = ' — due today'
            elif delta == 1:
                due_str = ' — due tomorrow'
        lines.append(f"• {t.title}{due_str}")
    async with Bot(token) as bot:
        await bot.send_message(chat_id=chat_id, text='\n'.join(lines), parse_mode='Markdown')


def _notify_overflow(tasks: list[Task]) -> None:
    token = os.getenv('TELEGRAM_TOKEN', '').strip()
    if not token:
        logger.warning('morning: overflow notify skipped — TELEGRAM_TOKEN not set')
        return
    try:
        from bot.security import ALLOWED_IDS
        chat_id = next(iter(ALLOWED_IDS))
        asyncio.run(_send_overflow_async(tasks, token, chat_id))
        logger.info(f'morning: overflow notice sent — {len(tasks)} task(s)')
    except Exception as exc:
        logger.warning(f'morning: overflow notify failed: {exc!r}')


# ── Core run logic ────────────────────────────────────────────────────────────

def _run_with_conn(conn, *, _printer=None, today: date | None = None) -> bool:
    """Core logic: assemble batch from DB, print, mark printed. Returns True on success."""
    _today = today or date.today()

    # 1. Habit chains (developing/mixed → chain slips; all-maintaining → maintenance block)
    chain_slips, covered_habit_ids, maintaining_stacks = _build_chains(conn, _today)

    # 2. Standalone developing habits
    habit_slips = _build_standalone_habits(conn, _today, covered_habit_ids)

    # 3. Recurring
    recurring_slips = _build_recurring_slips(conn, _today)

    # 4. Maintenance block (all maintaining habits/stacks; energy=1)
    maintenance_slips = _build_maintenance_block(conn, _today, covered_habit_ids, maintaining_stacks)

    # Pre-allocated slots count against the budget before tasks get a look-in
    pre_allocated = chain_slips + habit_slips + recurring_slips + maintenance_slips
    pre_energy = sum(e for _, _, e in pre_allocated)
    pre_count = len(pre_allocated)

    backlog = list_tasks_by_status(conn, 'backlog')
    if not backlog and not pre_allocated:
        logger.info('morning: nothing to print')
        return True

    backlog = _defer_business_hours(backlog, _today)

    # 4. Due-today / overdue tasks — always printed, budget exception allowed.
    #    These are force-inserted at habit priority, before normal task selection.
    due_today = [t for t in backlog if t.due_date and t.due_date.date() <= _today]
    due_today_ids = {t.id for t in due_today}
    urgent_slips = [(_render_task_slip(t, conn, _today), t.id, _eff_energy(t)) for t in due_today]
    if due_today:
        logger.info(
            f'morning: {len(due_today)} due-today/overdue task(s) force-inserted — '
            + ', '.join(f'{t.title!r}' for t in due_today)
        )

    # 4b. Carry-overs (printed before, sent back to backlog), excluding due/overdue.
    #     Yesterday's physical slip still exists, so don't reprint each as a full
    #     slip — collect them onto one disposable summary slip. Chronically-avoided
    #     carry-overs (carryover_count >= threshold) escalate back to a full slip.
    non_due = [t for t in backlog if t.id not in due_today_ids]
    carryover = [t for t in non_due if t.carryover_count > 0]
    fresh = [t for t in non_due if t.carryover_count == 0]
    escalated = [t for t in carryover if t.carryover_count >= CARRYOVER_ESCALATE_THRESHOLD]
    summary_tasks = [t for t in carryover if t.carryover_count < CARRYOVER_ESCALATE_THRESHOLD]
    escalated_slips = [(render_carryover(t, _today), t.id, _eff_energy(t)) for t in escalated]
    if escalated:
        logger.info(
            f'morning: {len(escalated)} escalated carry-over(s) force-inserted as full slips — '
            + ', '.join(f'{t.title!r}' for t in escalated)
        )

    # 5. Normal tasks — remaining budget, fresh (never-carried) backlog only.
    #    Due-today and escalated carry-overs are force-inserted (budget exempt).
    remaining_budget = max(0, DAILY_ENERGY_BUDGET - pre_energy)
    remaining_slots = max(0, MAX_SLIPS - pre_count - len(urgent_slips) - len(escalated_slips))
    task_batch = select_batch(fresh, budget=remaining_budget, max_slips=remaining_slots)
    task_slips = [(_render_task_slip(t, conn, _today), t.id, _eff_energy(t)) for t in task_batch]

    # 5b. Carry-over summary slip — one disposable slip, exempt from budget/cap.
    summary_slips: list[tuple] = []
    if summary_tasks:
        summary_slips = [(render_carryover_summary(summary_tasks, _today), None, 0)]
        logger.info(
            f'morning: carry-over summary — {len(summary_tasks)} task(s): '
            + ', '.join(f'{t.title!r}' for t in summary_tasks)
        )

    all_slips = pre_allocated + urgent_slips + escalated_slips + task_slips + summary_slips
    if not all_slips:
        logger.info('morning: budget exhausted by habits/recurring — no task slots')
        return True

    total_energy = sum(e for _, _, e in all_slips)
    logger.info(
        f'morning: {len(all_slips)} slip(s) — '
        f'{len(chain_slips)} chain(s), {len(habit_slips)} habit(s), '
        f'{len(recurring_slips)} recurring, {len(maintenance_slips)} maintain, '
        f'{len(urgent_slips)} urgent, {len(escalated_slips)} escalated, '
        f'{len(task_slips)} task(s), {len(summary_slips)} summary — {total_energy} energy pts'
    )

    # 6. Print
    slips = [s for s, _, _ in all_slips]
    task_ids = [tid for _, tid, _ in all_slips]
    full_qr = (
        [None] * len(pre_allocated)
        + [t.url for t in due_today]
        + [t.url for t in escalated]
        + [t.url for t in task_batch]
        + [None] * len(summary_slips)
    )

    ok = print_batch(
        slips,
        print_type='morning',
        task_ids=task_ids,
        conn=conn,
        qr_data_list=full_qr,
        _printer=_printer,
    )
    if not ok:
        return False

    # 7. Mark tasks printed — including summary-slip tasks, so they stay in the
    #    evening check-in keyboard (driven by get_printed_today).
    for t in due_today + escalated + task_batch + summary_tasks:
        if t.id:
            mark_task_printed(conn, t.id, 'morning')

    # 8. Overflow notification (printed tasks won't overflow)
    printed_ids = (
        due_today_ids
        | {t.id for t in escalated if t.id}
        | {t.id for t in task_batch if t.id}
        | {t.id for t in summary_tasks if t.id}
    )
    overflow = _overflow_tasks(backlog, printed_ids)
    if overflow:
        logger.info(f'morning: {len(overflow)} overflow task(s) — notifying')
        _notify_overflow(overflow)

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
