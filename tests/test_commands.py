"""Tests for bot/handlers/commands.py."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from bot.handlers.commands import version


def _make_update(user_id=42):
    message = AsyncMock()
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=user_id),
        message=message,
    )
    return update, message


def test_version_replies_with_bot_version():
    update, message = _make_update()
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}):
        asyncio.run(version(update, context))

    message.reply_text.assert_awaited_once_with("Slipstream bot version 0.05")