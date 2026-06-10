"""Tests for bot/handlers/capture.py — bare URL rejection and capture guard."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from bot.handlers.capture import _add_task


def _make_update(user_id=42):
    message = AsyncMock()
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=user_id),
        message=message,
    )
    return update, message


# ── bare URL rejection ────────────────────────────────────────────────────────

def test_bare_url_rejected_with_message():
    """A bare URL paste must be rejected before hitting triage or DB."""
    update, message = _make_update()
    context = MagicMock()

    with patch("bot.handlers.capture.create_task") as mock_create, \
         patch("bot.handlers.capture.triage_task") as mock_triage:
        asyncio.get_event_loop().run_until_complete(
            _add_task(update, context, "https://example.com")
        )

    # No task should have been created
    mock_create.assert_not_called()
    # Triage should not have been called
    mock_triage.assert_not_called()
    # A helpful reply should have been sent
    message.reply_text.assert_called_once()
    reply = message.reply_text.call_args[0][0]
    assert "link" in reply.lower() or "url" in reply.lower() or "description" in reply.lower()


def test_url_with_title_proceeds_normally():
    """A URL accompanied by a description should not be rejected."""
    update, message = _make_update()
    context = MagicMock()

    with patch("bot.handlers.capture.create_task") as mock_create, \
         patch("bot.handlers.capture.triage_task", return_value=("Read the article", 2, 10, None, None, None)), \
         patch("bot.handlers.capture.check_duplicate", return_value=(False, None)), \
         patch("bot.handlers.capture.list_tasks_by_status", return_value=[]), \
         patch("bot.handlers.capture.get_connection") as mock_conn:
        mock_conn.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_conn.return_value.__exit__ = MagicMock(return_value=False)
        mock_conn.return_value.close = MagicMock()
        asyncio.get_event_loop().run_until_complete(
            _add_task(update, context, "Read the article https://example.com")
        )

    mock_create.assert_called_once()
