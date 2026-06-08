"""
Evening agent — carry-over + habit nudges via Telegram.
Full implementation is Phase 2.5. This stub ensures the launchd plist
loads cleanly and logs a no-op entry until then.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from loguru import logger

logger.add('/tmp/slipstream-evening.log', rotation='7 days', level='INFO')


def run() -> None:
    logger.info('Evening agent: not yet implemented (Phase 2.5)')


if __name__ == '__main__':
    run()
