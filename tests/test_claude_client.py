"""Tests for agents/claude_client.py — model defaults, logging, error propagation."""
from unittest.mock import MagicMock, patch

import pytest

from agents.claude_client import HAIKU, SONNET, call


def _make_response(text="ok", input_tokens=10, output_tokens=5, cache_read=0, cache_write=0):
    response = MagicMock()
    response.content = [MagicMock(text=text)]
    response.usage = MagicMock()
    response.usage.input_tokens = input_tokens
    response.usage.output_tokens = output_tokens
    response.usage.cache_read_input_tokens = cache_read
    response.usage.cache_creation_input_tokens = cache_write
    return response


def _patched_client(response=None):
    """Context manager: patches _get_client to return a mock that yields response."""
    client = MagicMock()
    client.messages.create.return_value = response or _make_response()
    return patch("agents.claude_client._get_client", return_value=client), client


# ── model selection ───────────────────────────────────────────────────────────

def test_haiku_is_default_model():
    ctx, client = _patched_client()
    with ctx:
        call(messages=[{"role": "user", "content": "hi"}])
    kwargs = client.messages.create.call_args[1]
    assert kwargs["model"] == HAIKU


def test_sonnet_used_when_specified():
    ctx, client = _patched_client()
    with ctx:
        call(messages=[{"role": "user", "content": "hi"}], model=SONNET)
    kwargs = client.messages.create.call_args[1]
    assert kwargs["model"] == SONNET


def test_haiku_constant_value():
    assert HAIKU == "claude-haiku-4-5"


def test_sonnet_constant_value():
    assert SONNET == "claude-sonnet-4-6"


# ── response handling ─────────────────────────────────────────────────────────

def test_returns_first_text_block():
    ctx, _ = _patched_client(_make_response(text="scored result"))
    with ctx:
        result = call(messages=[{"role": "user", "content": "x"}])
    assert result == "scored result"


def test_system_prompt_passed_through():
    ctx, client = _patched_client()
    with ctx:
        call(messages=[{"role": "user", "content": "x"}], system="Be concise.")
    kwargs = client.messages.create.call_args[1]
    assert kwargs["system"] == "Be concise."


def test_empty_system_prompt_omitted():
    ctx, client = _patched_client()
    with ctx:
        call(messages=[{"role": "user", "content": "x"}], system="")
    kwargs = client.messages.create.call_args[1]
    assert "system" not in kwargs


def test_max_tokens_passed_through():
    ctx, client = _patched_client()
    with ctx:
        call(messages=[{"role": "user", "content": "x"}], max_tokens=128)
    kwargs = client.messages.create.call_args[1]
    assert kwargs["max_tokens"] == 128


# ── token usage logging ───────────────────────────────────────────────────────

def test_token_usage_logged():
    ctx, _ = _patched_client(_make_response(input_tokens=42, output_tokens=7))
    with ctx:
        with patch("agents.claude_client.logger") as mock_logger:
            call(messages=[{"role": "user", "content": "x"}])
    assert mock_logger.info.called
    msg = mock_logger.info.call_args[0][0]
    assert "in=42" in msg
    assert "out=7" in msg


def test_cache_stats_logged_when_present():
    ctx, _ = _patched_client(_make_response(cache_read=500, cache_write=200))
    with ctx:
        with patch("agents.claude_client.logger") as mock_logger:
            call(messages=[{"role": "user", "content": "x"}])
    msg = mock_logger.info.call_args[0][0]
    assert "cache_read=500" in msg
    assert "cache_write=200" in msg


def test_cache_stats_omitted_when_zero():
    ctx, _ = _patched_client(_make_response(cache_read=0, cache_write=0))
    with ctx:
        with patch("agents.claude_client.logger") as mock_logger:
            call(messages=[{"role": "user", "content": "x"}])
    msg = mock_logger.info.call_args[0][0]
    assert "cache_read" not in msg
    assert "cache_write" not in msg


# ── error propagation ─────────────────────────────────────────────────────────

def test_api_exception_propagates():
    client = MagicMock()
    client.messages.create.side_effect = RuntimeError("API down")
    with patch("agents.claude_client._get_client", return_value=client):
        with pytest.raises(RuntimeError, match="API down"):
            call(messages=[{"role": "user", "content": "x"}])


def test_timeout_exception_propagates():
    import socket
    client = MagicMock()
    client.messages.create.side_effect = TimeoutError("read timeout")
    with patch("agents.claude_client._get_client", return_value=client):
        with pytest.raises(TimeoutError):
            call(messages=[{"role": "user", "content": "x"}])
