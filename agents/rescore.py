"""3am re-score agent — priority-scores backlog tasks added after the evening run.

Covers the gap between the 10pm evening timeout (which re-scores at clear-time)
and the 7am morning agent (which assembles from priority-ranked backlog).

Also records yesterday's completed-slip energy into daily_stats for trend tracking.
"""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from loguru import logger

from agents.scorer import score_priority
from config.log_setup import setup
from config.settings import DB_PATH, DEFAULT_ENERGY_SCORE
from db.init import get_connection
from db.queries import list_tasks_by_status, update_task_priority


def _record_yesterday_energy(conn) -> int:
    """Sum energy of tasks completed yesterday; upsert into daily_stats. Returns total."""
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    rows = conn.execute(
        """SELECT energy_score FROM tasks
           WHERE status IN ('done', 'dropped')
             AND date(last_printed) = ?""",
        (yesterday,),
    ).fetchall()
    total = sum(
        (r['energy_score'] if r['energy_score'] is not None else DEFAULT_ENERGY_SCORE)
        for r in rows
    )
    conn.execute(
        """INSERT INTO daily_stats (date, energy_completed) VALUES (?, ?)
           ON CONFLICT(date) DO UPDATE SET energy_completed = excluded.energy_completed""",
        (yesterday, total),
    )
    return total


def run() -> None:
    setup('rescore')
    conn = get_connection(DB_PATH)
    try:
        backlog = list_tasks_by_status(conn, 'backlog')
        for task in backlog:
            if task.id:
                update_task_priority(conn, task.id, score_priority(task))
        energy = _record_yesterday_energy(conn)
        conn.commit()
        logger.info(f'rescore: re-scored {len(backlog)} backlog task(s); yesterday energy={energy}')
    except Exception as exc:
        logger.exception(f'rescore: error: {exc}')
        conn.rollback()
        sys.exit(1)
    finally:
        conn.close()


if __name__ == '__main__':
    run()
