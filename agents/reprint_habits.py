"""Reprint today's habit and chain slips.

Runs the same selection logic as the morning agent (habits, chains, should_print_today)
but skips tasks. Does not update task status or log to print_log.

Usage:
  python agents/reprint_habits.py
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from loguru import logger

from agents.formatter import render_chain, render_habit
from agents.habit_tracker import get_progress, should_print_today
from agents.morning import _build_chains, _build_maintenance_block
from agents.printer import check_reachable, print_batch
from config.log_setup import setup
from config.settings import DB_PATH
from db.init import get_connection
from db.queries import list_active_habits


def run() -> None:
    setup('reprint_habits')
    today = date.today()

    if not check_reachable():
        logger.error('reprint_habits: printer not reachable')
        sys.exit(1)

    conn = get_connection(DB_PATH)
    try:
        # Chains first (same order as morning agent)
        chain_slips, covered_ids, maintaining_stacks = _build_chains(conn, today)

        # Standalone developing habits not covered by a chain
        standalone_slips = []
        for habit in list_active_habits(conn):
            if habit.id in covered_ids:
                continue
            if habit.stage == 'maintaining':
                continue
            if not should_print_today(conn, habit, today):
                continue
            done, quota = get_progress(conn, habit, today)
            standalone_slips.append(render_habit(habit, done, quota, today))
            logger.info(f'reprint_habits: {habit.name!r} ({done}/{quota})')

        # Maintenance block (all maintaining habits/stacks)
        maintenance_slips = _build_maintenance_block(conn, today, covered_ids, maintaining_stacks)

        chain_texts = [s for s, _, _ in chain_slips]
        maintenance_texts = [s for s, _, _ in maintenance_slips]
        all_slips = chain_texts + standalone_slips + maintenance_texts
    finally:
        conn.close()

    if not all_slips:
        logger.info('reprint_habits: no habit slips to print today')
        return

    logger.info(f'reprint_habits: printing {len(all_slips)} slip(s)')
    # Pass conn=None so nothing is logged to print_log
    ok = print_batch(all_slips, print_type='morning', conn=None)
    if ok:
        logger.info('reprint_habits: done')
    else:
        logger.error('reprint_habits: print failed')
        sys.exit(1)


if __name__ == '__main__':
    run()
