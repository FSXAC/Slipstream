"""Free-text message handler — task and shopping item capture."""
import asyncio

from loguru import logger
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from agents.triage import check_duplicate, decompose_task, detect_constraints, score_energy
from bot.security import authorized
from db.init import get_connection
from db.models import Task
from db.queries import add_shopping_item, create_task, get_task, list_tasks_by_status, update_task_constraints, update_task_energy, update_task_status

SHOPPING_PREFIX = "shopping:"
PRINT_PREFIX = "print:"


@authorized
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text.strip()

    if text.lower().startswith(SHOPPING_PREFIX):
        await _add_shopping(update, text[len(SHOPPING_PREFIX):].strip())
    elif text.lower().startswith(PRINT_PREFIX):
        await _print_ondemand(update, text[len(PRINT_PREFIX):].strip())
    else:
        await _add_task(update, text)


async def _add_task(update: Update, text: str) -> None:
    if not text:
        return

    # Save as inbox first so capture is never blocked by triage
    task = Task(title=text, source="telegram", status="inbox")
    conn = get_connection()
    try:
        with conn:
            create_task(conn, task)
    finally:
        conn.close()

    # Run triage off the event loop — all fall back gracefully on API failure
    energy, minutes = await asyncio.to_thread(score_energy, text)
    subtask_titles = await asyncio.to_thread(decompose_task, text)
    constraints = await asyncio.to_thread(detect_constraints, text)

    # Score each subtask's energy concurrently before the DB write
    subtask_scores: list[tuple] = []
    if subtask_titles:
        subtask_scores = list(await asyncio.gather(
            *[asyncio.to_thread(score_energy, t) for t in subtask_titles]
        ))

    conn = get_connection()
    try:
        with conn:
            if energy is not None:
                update_task_energy(conn, task.id, energy, minutes)
            if constraints is not None:
                update_task_constraints(conn, task.id, constraints)

            if subtask_titles:
                # Cancel the parent (replaced by subtasks) so it never prints
                update_task_status(conn, task.id, "cancelled")
                subtasks = [
                    Task(title=t, source="telegram", status="backlog", parent_id=task.id)
                    for t in subtask_titles
                ]
                for i, st in enumerate(subtasks):
                    create_task(conn, st)
                    e, m = subtask_scores[i] if i < len(subtask_scores) else (None, None)
                    if e is not None:
                        update_task_energy(conn, st.id, e, m)
    finally:
        conn.close()

    if subtask_titles:
        parts = "\n".join(f"{i}. {t}" for i, t in enumerate(subtask_titles, 1))
        logger.info(f"Task decomposed: {task.id} — {task.title!r} → {len(subtask_titles)} subtasks")
        await update.message.reply_text(
            f"Broken into {len(subtask_titles)} tasks:\n{parts}",
        )
        return

    # Atomic task — check for duplicates against current backlog
    conn = get_connection()
    try:
        backlog = list_tasks_by_status(conn, 'backlog')
    finally:
        conn.close()

    is_dup, dup_id = await asyncio.to_thread(check_duplicate, text, backlog)

    if is_dup and dup_id:
        # Stash dup_id in user_data; task stays in inbox pending user decision.
        # Two UUIDs would exceed the 64-byte callback_data limit, so only new_id
        # goes in the button data and dup_id is retrieved from user_data on callback.
        context.user_data[f"dedup_{task.id}"] = dup_id

        conn = get_connection()
        try:
            dup_task = get_task(conn, dup_id)
        finally:
            conn.close()

        dup_title = dup_task.title if dup_task else "existing task"
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("Merge (keep existing)", callback_data=f"dedup:merge:{task.id}"),
            InlineKeyboardButton("Keep both", callback_data=f"dedup:keep:{task.id}"),
            InlineKeyboardButton("Replace", callback_data=f"dedup:replace:{task.id}"),
        ]])
        logger.info(f"Duplicate detected: {task.id!r} ~ {dup_id!r}")
        await update.message.reply_text(
            f"Similar to existing: *{dup_title}*\n\nWhat should I do?",
            parse_mode="Markdown",
            reply_markup=kb,
        )
        return

    # No duplicate — promote to backlog
    conn = get_connection()
    try:
        with conn:
            update_task_status(conn, task.id, "backlog")
    finally:
        conn.close()

    mins_str = f" · ~{minutes}m" if minutes is not None else ""
    energy_str = f"⚡ energy {energy}{mins_str}" if energy is not None else "⚡ energy TBD"
    logger.info(f"Task captured: {task.id} — {task.title!r} (energy={energy}{mins_str})")
    await update.message.reply_text(
        f"Got it: *{task.title}*\n{energy_str}",
        parse_mode="Markdown",
    )


async def _print_ondemand(update: Update, text: str) -> None:
    if not text:
        await update.message.reply_text("What task should I print?")
        return

    from agents.ondemand import print_ondemand
    from agents.printer import check_reachable

    if not check_reachable():
        logger.error('capture: on-demand print — printer not reachable')
        await update.message.reply_text(
            "Printer not reachable. Task not saved — try again when the printer is connected."
        )
        return

    conn = get_connection()
    try:
        ok, task = print_ondemand(text, conn)
        conn.commit()
    finally:
        conn.close()

    if ok:
        logger.info(f"On-demand print: {task.id} — {task.title!r}")
        await update.message.reply_text(
            f"🖨 Printed: *{task.title}*",
            parse_mode="Markdown",
        )
    else:
        await update.message.reply_text("Print failed — task saved but slip did not come out.")


async def _add_shopping(update: Update, text: str) -> None:
    if not text:
        await update.message.reply_text("What should I add to the shopping list?")
        return

    conn = get_connection()
    try:
        with conn:
            item = add_shopping_item(conn, text)
    finally:
        conn.close()

    logger.info(f"Shopping item added: {item.id} — {item.title!r}")
    await update.message.reply_text(f"Added to shopping list: *{item.title}*", parse_mode="Markdown")
