"""Central loguru configuration — call setup() once per entry point."""
from __future__ import annotations

import sys
from pathlib import Path

from loguru import logger

_LOGS_DIR = Path(__file__).parent.parent / "logs"
_FORMAT = "{time:YYYY-MM-DD HH:mm:ss} | {level:<8} | {name} | {message}"


def setup(agent_name: str, level: str = "INFO") -> None:
    """Replace the default loguru sink with stderr + a rotating file in logs/.

    Call once inside main() or run() — not at module level — so importing a
    module never has logging side effects.
    """
    _LOGS_DIR.mkdir(exist_ok=True)
    logger.remove()
    logger.add(sys.stderr, format=_FORMAT, level=level, colorize=True)
    logger.add(
        _LOGS_DIR / f"{agent_name}.log",
        format=_FORMAT,
        rotation="10 MB",
        retention="7 days",
        level=level,
        enqueue=True,
    )
    logger.debug(f"log sink ready: logs/{agent_name}.log")
