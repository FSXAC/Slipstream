"""Recurring task management command handler — /recurring."""
import asyncio
import calendar
import re
from datetime import date, datetime, timedelta
from typing import Optional

from loguru import logger
from telegram import Update
from telegram.ext import ContextTypes

from agents.nl_config import parse_recurring_command
from bot.security import authorized
from db.init import get_connection
from db.models import Recurring
from db.queries import (
    create_recurring,
    get_recurring,
    list_active_recurring,
    mark_recurring_completed,
)


# ── Recurrence helpers ────────────────────────────────────────────────────────

def advance_due(current: datetime, recurrence: str) -> datetime:
    """Return the next due date after completing a recurring item."""
    r = recurrence.lower()
    if r == 'daily':
        return current + timedelta(days=1)
    if r == 'weekly':
        return current + timedelta(weeks=1)
    if r == 'monthly':
        m = current.month + 1
        y = current.year
        if m > 12:
            m, y = 1, y + 1
        last_day = calendar.monthrange(y, m)[1]
        return current.replace(year=y, month=m, day=min(current.day, last_day))
    if r == 'yearly':
        try:
            return current.replace(year=current.year + 1)
        except ValueError:  # Feb 29 in a non-leap year
            return current.replace(year=current.year + 1, day=28)
    # "every N days/weeks/months"
    m_pat = re.match(r'every[_ ](\d+)[_ ](day|week|month)', r)
    if m_pat:
        n = int(m_pat.group(1))
        unit = m_pat.group(2)
        if unit == 'day':
            return current + timedelta(days=n)
        if unit == 'week':
            return current + timedelta(weeks=n)
        if unit == 'month':
            total_months = current.month + n - 1
            y = current.year + total_months // 12
            mo = (total_months % 12) + 1
            last_day = calendar.monthrange(y, mo)[1]
            return current.replace(year=y, month=mo, day=min(current.day, last_day))
    return current + timedelta(days=30)  # safe fallback


def _recurrence_label(recurrence: str) -> str:
    labels = {
        'daily': 'daily',
        'weekly': 'weekly',
        'monthly': 'monthly',
        'yearly': 'yearly',
    }
    return labels.get(recurrence.lower(), recurrence)


# ── Name lookup ───────────────────────────────────────────────────────────────

def _find_recurring(conn, name: str) -> Optional[Recurring]:
    """Case-insensitive substring match among active recurring items."""
    all_items = list_active_recurring(conn)
    name_lower = name.lower()
    # Exact match first
    exact = [r for r in all_items if r.name.lower() == name_lower]
    if exact:
        return exact[0]
    # Substring fallback — only if unambiguous
    matches = [r for r in all_items if name_lower in r.name.lower()]
    return matches[0] if len(matches) == 1 else None


# ── Sub-actions ───────────────────────────────────────────────────────────────

async def _list_recurring(update: Update) -> None:
    conn = get_connection()
    try:
        items = list_active_recurring(conn)
    finally:
        conn.close()

    if not items:
        await update.message.reply_text(
            "No recurring tasks yet. Try: `/recurring add pay credit card every month`",
            parse_mode="Markdown",
        )
        return

    today = date.today()
    lines = [f"*Recurring* ({len(items)} active)"]
    for item in items:
        due = item.due_date.date() if isinstance(item.due_date, datetime) else item.due_date
        delta = (due - today).days
        if delta < 0:
            due_str = f"overdue ({-delta}d)"
        elif delta == 0:
            due_str = "due today"
        elif delta == 1:
            due_str = "due tomorrow"
        else:
            due_str = f"due {due.strftime('%b %-d')}"
        freq = _recurrence_label(item.recurrence)
        lines.append(f"• {item.name} — {freq}, {due_str}")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def _add_recurring(update: Update, parsed: dict) -> None:
    name = parsed.get("name", "").strip()
    prints_as = parsed.get("prints_as", name).strip() or name
    recurrence = parsed.get("recurrence", "").strip()
    advance_days = parsed.get("advance_days", 7)
    due_date_str = parsed.get("due_date", "")
    priority = parsed.get("priority", "medium")

    if not name or not recurrence or not due_date_str:
        await update.message.reply_text(
            "I need a name, recurrence, and due date. Try:\n"
            "`/recurring add pay credit card every month`",
            parse_mode="Markdown",
        )
        return

    try:
        due_date = datetime.fromisoformat(due_date_str)
    except ValueError:
        await update.message.reply_text(
            f"Couldn't parse due date `{due_date_str}`. Use YYYY-MM-DD format.",
            parse_mode="Markdown",
        )
        return

    conn = get_connection()
    try:
        item = Recurring(
            name=name,
            prints_as=prints_as[:30],
            due_date=due_date,
            recurrence=recurrence,
            advance_days=int(advance_days),
            priority=priority,
        )
        with conn:
            create_recurring(conn, item)
    finally:
        conn.close()

    due_str = due_date.strftime('%b %-d')
    freq = _recurrence_label(recurrence)
    logger.info(f"recurring added: {item.id} — {name!r} {freq}")
    await update.message.reply_text(
        f"Added *{name}* — {freq}, next due {due_str}",
        parse_mode="Markdown",
    )


