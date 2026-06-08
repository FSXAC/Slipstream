"""Thin Anthropic SDK wrapper with prompt caching and token usage logging."""
import time
from typing import Optional

from dotenv import load_dotenv
from loguru import logger
import anthropic

load_dotenv()

HAIKU = "claude-haiku-4-5"
SONNET = "claude-sonnet-4-6"

_client: Optional[anthropic.Anthropic] = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from env
    return _client


def call(
    messages: list[dict],
    *,
    system: str = "",
    model: str = HAIKU,
    max_tokens: int = 256,
) -> str:
    """Call the Claude API and return the first text block.

    Automatic prompt caching is enabled via top-level cache_control — the SDK
    applies the breakpoint to the last cacheable block and advances it as
    conversation history grows. Min cacheable prefix is ~1024 tokens for Haiku.
    Token usage (including cache hits/writes) is logged per call.
    """
    client = _get_client()

    kwargs: dict = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": messages,
        "cache_control": {"type": "ephemeral"},  # auto-caches last cacheable block
    }

    if system:
        kwargs["system"] = system

    logger.debug(f"claude [{model}] calling (max_tokens={max_tokens})")
    t0 = time.monotonic()
    response = client.messages.create(**kwargs)
    elapsed = time.monotonic() - t0

    usage = response.usage
    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    cache_info = f" cache_read={cache_read} cache_write={cache_write}" if (cache_read or cache_write) else ""
    logger.info(
        f"claude [{model}] in={usage.input_tokens} out={usage.output_tokens}{cache_info} elapsed={elapsed:.2f}s"
    )

    return response.content[0].text
