"""3am re-score agent — priority-scores backlog tasks added after the evening run.

Covers the gap between the 10pm evening timeout (which re-scores at clear-time)
and the 7am morning agent (which assembles from priority-ranked backlog).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from loguru import logger

from agents.scorer import score_priority
from config.log_setup import setup
from config.settings import DB_PATH
from db.init import get_connection
from db.queries import list_tasks_by_status, update_task_priority


def run() -> None:
    setup('rescore')
    conn = get_connection(DB_PATH)
    try:
        backlog = list_tasks_by_status(conn, 'backlog')
        for task in backlog:
            if task.id:
                update_task_priority(conn, task.id, score_priority(task))
        conn.commit()
        logger.info(f'rescore: re-scored {len(backlog)} backlog task(s)')
    except Exception as exc:
        logger.exception(f'rescore: error: {exc}')
        conn.rollback()
        sys.exit(1)
    finally:
        conn.close()


if __name__ == '__main__':
    run()
