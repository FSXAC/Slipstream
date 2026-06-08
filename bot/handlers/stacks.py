"""Habit stack management command handler — /stack."""
import asyncio
from typing import Optional

from loguru import logger
from telegram import Update
from telegram.ext import ContextTypes

from agents.nl_config import parse_stack_command
from bot.security import authorized
from config.settings import MAX_STACK_LENGTH
from db.init import get_connection
from db.models import Habit, HabitStack
from db.queries import (
    create_habit,
    create_stack,
    deactivate_stack,
    get_habit,
    get_habit_by_name,
    list_active_habits,
    list_active_stacks,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _find_habit_by_name(conn, name: str) -> Optional[Habit]:
    """Case-insensitive exact match, then single-result substring."""
    h = get_habit_by_name(conn, name)
    if h and h.active:
        return h
    name_lower = name.lower()
    matches = [h for h in list_active_habits(conn) if name_lower in h.name.lower()]
    return matches[0] if len(matches) == 1 else None


def _stack_label(conn, stack: HabitStack) -> str:
    """'Meditate → Journal → Stretch'."""
    names = []
    for hid in stack.steps:
        h = get_habit(conn, hid)
        names.append(h.name if h else f"[{hid[:6]}]")
    return " → ".join(names)


# ── Sub-actions ───────────────────────────────────────────────────────────────

async def _list_stacks(update: Update) -> None:
    conn = get_connection()
    try:
        stacks = list_active_stacks(conn)
        if not stacks:
            await update.message.reply_text(
                "No stacks yet. Try: `/stack meditate then journal`",
                parse_mode="Markdown",
            )
            return
        lines = [f"*Habit stacks* ({len(stacks)})"]
        for s in stacks:
            lines.append(f"• {_stack_label(conn, s)}")
    finally:
        conn.close()
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def _create_stack(update: Update, parsed: dict) -> None:
    habit_names = parsed.get("habit_names") or []
    inline_specs = {
        spec["name"]: spec
        for spec in (parsed.get("inline_specs") or [])
        if "name" in spec
    }

    if len(habit_names) < 2:
        await update.message.reply_text(
            "A stack needs at least 2 habits. Try: `/stack meditate then journal`",
            parse_mode="Markdown",
        )
        return
    if len(habit_names) > MAX_STACK_LENGTH:
        await update.message.reply_text(
            f"A stack can have at most {MAX_STACK_LENGTH} habits.",
            parse_mode="Markdown",
        )
        return

    conn = get_connection()
    try:
        habit_ids = []
        created_new = []

        for name in habit_names:
            habit = _find_habit_by_name(conn, name)
            if not habit:
                spec = inline_specs.get(name, {})
                habit = Habit(
                    name=name,
                    prints_as=name[:30],
                    quota=int(spec.get("quota", 5)),
                    window=spec.get("window", "week"),
                )
                with conn:
                    create_habit(conn, habit)
                created_new.append(habit.name)
                logger.info(f"stacks: created habit inline: {habit.id} — {habit.name!r}")
            habit_ids.append(habit.id)

        # Circular check
        if len(set(habit_ids)) < len(habit_ids):
            await update.message.reply_text(
                "A stack can't contain the same habit twice.",
                parse_mode="Markdown",
            )
            return

        stack = HabitStack(
            anchor_type="habit",
            anchor_id=habit_ids[0],
            steps=habit_ids,
        )
        with conn:
            create_stack(conn, stack)

    finally:
        conn.close()

    chain_str = " → ".join(habit_names)
    lines = [f"Stack created: *{chain_str}*"]
    if created_new:
        new_str = ", ".join(f"*{n}*" for n in created_new)
        lines.append(f"New habits added ({5}×/week by default): {new_str}")
        lines.append("Adjust with `/habit` if needed.")
    logger.info(f"stacks: created {stack.id} — {chain_str!r}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def _remove_stack(update: Update, anchor_name: str) -> None:
    if not anchor_name:
        await update.message.reply_text(
            "Which stack? Name the first habit: `/stack remove meditate`",
            parse_mode="Markdown",
        )
        return

    conn = get_connection()
    try:
        stacks = list_active_stacks(conn)
        target = None
        name_lower = anchor_name.lower()

        for s in stacks:
            if not s.steps:
                continue
            first_habit = get_habit(conn, s.steps[0])
            if first_habit and name_lower in first_habit.name.lower():
                target = (s, first_habit.name)
                break

        if not target:
            await update.message.reply_text(
                f"No active stack starting with *{anchor_name}* found.",
                parse_mode="Markdown",
            )
            return

        stack, first_name = target
        label = _stack_label(conn, stack)
        with conn:
            deactivate_stack(conn, stack.id)

    finally:
        conn.close()

    logger.info(f"stacks: removed {stack.id} — {label!r}")
    await update.message.reply_text(f"Removed stack: *{label}*", parse_mode="Markdown")


# ── Main handler ──────────────────────────────────────────────────────────────

@authorized
async def stack_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    raw = update.message.text or ''
    parts = raw.split(None, 1)
    text = parts[1].strip() if len(parts) > 1 else ''

    if not text:
        await _list_stacks(update)
        return

    parsed = await asyncio.to_thread(parse_stack_command, text)
    if not parsed:
        await update.message.reply_text(
            "Couldn't parse that. Try:\n"
            "`/stack meditate then journal`\n"
            "`/stack remove meditate`",
            parse_mode="Markdown",
        )
        return

    action = parsed.get("action", "list")

    if action == "list":
        await _list_stacks(update)
    elif action == "create":
        await _create_stack(update, parsed)
    elif action in ("remove", "delete"):
        await _remove_stack(update, parsed.get("anchor_name", ""))
    else:
        await update.message.reply_text(
            f"Unknown action: `{action}`", parse_mode="Markdown"
        )
