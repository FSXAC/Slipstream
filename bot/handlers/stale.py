"""Stale task review callback handler — resolves Keep / Delete on aged backlog tasks."""
from loguru import logger
from telegram import Update
from telegram.ext import ContextTypes

from bot.security import authorized
from db.init import get_connection
from db.queries import get_task, reset_task_age, update_task_status


@authorized
async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    parts = query.data.split(":", 2)  # stale:action:task_id
    if len(parts) != 3:
        return
    _, action, task_id = parts

    conn = get_connection()
    try:
        with conn:
            task = get_task(conn, task_id)
            if task is None:
                await query.edit_message_text("Task no longer exists.")
                return
            if action == "keep":
                reset_task_age(conn, task_id)
                logger.info(f"stale.keep: {task_id!r} — age reset")
                await query.edit_message_text(
                    f"Kept: *{task.title}* — age reset.",
                    parse_mode="Markdown",
                )
            elif action == "delete":
                update_task_status(conn, task_id, "cancelled")
                logger.info(f"stale.delete: {task_id!r} — cancelled")
                await query.edit_message_text(
                    f"Deleted: *{task.title}*",
                    parse_mode="Markdown",
                )
            else:
                await query.edit_message_text("Unknown action.")
    finally:
        conn.close()
