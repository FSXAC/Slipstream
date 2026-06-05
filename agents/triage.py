"""Triage agent: energy scoring, decomposition, deduplication, constraint detection.

Called inline by bot handlers (not a separate process). All subtasks fall back
gracefully on API failure so task capture is never blocked.
"""
import json
import re
from typing import Optional

from loguru import logger

from agents.claude_client import HAIKU, call

_ENERGY_SYSTEM = """\
You are a task energy scorer for a personal productivity system.

Given a task title (and optional description), return a JSON object with exactly:
  "energy_score": integer 1–5 — mental/physical effort required
  "estimated_minutes": integer estimate of completion time, or null if unknown

Energy scale:
  1 = trivial  (< 5 min, send a message, quick lookup)
  2 = easy     (< 30 min, clear steps, low cognitive load)
  3 = medium   (30–90 min, some thinking required)
  4 = hard     (1–3 hours, sustained focus or coordination)
  5 = demanding (3+ hours, cognitively draining or highly complex)

Respond with valid JSON only. No explanation, no markdown fences."""


def score_energy(title: str, description: str = "") -> tuple[int, Optional[int]]:
    """Score a task's energy cost via Haiku.

    Returns (energy_score 1-5, estimated_minutes or None).
    Falls back to (3, None) on any API or parse failure.
    """
    content = title if not description else f"{title}\n\n{description}"
    try:
        raw = call(
            messages=[{"role": "user", "content": content}],
            system=_ENERGY_SYSTEM,
            model=HAIKU,
            max_tokens=64,
        )
        match = re.search(r"\{[^}]+\}", raw, re.DOTALL)
        if not match:
            raise ValueError(f"no JSON in response: {raw!r}")
        data = json.loads(match.group())

        score = int(data["energy_score"])
        if not 1 <= score <= 5:
            raise ValueError(f"energy_score {score} out of 1-5 range")

        minutes = data.get("estimated_minutes")
        return score, int(minutes) if minutes is not None else None

    except Exception as exc:
        logger.warning(f"triage.score_energy failed ({exc!r}); defaulting to 3")
        return 3, None


if __name__ == "__main__":
    samples = [
        "Buy milk",
        "Call immunologist",
        "Review PR #42",
        "Pay Mastercard",
        "Migrate database schema to add two new columns",
        "Plan quarterly goals for the team",
        "Pick up film from the lab",
    ]
    print(f"{'Task':<50} score  ~mins")
    print("-" * 65)
    for task in samples:
        score, mins = score_energy(task)
        mins_str = f"{mins}m" if mins is not None else "?"
        print(f"{task:<50} {score}      {mins_str}")
