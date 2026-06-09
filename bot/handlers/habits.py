"""Habit management command handler — /habit."""
import asyncio
from datetime import date, datetime
from typing import Optional

from loguru import logger
from telegram import Update
from telegram.ext import ContextTypes

from agents.habit_tracker import get_progress, get_window_start, is_quota_met
from agents.nl_config import parse_habit_command
from agents.triage import score_energy
from bot.security import authorized
from config.settings import DEFAULT_HABIT_ENERGY
from db.init import get_connection
from db.models import Habit
from db.queries import (
    count_completions_in_window,
    count_developing_habits,
    create_habit,
    deactivate_habit,
    get_habit_by_name,
    list_active_habits,
    log_completion,
    update_habit,
    update_habit_stage,
)


# ── Window helpers ────────────────────────────────────────────────────────────

def _progress_str(done: int, quota: int, window: str) -> str:
    label = 'this week' if window == 'week' else 'this month'
    return f"{done}/{quota} {label}"


# ── Name lookup ───────────────────────────────────────────────────────────────

def _find_habit(conn, name: str) -> Optional[Habit]:
    """Case-insensitive exact match, then substring match among active habits."""
    habit = get_habit_by_name(conn, name)
    if habit and habit.active:
        return habit
    # Substring fallback — only if exactly one match
    all_habits = list_active_habits(conn)
    name_lower = name.lower()
    matches = [h for h in all_habits if name_lower in h.name.lower()]
    return matches[0] if len(matches) == 1 else None


# ── Sub-actions ───────────────────────────────────────────────────────────────

async def _list_habits(update: Update) -> None:
    conn = get_connection()
    try:
        habits = list_active_habits(conn)
        today = date.today()
        if not habits:
            await update.message.reply_text(
                "No habits yet. Try: `/habit add meditate 5×/week`",
                parse_mode="Markdown",
            )
            return
        dev_count = sum(1 for h in habits if h.stage == 'developing')
        maint_count = len(habits) - dev_count
        lines = [f"*Habits* — {dev_count} developing · {maint_count} maintaining"]
        for h in habits:
            done, quota = get_progress(conn, h, today)
            freq = f"{h.quota}×/{h.window}"
            stage_marker = '[*] ' if h.stage == 'developing' else '○ '
            lines.append(f"• {stage_marker}{h.name} — {freq} ({done}/{h.quota})")
    finally:
        conn.close()
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def _add_habit(update: Update, parsed: dict) -> None:
    from config.settings import HABIT_MAX_DEVELOPING
    name = parsed.get("name", "").strip()
    prints_as = parsed.get("prints_as", name).strip() or name
    quota = parsed.get("quota")
    window = parsed.get("window", "week")
    preferred_days = parsed.get("preferred_days") or []

    if not name or not quota:
        await update.message.reply_text(
            "I need a name and a quota. Try: `/habit add meditate 5×/week`",
            parse_mode="Markdown",
        )
        return

    conn = get_connection()
    try:
        existing = get_habit_by_name(conn, name)
        if existing:
            await update.message.reply_text(
                f"*{existing.name}* already exists ({existing.quota}×/{existing.window}).",
                parse_mode="Markdown",
            )
            return

        dev_count = count_developing_habits(conn)
        if dev_count >= HABIT_MAX_DEVELOPING:
            await update.message.reply_text(
                f"You already have {dev_count} habits in development (max {HABIT_MAX_DEVELOPING}). "
                f"Graduate one first: `/habit graduate <name>`",
                parse_mode="Markdown",
            )
            return

        energy, _ = await asyncio.to_thread(score_energy, name)
        habit = Habit(
            name=name,
            prints_as=prints_as[:30],
            quota=int(quota),
            window=window,
            preferred_days=preferred_days,
            energy_score=energy if energy is not None else DEFAULT_HABIT_ENERGY,
        )
        with conn:
            create_habit(conn, habit)
    finally:
        conn.close()

    freq = f"{quota}×/{window}"
    logger.info(f"habit added: {habit.id} — {name!r} {freq}")
    await update.message.reply_text(
        f"Added *{name}* — {freq}",
        parse_mode="Markdown",
    )


async def _pause_habit(update: Update, name: str) -> None:
    conn = get_connection()
    try:
        habit = _find_habit(conn, name)
        if not habit:
            await update.message.reply_text(f"No active habit found matching *{name}*.", parse_mode="Markdown")
            return
        with conn:
            deactivate_habit(conn, habit.id)
    finally:
        conn.close()
    logger.info(f"habit paused: {habit.id} — {habit.name!r}")
    await update.message.reply_text(f"Paused *{habit.name}*.", parse_mode="Markdown")