async def _done_recurring(update: Update, name: str) -> None:
    conn = get_connection()
    try:
        item = _find_recurring(conn, name)
        if not item:
            await update.message.reply_text(
                f"No active recurring task found matching *{name}*.",
                parse_mode="Markdown",
            )
            return
        next_due = advance_due(item.due_date, item.recurrence)
        with conn:
            mark_recurring_completed(conn, item.id, next_due)
    finally:
        conn.close()

    next_str = next_due.strftime('%b %-d')
    logger.info(f"recurring done: {item.id} — {item.name!r}, next due {next_str}")
    await update.message.reply_text(
        f"Marked *{item.name}* done ✓ — next due {next_str}",
        parse_mode="Markdown",
    )


async def _pause_recurring(update: Update, name: str) -> None:
    conn = get_connection()
    try:
        item = _find_recurring(conn, name)
        if not item:
            await update.message.reply_text(
                f"No active recurring task found matching *{name}*.",
                parse_mode="Markdown",
            )
            return
        with conn:
            conn.execute("UPDATE recurring SET active = 0 WHERE id = ?", (item.id,))
    finally:
        conn.close()
    logger.info(f"recurring paused: {item.id} — {item.name!r}")
    await update.message.reply_text(f"Paused *{item.name}*.", parse_mode="Markdown")


async def _resume_recurring(update: Update, name: str) -> None:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM recurring WHERE lower(name) LIKE ?",
            (f"%{name.lower()}%",),
        ).fetchall()
        if not rows:
            await update.message.reply_text(
                f"No recurring task found matching *{name}*.",
                parse_mode="Markdown",
            )
            return
        row = rows[0]
        with conn:
            conn.execute("UPDATE recurring SET active = 1 WHERE id = ?", (row["id"],))
        item_name = row["name"]
    finally:
        conn.close()
    logger.info(f"recurring resumed: {row['id']} — {item_name!r}")
    await update.message.reply_text(f"Resumed *{item_name}*.", parse_mode="Markdown")


async def _remove_recurring(update: Update, name: str) -> None:
    conn = get_connection()
    try:
        item = _find_recurring(conn, name)
        if not item:
            await update.message.reply_text(
                f"No active recurring task found matching *{name}*.",
                parse_mode="Markdown",
            )
            return
        with conn:
            conn.execute("UPDATE recurring SET active = 0 WHERE id = ?", (item.id,))
    finally:
        conn.close()
    logger.info(f"recurring removed (deactivated): {item.id} — {item.name!r}")
    await update.message.reply_text(f"Removed *{item.name}*.", parse_mode="Markdown")


# ── Main handler ──────────────────────────────────────────────────────────────

@authorized
async def recurring_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    raw = update.message.text or ''
    parts = raw.split(None, 1)
    text = parts[1].strip() if len(parts) > 1 else ''

    if not text:
        await _list_recurring(update)
        return

    today = date.today()
    parsed = await asyncio.to_thread(parse_recurring_command, text, today)
    if not parsed:
        await update.message.reply_text(
            "Couldn't parse that. Try:\n"
            "`/recurring add pay credit card every month`\n"
            "`/recurring done pay credit card`\n"
            "`/recurring pause pay credit card`",
            parse_mode="Markdown",
        )
        return

    action = parsed.get("action", "list")
    name = parsed.get("name", "")

    if action == "list":
        await _list_recurring(update)
    elif action == "add":
        await _add_recurring(update, parsed)
    elif action == "done":
        await _done_recurring(update, name)
    elif action == "pause":
        await _pause_recurring(update, name)
    elif action == "resume":
        await _resume_recurring(update, name)
    elif action in ("remove", "delete"):
        await _remove_recurring(update, name)
    else:
        await update.message.reply_text(f"Unknown action: `{action}`", parse_mode="Markdown")
