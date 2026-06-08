"""Printer failure notifications — Telegram alert + 'check printer' backlog task.

Called by morning and on-demand agents when printing fails.  Uses the bare Bot
pattern (no Application.run_polling) to avoid 409 conflict with the daemon.
"""
from __future__ import annotations

import asyncio
import os
import sqlite3
from typing import Optional

from loguru import logger

from db.models import Task
from db.queries import create_task


_CHECK_PRINTER_TITLE = "Check printer connection"


def _create_check_printer_task(conn: sqlite3.Connection) -> None:
    """Insert a high-priority 'check printer' task into backlog (idempotent)."""
    existing = conn.execute(
        "SELECT id FROM tasks WHERE title = ? AND status NOT IN ('done', 'cancelled', 'dropped')",
        (_CHECK_PRINTER_TITLE,),
    ).fetchone()
    if existing:
        return
    task = Task(
        title=_CHECK_PRINTER_TITLE,
        source="system",
        status="backlog",
        energy_score=1,
    )
    create_task(conn, task)
    conn.execute(
        "UPDATE tasks SET status='backlog' WHERE id=?",
        (task.id,),
    )


async def _send_async(tasks: list[Task], print_type: str, token: str, chat_id: int) -> None:
    from telegram import Bot
    lines = [f"🖨 *Printer failure* — {print_type} batch did not print\n"]
    for i, t in enumerate(tasks, 1):
        lines.append(f"{i}. {t.title}")
    if not tasks:
        lines.append("_(no tasks to list)_")
    lines.append("\n_Check printer and retry._")
    text = "\n".join(lines)
    async with Bot(token) as bot:
        await bot.send_message(chat_id=chat_id, text=text, parse_mode="Markdown")


def notify_failure(
    tasks: list[Task],
    print_type: str,
    conn: Optional[sqlite3.Connection],
) -> None:
    """Send Telegram alert and create a 'check printer' backlog task."""
    logger.error(f'notify_failure: {print_type} print failed — {len(tasks)} task(s) affected')

    if conn is not None:
        try:
            _create_check_printer_task(conn)
            conn.commit()
        except Exception as exc:
            logger.exception(f'notify_failure: could not create check-printer task: {exc}')

    token = os.getenv("TELEGRAM_TOKEN", "").strip()
    if not token:
        logger.error("notify_failure: TELEGRAM_TOKEN not set — cannot send alert")
        return

    try:
        from bot.security import ALLOWED_IDS
    except Exception:
        logger.error("notify_failure: cannot import ALLOWED_IDS")
        return

    if not ALLOWED_IDS:
        logger.error("notify_failure: no allowed users configured")
        return

    chat_id = next(iter(ALLOWED_IDS))
    try:
        asyncio.run(_send_async(tasks, print_type, token, chat_id))
        logger.info(f'notify_failure: alert sent to {chat_id}')
    except Exception as exc:
        logger.exception(f'notify_failure: telegram send failed: {exc}')
