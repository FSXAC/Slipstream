"""Deduplication callback handler — resolves user choice after a duplicate is detected."""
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

    parts = query.data.split(":", 2)  # dedup:action:new_id
    if len(parts) != 3:
        return
    _, action, new_id = parts

    # dup_id was stashed in user_data to stay within the 64-byte callback_data limit
    dup_id = (context.user_data or {}).get(f"dedup_{new_id}")

    conn = get_connection()
    try:
        with conn:
            new_task = get_task(conn, new_id)
            if new_task is None:
                await query.edit_message_text("Task no longer exists.")
                return

            if action == "keep":
                update_task_status(conn, new_id, "backlog")
                logger.info(f"dedup.keep: {new_id!r} — both tasks kept")
                await query.edit_message_text(
                    f"Both tasks kept.\n*{new_task.title}* added to backlog.",
                    parse_mode="Markdown",
                )

            elif action == "merge":
                update_task_status(conn, new_id, "cancelled")
                dup_task = get_task(conn, dup_id) if dup_id else None
                dup_title = dup_task.title if dup_task else "existing task"
                logger.info(f"dedup.merge: {new_id!r} cancelled — {dup_id!r} kept")
                await query.edit_message_text(
                    f"Merged — *{dup_title}* stays in backlog.",
                    parse_mode="Markdown",
                )

            elif action == "replace":
                if not dup_id:
                    # Bot restarted and lost user_data — can't safely replace
                    await query.edit_message_text(
                        "Session expired — can't replace. Use Keep both to add this task.",
                    )
                    return
                update_task_status(conn, dup_id, "cancelled")
                update_task_status(conn, new_id, "backlog")
                logger.info(f"dedup.replace: {dup_id!r} cancelled, {new_id!r} promoted")
                await query.edit_message_text(
                    f"Replaced — *{new_task.title}* is now the active task.",
                    parse_mode="Markdown",
                )

            else:
                await query.edit_message_text("Unknown action.")
    finally:
        conn.close()

    if context.user_data is not None:
        context.user_data.pop(f"dedup_{new_id}", None)
