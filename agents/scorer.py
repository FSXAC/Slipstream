"""Priority scorer — assigns a float priority_score to backlog tasks.

Higher score = higher morning batch priority.
Called nightly by the evening timeout agent so the morning agent picks up
already-ranked tasks via the existing ORDER BY priority_score DESC NULLS LAST.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from db.models import Task


def score_priority(task: Task, today: Optional[date] = None) -> float:
    """Compute a priority score for a backlog task.

    Factors (additive):
      - "urgent:" title prefix   +10.0
      - due date proximity       +7.0 (today/overdue) / +5.0 (tomorrow) /
                                 +3.0 (≤3d) / +1.5 (≤7d) / +0.5 (≤14d)
      - carry-over count         +1.0 per carry-over
    """
    _today = today or date.today()
    score = 0.0

    if task.title.lower().startswith("urgent:"):
        score += 10.0

    if task.due_date is not None:
        due = task.due_date.date() if isinstance(task.due_date, datetime) else task.due_date
        days_left = (due - _today).days
        if days_left <= 0:    # due today or overdue — force-print territory
            score += 7.0
        elif days_left == 1:
            score += 5.0
        elif days_left <= 3:
            score += 3.0
        elif days_left <= 7:
            score += 1.5
        elif days_left <= 14:
            score += 0.5

    score += task.carryover_count * 1.0

    return score
