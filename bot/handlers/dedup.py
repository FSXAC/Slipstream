"""Deduplication callback handler — handles the "Add as new" escape hatch."""
from loguru import logger
from telegram import Update
from telegram.ext import ContextTypes

from bot.security import authorized
from db.init import get_connection
from db.queries import get_task, update_task_status


@authorized
async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    parts = query.data.split(":", 2)  # dedup:addnew:task_id
    if len(parts) != 3:
        return
    _, action, task_id = parts

    if action != "addnew":
        return

    conn = get_connection()
    try:
        with conn:
            task = get_task(conn, task_id)
            if task is None:
                await query.edit_message_text("Task no longer exists.")
                return
            update_task_status(conn, task_id, "backlog")
        logger.info(f"dedup.addnew: {task_id!r} promoted to backlog")
        await query.edit_message_text(
            f"Added: *{task.title}*",
            parse_mode="Markdown",
        )
    finally:
        conn.close()
