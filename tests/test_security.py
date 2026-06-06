"""Tests for bot/security.py — allowlist loading and @authorized decorator."""
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from bot.security import _load_allowed_ids, authorized


# ── _load_allowed_ids ─────────────────────────────────────────────────────────

def test_load_empty_env_returns_empty_set(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "")
    assert _load_allowed_ids() == set()


def test_load_single_id(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "123456")
    assert _load_allowed_ids() == {123456}


def test_load_multiple_ids(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "111, 222, 333")
    assert _load_allowed_ids() == {111, 222, 333}


def test_load_skips_malformed_entries(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "111,abc,222,")
    assert _load_allowed_ids() == {111, 222}


def test_load_missing_env_returns_empty_set(monkeypatch):
    monkeypatch.delenv("TELEGRAM_ALLOWED_USER_IDS", raising=False)
    assert _load_allowed_ids() == set()


# ── @authorized decorator ─────────────────────────────────────────────────────

def _make_update(user_id):
    update = MagicMock()
    if user_id is None:
        update.effective_user = None
    else:
        update.effective_user = MagicMock()
        update.effective_user.id = user_id
    return update


def test_authorized_calls_handler_for_allowed_user():
    handler = AsyncMock(return_value="ok")
    decorated = authorized(handler)
    update = _make_update(42)
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}):
        result = asyncio.run(decorated(update, context))

    handler.assert_called_once_with(update, context)
    assert result == "ok"


def test_authorized_silently_drops_unknown_user():
    handler = AsyncMock()
    decorated = authorized(handler)
    update = _make_update(999)
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}):
        result = asyncio.run(decorated(update, context))

    handler.assert_not_called()
    assert result is None


def test_authorized_silently_drops_none_user():
    handler = AsyncMock()
    decorated = authorized(handler)
    update = _make_update(None)
    context = MagicMock()

    with patch("bot.security.ALLOWED_IDS", {42}):
        result = asyncio.run(decorated(update, context))

    handler.assert_not_called()
    assert result is None


def test_authorized_preserves_function_name():
    async def my_handler(update, context):
        pass

    decorated = authorized(my_handler)
    assert decorated.__name__ == "my_handler"
