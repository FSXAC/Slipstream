"""Free-text message handler — task and shopping item capture."""
from loguru import logger
from telegram import Update
from telegram.ext import ContextTypes

from bot.security import authorized
from db.init import get_connection
from db.models import Task
from db.queries import add_shopping_item, create_task

SHOPPING_PREFIX = "shopping:"


@authorized
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text.strip()

    if text.lower().startswith(SHOPPING_PREFIX):
        await _add_shopping(update, text[len(SHOPPING_PREFIX):].strip())
    else:
        await _add_task(update, text)


async def _add_task(update: Update, text: str) -> None:
    if not text:
        return

    task = Task(title=text, source="telegram", status="backlog")
    conn = get_connection()
    try:
        with conn:
            create_task(conn, task)
    finally:
        conn.close()

    logger.info(f"Task captured: {task.id} — {task.title!r}")
    await update.message.reply_text(f"Got it — added to backlog: *{task.title}*", parse_mode="Markdown")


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
