"""Bot security — allowlist enforcement.

Every handler must be decorated with @authorized.
Unauthorized senders are silently ignored — no reply.
"""
import os
from functools import wraps

from dotenv import load_dotenv
from loguru import logger
from telegram import Update
from telegram.ext import ContextTypes

load_dotenv()


def _load_allowed_ids() -> set[int]:
    raw = os.getenv("TELEGRAM_ALLOWED_USER_IDS", "")
    ids = set()
    for part in raw.split(","):
        part = part.strip()
        if part:
            try:
                ids.add(int(part))
            except ValueError:
                pass
    return ids


# Loaded once at import time from the environment.
ALLOWED_IDS: set[int] = _load_allowed_ids()


def authorized(func):
    """Decorator: silently drop updates from non-allowlisted users."""
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if user is None or user.id not in ALLOWED_IDS:
            uid = user.id if user else None
            uname = user.username if user else None
            logger.warning(f'unauthorized access blocked: user_id={uid} username={uname}')
            return
        return await func(update, context)
    return wrapper
