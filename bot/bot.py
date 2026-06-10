"""Slipstream Telegram bot — main entrypoint.

Run with:  python -m bot.bot
Or via launchd daemon once the plist is installed.
"""
import os
import sys

from dotenv import load_dotenv
from loguru import logger
from telegram import Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters

from bot.handlers import capture, carryover, commands, dedup, habit_checkin, habits, photo, recurring, shopping, stacks, stale, task_mgmt
from bot.security import ALLOWED_IDS
from config.log_setup import setup
from db.init import init_db

load_dotenv()


def _check_env() -> str:
    token = os.getenv("TELEGRAM_TOKEN", "").strip()
    if not token:
        logger.error("TELEGRAM_TOKEN is not set. Add it to .env and restart.")
        sys.exit(1)
    if not ALLOWED_IDS:
        logger.error("TELEGRAM_ALLOWED_USER_IDS is not set. Add your Telegram user ID to .env.")
        sys.exit(1)
    return token


def main() -> None:
    setup('bot')
    token = _check_env()

    logger.info("Initialising database...")
    init_db()

    logger.info(f"Starting bot (allowed users: {ALLOWED_IDS})")
    app = Application.builder().token(token).build()

    # Commands
    app.add_handler(CommandHandler("ping", commands.ping))
    app.add_handler(CommandHandler("list", commands.list_tasks))
    app.add_handler(CommandHandler("more", commands.more_cmd))
    app.add_handler(CommandHandler("diag", commands.diag_cmd))
    app.add_handler(CommandHandler("sl", commands.shopping_list))
    app.add_handler(CommandHandler("shoppinglist", commands.shopping_list))
    app.add_handler(CommandHandler("habit", habits.habit_cmd))
    app.add_handler(CommandHandler("recurring", recurring.recurring_cmd))
    app.add_handler(CommandHandler("stack", stacks.stack_cmd))
    app.add_handler(CommandHandler("task", task_mgmt.task_cmd))
    app.add_handler(CommandHandler("help", commands.help_cmd))
    app.add_handler(CommandHandler("version", commands.version))

    # /list "Show all" button
    app.add_handler(CallbackQueryHandler(commands.list_all_callback, pattern='^list_all$'))

    # Shopping print button (must be before the carryover catch-all)
    app.add_handler(CallbackQueryHandler(shopping.handle, pattern='^shop_print$'))

    # Dedup resolution buttons (must be before the carryover catch-all)
    app.add_handler(CallbackQueryHandler(dedup.handle, pattern='^dedup:'))

    # Stale task review buttons (must be before the carryover catch-all)
    app.add_handler(CallbackQueryHandler(stale.handle, pattern='^stale:'))

    # Habit graduation buttons (must be before the habit check-in catch-all)
    app.add_handler(CallbackQueryHandler(habits.habit_grad_callback, pattern='^habit_grad:'))

    # Habit check-in buttons (must be before the carryover catch-all)
    app.add_handler(CallbackQueryHandler(habit_checkin.handle, pattern='^habit_'))

    # Carry-over inline keyboard callbacks (evening check-in)
    app.add_handler(CallbackQueryHandler(carryover.handle))

    # Photo print (must come before text catch-all)
    app.add_handler(MessageHandler(filters.PHOTO, photo.photo_handler))

    # Free-text capture (must come after command handlers)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, capture.handle_message))

    logger.info("Bot is running. Press Ctrl+C to stop.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