async def _resume_habit(update: Update, name: str) -> None:
    conn = get_connection()
    try:
        # Resume may target an inactive habit — search all, not just active
        all_rows = conn.execute(
            "SELECT * FROM habits WHERE lower(name) LIKE ?", (f"%{name.lower()}%",)
        ).fetchall()
        if not all_rows:
            await update.message.reply_text(f"No habit found matching *{name}*.", parse_mode="Markdown")
            return
        row = all_rows[0]
        habit_id = row["id"]
        habit_name = row["name"]
        with conn:
            conn.execute("UPDATE habits SET active = 1 WHERE id = ?", (habit_id,))
    finally:
        conn.close()
    logger.info(f"habit resumed: {habit_id} — {habit_name!r}")
    await update.message.reply_text(f"Resumed *{habit_name}*.", parse_mode="Markdown")


async def _remove_habit(update: Update, name: str) -> None:
    conn = get_connection()
    try:
        habit = _find_habit(conn, name)
        if not habit:
            await update.message.reply_text(f"No active habit found matching *{name}*.", parse_mode="Markdown")
            return
        with conn:
            deactivate_habit(conn, habit.id)
    finally:
        conn.close()
    logger.info(f"habit removed (deactivated): {habit.id} — {habit.name!r}")
    await update.message.reply_text(f"Removed *{habit.name}*.", parse_mode="Markdown")


async def _done_habit(update: Update, name: str) -> None:
    today = date.today()
    conn = get_connection()
    try:
        habit = _find_habit(conn, name)
        if not habit:
            await update.message.reply_text(f"No active habit found matching *{name}*.", parse_mode="Markdown")
            return
        ws = get_window_start(habit, today)
        with conn:
            log_completion(conn, habit.id, window_start=ws)
        done, quota = get_progress(conn, habit, today)
    finally:
        conn.close()

    progress = _progress_str(done, habit.quota, habit.window)
    met = done >= habit.quota
    suffix = " — quota met! 🎯" if met else ""
    logger.info(f"habit completion logged: {habit.id} — {habit.name!r} ({progress})")
    await update.message.reply_text(
        f"Logged *{habit.name}* ✓ ({progress}){suffix}",
        parse_mode="Markdown",
    )


async def _graduate_habit(update: Update, name: str) -> None:
    from datetime import datetime
    conn = get_connection()
    try:
        habit = _find_habit(conn, name)
        if not habit:
            await update.message.reply_text(
                f"No active habit found matching *{name}*.", parse_mode="Markdown"
            )
            return
        if habit.stage == 'maintaining':
            await update.message.reply_text(
                f"*{habit.name}* is already maintaining.", parse_mode="Markdown"
            )
            return
        promoted_at = datetime.now().isoformat()
        with conn:
            update_habit_stage(conn, habit.id, 'maintaining', promoted_at=promoted_at)
    finally:
        conn.close()
    logger.info(f"habit graduated: {habit.id} — {habit.name!r}")
    await update.message.reply_text(
        f"Graduated *{habit.name}* to maintaining ✓",
        parse_mode="Markdown",
    )


@authorized
async def habit_grad_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle habit_grad:<action>:<habit_id> inline button callbacks."""
    query = update.callback_query
    await query.answer()
    parts = (query.data or '').split(':')
    if len(parts) != 3 or parts[0] != 'habit_grad':
        return
    action, habit_id = parts[1], parts[2]
    if action != 'graduate':
        return

    from datetime import datetime
    conn = get_connection()
    try:
        from db.queries import get_habit
        habit = get_habit(conn, habit_id)
        if not habit:
            await query.edit_message_text("Habit not found.")
            return
        if habit.stage == 'maintaining':
            await query.edit_message_text(f"*{habit.name}* is already maintaining.", parse_mode="Markdown")
            return
        promoted_at = datetime.now().isoformat()
        with conn:
            update_habit_stage(conn, habit.id, 'maintaining', promoted_at=promoted_at)
    finally:
        conn.close()
    logger.info(f"habit graduated via button: {habit_id} — {habit.name!r}")
    await query.edit_message_text(
        f"Graduated *{habit.name}* to maintaining ✓",
        parse_mode="Markdown",
    )


# ── Main handler ──────────────────────────────────────────────────────────────

@authorized
async def habit_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    raw = update.message.text or ''
    parts = raw.split(None, 1)
    text = parts[1].strip() if len(parts) > 1 else ''

    if not text:
        await _list_habits(update)
        return

    parsed = await asyncio.to_thread(parse_habit_command, text)
    if not parsed:
        await update.message.reply_text(
            "Couldn't parse that. Try:\n"
            "`/habit add meditate 5×/week`\n"
            "`/habit done meditate`\n"
            "`/habit pause meditate`",
            parse_mode="Markdown",
        )
        return

    action = parsed.get("action", "list")
    name = parsed.get("name", "")

    if action == "list":
        await _list_habits(update)
    elif action == "add":
        await _add_habit(update, parsed)
    elif action == "pause":
        await _pause_habit(update, name)
    elif action == "resume":
        await _resume_habit(update, name)
    elif action in ("remove", "delete"):
        await _remove_habit(update, name)
    elif action == "done":
        await _done_habit(update, name)
    elif action == "graduate":
        await _graduate_habit(update, name)
    else:
        await update.message.reply_text(f"Unknown action: `{action}`", parse_mode="Markdown")
