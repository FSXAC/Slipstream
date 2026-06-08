"""On-demand print agent — immediately prints an IF TIME slip for a single task.

Called inline by the bot capture handler when the user prefixes a message with
"print: ".  Does not run triage or decompose the task.
"""
from __future__ import annotations

import sqlite3
from typing import Optional

from loguru import logger

from agents.formatter import render_ondemand
from agents.printer import check_reachable, print_slip
from db.models import Task
from db.queries import create_task, mark_task_printed


def print_ondemand(
    title: str,
    conn: sqlite3.Connection,
    *,
    _printer=None,
) -> tuple[bool, Task]:
    """Create an on-demand task and print its IF TIME slip.

    Returns (success, task).  On print failure the task is still in DB as
    'printed' so the evening agent can carry it over or drop it.
    """
    task = Task(title=title, source="telegram", status="inbox")
    create_task(conn, task)
    mark_task_printed(conn, task.id, 'on_demand')

    slip = render_ondemand(task)
    ok = print_slip(slip, print_type='on_demand', task_id=task.id, conn=conn, qr_data=title, _printer=_printer)
    logger.info(f'ondemand: {"ok" if ok else "FAILED"} task_id={task.id} title={title!r}')
    if not ok:
        from agents.notify import notify_failure
        notify_failure([task], 'on_demand', conn)
    return ok, task
