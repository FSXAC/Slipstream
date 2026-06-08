"""Bot command handlers — /ping, /list, /shop, /help, /version."""
from datetime import date

from loguru import logger
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from bot.security import authorized
from config.settings import BOT_VERSION
from db.init import get_connection
from db.queries import list_tasks_by_status, list_unpurchased

_LIST_LIMIT = 10


@authorized
async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.info(f'/ping user_id={update.effective_user.id}')
    await update.message.reply_text("pong 🏓")


@authorized
async def list_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conn = get_connection()
    try:
        tasks = list_tasks_by_status(conn, "backlog")
    finally:
        conn.close()

    logger.info(f'/list user_id={update.effective_user.id} results={len(tasks)}')
    if not tasks:
        await update.message.reply_text("Backlog is empty. Send me a task to add one.")
        return

    today = date.today()
    lines = [f"📋 *Backlog* ({len(tasks)} task{'s' if len(tasks) != 1 else ''})"]

    for i, task in enumerate(tasks[:_LIST_LIMIT], 1):
        line = f"{i}. {task.title}"
        if task.due_date:
            delta = (task.due_date.date() - today).days
            if delta == 0:
                line += " — due *today*"
            elif delta == 1:
                line += " — due tomorrow"
            elif delta < 0:
                line += f" — *overdue* ({-delta}d)"
            elif delta <= 7:
                line += f" — due in {delta}d"
        if task.constraints:
            line += " ⚠️"
        lines.append(line)

    if len(tasks) > _LIST_LIMIT:
        lines.append(f"_…and {len(tasks) - _LIST_LIMIT} more_")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


@authorized
async def shopping_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conn = get_connection()
    try:
        items = list_unpurchased(conn)
    finally:
        conn.close()

    logger.info(f'/shop user_id={update.effective_user.id} results={len(items)}')
    if not items:
        await update.message.reply_text(
            "Shopping list is empty.\n"
            "Add items with: `shopping: oat milk`",
            parse_mode="Markdown",
        )
        return

    lines = [f"🛒 *Shopping list* ({len(items)} item{'s' if len(items) != 1 else ''})"]
    for item in items:
        lines.append(f"○ {item.title}")

    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("🖨 Print & clear", callback_data="shop_print"),
    ]])
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown", reply_markup=kb)


@authorized
async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.info(f'/help user_id={update.effective_user.id}')
    text = (
        "*Slipstream*\n\n"
        "*Commands*\n"
        "/list — show your backlog\n"
        "/shop — show shopping list\n"
        "/ping — check the bot is alive\n"
        "/version — show the bot version\n"
        "/help — show this message\n\n"
        "*Capture*\n"
        "Send any message to add a task to your backlog.\n"
        "Prefix with `shopping:` to add to your shopping list.\n"
        "Prefix with `print:` to immediately print an IF TIME slip.\n\n"
        "_Example:_ `Call the dentist`\n"
        "_Example:_ `shopping: oat milk`\n"
        "_Example:_ `print: model kit session`"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


@authorized
async def version(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.info(f'/version user_id={update.effective_user.id}')
    await update.message.reply_text(f"Slipstream bot version {BOT_VERSION}")
