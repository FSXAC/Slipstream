"""Task management command handler — /task.

Supports NL escalation, deferral, cancellation, renaming, and info lookup.
"""
import asyncio
from datetime import date, datetime, timedelta
from typing import Optional

from loguru import logger
from telegram import Update
from telegram.ext import ContextTypes

from agents.nl_config import parse_task_command
from agents.scorer import score_priority
from bot.security import authorized
from db.init import get_connection
from db.models import Task
from db.queries import (
    get_task,
    list_tasks_by_status,
    update_task_due_date,
    update_task_priority,
    update_task_status,
    update_task_title,
)

_ACTIVE_STATUSES = ('backlog', 'printed')


def _find_task(conn, name: str) -> Optional[Task]:
    """Case-insensitive substring match across backlog + printed tasks.

    Returns the task if exactly one match; None if zero or ambiguous.
    """
    name_lower = name.lower()
    candidates = []
    for status in _ACTIVE_STATUSES:
        candidates.extend(list_tasks_by_status(conn, status))

    exact = [t for t in candidates if t.title.lower() == name_lower]
    if len(exact) == 1:
        return exact[0]

    matches = [t for t in candidates if name_lower in t.title.lower()]
    return matches[0] if len(matches) == 1 else None


def _ambiguous_reply(conn, name: str) -> str:
    """List matching tasks when the name is ambiguous."""
    name_lower = name.lower()
    candidates = []
    for status in _ACTIVE_STATUSES:
        candidates.extend(list_tasks_by_status(conn, status))
    matches = [t for t in candidates if name_lower in t.title.lower()]
    lines = [f"Multiple tasks match *{name}* — be more specific:"]
    for t in matches[:6]:
        lines.append(f"• {t.title}")
    return "\n".join(lines)


def _fmt_date(dt) -> str:
    if dt is None:
        return "none"
    d = dt.date() if isinstance(dt, datetime) else dt
    delta = (d - date.today()).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    if delta < 0:
        return f"{d.strftime('%b %-d')} (overdue {-delta}d)"
    return d.strftime('%b %-d')


@authorized
async def task_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    raw = update.message.text or ''
    parts = raw.split(None, 1)
    text = parts[1].strip() if len(parts) > 1 else ''

    if not text:
        await update.message.reply_text(
            "*Task management*\n\n"
            "`/task urgent call dentist` — highest priority\n"
            "`/task boost model kit session` — moderate bump\n"
            "`/task snooze pay tax 2 weeks` — defer 14 days\n"
            "`/task due call dentist friday` — set due date\n"
            "`/task cancel model kit session` — remove from backlog\n"
            "`/task rename old title → new title` — rename\n"
            "`/task info call dentist` — show details",
            parse_mode="Markdown",
        )
        return

    today = date.today()
    parsed = await asyncio.to_thread(parse_task_command, text, today)
    if not parsed:
        await update.message.reply_text(
            "Couldn't parse that. Try:\n"
            "`/task urgent call dentist`\n"
            "`/task snooze pay tax 2 weeks`\n"
            "`/task cancel model kit`",
            parse_mode="Markdown",
        )
        return

    action = parsed.get("action", "")
    task_name = parsed.get("task_name", "")
    value = parsed.get("value")

    conn = get_connection()
    try:
        task = _find_task(conn, task_name)
        if task is None:
            # Check if ambiguous
            name_lower = task_name.lower()
            candidates = []
            for status in _ACTIVE_STATUSES:
                candidates.extend(list_tasks_by_status(conn, status))
            matches = [t for t in candidates if name_lower in t.title.lower()]
            if len(matches) > 1:
                reply = _ambiguous_reply(conn, task_name)
            else:
                reply = f"No active task matching *{task_name}* found."
            await update.message.reply_text(reply, parse_mode="Markdown")
            return

        if action == "urgent":
            update_task_priority(conn, task.id, 10.0)
            conn.commit()
            logger.info(f'task_cmd: urgent — {task.title!r}')
            await update.message.reply_text(
                f"*{task.title}* marked urgent — priority set to 10.0",
                parse_mode="Markdown",
            )

        elif action == "boost":
            current = task.priority_score or 0.0
            new_score = current + 3.0
            update_task_priority(conn, task.id, new_score)
            conn.commit()
            logger.info(f'task_cmd: boost — {task.title!r} {current:.1f} → {new_score:.1f}')
            await update.message.reply_text(
                f"*{task.title}* boosted: {current:.1f} → {new_score:.1f}",
                parse_mode="Markdown",
            )

        elif action == "snooze":
            days = int(value) if value else 7
            new_due = datetime.combine(today + timedelta(days=days), datetime.min.time())
            update_task_due_date(conn, task.id, new_due)
            # Re-score with new due date so priority drops immediately
            task.due_date = new_due
            update_task_priority(conn, task.id, score_priority(task, today))
            conn.commit()
            logger.info(f'task_cmd: snooze {days}d — {task.title!r}')
            await update.message.reply_text(
                f"*{task.title}* snoozed — due {_fmt_date(new_due.date())}",
                parse_mode="Markdown",
            )

        elif action == "due":
            if not value:
                await update.message.reply_text("Couldn't parse the date. Try: `/task due call dentist friday`", parse_mode="Markdown")
                return
            try:
                due_date = datetime.strptime(value, "%Y-%m-%d")
            except ValueError:
                await update.message.reply_text(f"Couldn't parse date `{value}`.", parse_mode="Markdown")
                return
            update_task_due_date(conn, task.id, due_date)
            task.due_date = due_date
            update_task_priority(conn, task.id, score_priority(task, today))
            conn.commit()
            logger.info(f'task_cmd: due {value} — {task.title!r}')
            await update.message.reply_text(
                f"*{task.title}* — due date set to {_fmt_date(due_date.date())}",
                parse_mode="Markdown",
            )

        elif action == "cancel":
            update_task_status(conn, task.id, "cancelled")
            conn.commit()
            logger.info(f'task_cmd: cancel — {task.title!r}')
            await update.message.reply_text(
                f"*{task.title}* cancelled.",
                parse_mode="Markdown",
            )

        elif action == "rename":
            if not value:
                await update.message.reply_text("Couldn't parse the new title.", parse_mode="Markdown")
                return
            old_title = task.title
            update_task_title(conn, task.id, value)
            conn.commit()
            logger.info(f'task_cmd: rename — {old_title!r} → {value!r}')
            await update.message.reply_text(
                f"Renamed: *{old_title}* → *{value}*",
                parse_mode="Markdown",
            )

        elif action == "info":
            score = task.priority_score
            score_str = f"{score:.1f}" if score is not None else "unscored"
            due_str = _fmt_date(task.due_date) if task.due_date else "none"
            constraint_str = task.constraints.get("note", "") if task.constraints else "none"
            lines = [
                f"*{task.title}*",
                f"Status: {task.status}",
                f"Priority: {score_str}",
                f"Due: {due_str}",
                f"Energy: {task.energy_score or 'unscored'}",
                f"Carried over: {task.carryover_count}×",
            ]
            if constraint_str and constraint_str != "none":
                lines.append(f"Constraint: {constraint_str}")
            await update.message.reply_text("\n".join(lines), parse_mode="Markdown")

        else:
            await update.message.reply_text(
                f"Unknown action `{action}`.", parse_mode="Markdown"
            )

    finally:
        conn.close()
