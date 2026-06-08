"""Triage agent: energy scoring, decomposition, deduplication, constraint detection.

Called inline by bot handlers (not a separate process). All subtasks fall back
gracefully on API failure so task capture is never blocked.
"""
import json
import re
from typing import Optional

from loguru import logger

from agents.claude_client import HAIKU, SONNET, call

_ENERGY_SYSTEM = """\
You are a task energy scorer for a personal productivity system.

Given a task title (and optional description), return a JSON object with exactly:
  "energy_score": integer 1–5 — mental/physical effort required
  "estimated_minutes": integer estimate of completion time, or null if unknown

Energy scale:
  1 = trivial  (< 5 min, pay a bill, send a reply, quick lookup)
  2 = easy     (< 30 min, light errand, quick tidy)
  3 = medium   (30 min, fold laundry, plant care, cooking)
  4 = hard     (45 min, deep clean, admin batch, longer errand)
  5 = demanding (60–75 min, gym session, a run, side project session)

Respond with valid JSON only. No explanation, no markdown fences."""

_DECOMPOSE_SYSTEM = """\
You are a task decomposition assistant for a personal productivity system.

Determine if a task is atomic (completable in one focused session) or should be broken into subtasks.

If atomic: return {"decomposable": false}
If decomposable: return {"decomposable": true, "subtasks": ["subtask 1", "subtask 2", ...]}

Rules:
- Only decompose if the task has 2+ genuinely distinct steps
- Create 2–5 subtasks, each completable in one session
- Keep subtask titles short and actionable (under 60 chars)
- Buying a single item, making a call, or paying a bill is atomic
- "Clean the apartment" or "sort out finances" is decomposable

Respond with valid JSON only. No explanation, no markdown fences."""


def score_energy(title: str, description: str = "") -> tuple[Optional[int], Optional[int]]:
    """Score a task's energy cost via Haiku.

    Returns (energy_score 1–5, estimated_minutes) or (None, None) on any failure.
    Callers should leave energy_score as NULL in the DB on failure; the morning
    agent treats NULL as 3 (medium).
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
        mins_str = f"~{minutes}min" if minutes is not None else "?"
        logger.info(f'triage.score_energy: "{title}" → E={score} {mins_str}')
        return score, int(minutes) if minutes is not None else None

    except Exception as exc:
        logger.warning(f"triage.score_energy failed ({exc!r}); leaving energy_score NULL")
        return None, None


_DEDUP_SYSTEM = """\
You are a task deduplication assistant for a personal productivity system.

Given a new task and a list of existing backlog tasks (each prefixed with its ID), determine if the new task has the same intent as any existing task.

If duplicate: return {"duplicate": true, "matching_id": "<id of the matching task>"}
If no duplicate: return {"duplicate": false}

Rules:
- Flag as duplicate if the tasks describe the same real-world action on the same target
- Synonymous verbs count as the same action: book/schedule/arrange/set up, pay/settle/clear, buy/get/pick up/grab, call/phone/ring, clean/tidy/wash
- Different phrasing with the same meaning IS a duplicate ("Pay Mastercard" and "Pay the Mastercard bill")
- Different timing is NOT a duplicate ("call doctor today" vs "call doctor next week")
- Different target is NOT a duplicate ("call dentist" vs "call doctor")
- Respond with valid JSON only. No explanation, no markdown fences."""


def check_duplicate(new_title: str, backlog: list) -> tuple[bool, Optional[str]]:
    """Check if new_title is semantically equivalent to any task in backlog.

    Returns (is_duplicate, matching_id). matching_id is validated against
    the passed backlog IDs — never returns a phantom ID.
    Falls back to (False, None) on any API or parse failure.
    """
    if not backlog:
        return False, None

    backlog_ids = {t.id for t in backlog}
    items = "\n".join(f"{t.id}: {t.title}" for t in backlog)
    content = f"New task: {new_title}\n\nExisting backlog:\n{items}"
    try:
        raw = call(
            messages=[{"role": "user", "content": content}],
            system=_DEDUP_SYSTEM,
            model=HAIKU,
            max_tokens=64,
        )
        match = re.search(r"\{[^}]+\}", raw, re.DOTALL)
        if not match:
            raise ValueError(f"no JSON in response: {raw!r}")
        data = json.loads(match.group())

        if not data.get("duplicate"):
            logger.info(f'triage.check_duplicate: "{new_title}" → unique')
            return False, None

        mid = data.get("matching_id", "")
        if mid not in backlog_ids:
            logger.warning(f'triage.check_duplicate: returned id {mid!r} not in backlog — ignoring')
            return False, None

        logger.info(f'triage.check_duplicate: "{new_title}" → duplicate of {mid!r}')
        return True, mid

    except Exception as exc:
        logger.warning(f"triage.check_duplicate failed ({exc!r}); treating as unique")
        return False, None


_CONSTRAINT_SYSTEM = """\
You are a constraint detector for a personal task management system.

Given a task title, determine if the task requires business hours to complete
(i.e. it requires contacting or visiting a business, institution, doctor, government office,
or any entity that operates Mon–Fri during business hours).

If business-hours constraint detected:
  return {"type": "business_hours", "note": "Mon–Fri 9am–5pm"}

If no constraint:
  return {"type": null}

Rules:
- Only flag business_hours for tasks that require interacting with an external institution
- Personal tasks (cleaning, exercise, cooking, reading, grocery shopping) have no constraints
- Respond with valid JSON only. No explanation, no markdown fences."""


def detect_constraints(title: str) -> Optional[dict]:
    """Detect time/location constraints on a task via Haiku.

    Returns {"type": "business_hours", "note": "..."} or None.
    Falls back to None on any API or parse failure.
    """
    try:
        raw = call(
            messages=[{"role": "user", "content": title}],
            system=_CONSTRAINT_SYSTEM,
            model=HAIKU,
            max_tokens=64,
        )
        match = re.search(r"\{[^}]+\}", raw, re.DOTALL)
        if not match:
            raise ValueError(f"no JSON in response: {raw!r}")
        data = json.loads(match.group())

        ctype = data.get("type")
        if not ctype:
            logger.info(f'triage.detect_constraints: "{title}" → no constraints')
            return None

        result = {"type": ctype, "note": data.get("note", "")}
        logger.info(f'triage.detect_constraints: "{title}" → {result}')
        return result

    except Exception as exc:
        logger.warning(f"triage.detect_constraints failed ({exc!r}); treating as unconstrained")
        return None


def decompose_task(title: str, description: str = "") -> Optional[list[str]]:
    """Check whether a task should be broken into subtasks.

    Returns a list of subtask titles (2–5) if decomposable, else None.
    Falls back to None (treat as atomic) on any API or parse failure.
    Uses Sonnet for reasoning quality.
    """
    content = title if not description else f"{title}\n\n{description}"
    try:
        raw = call(
            messages=[{"role": "user", "content": content}],
            system=_DECOMPOSE_SYSTEM,
            model=SONNET,
            max_tokens=256,
        )
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            raise ValueError(f"no JSON in response: {raw!r}")
        data = json.loads(match.group())

        if not data.get("decomposable"):
            logger.info(f'triage.decompose_task: "{title}" → atomic')
            return None

        subtasks = data.get("subtasks", [])
        if not isinstance(subtasks, list) or not subtasks:
            return None

        result = [str(s).strip() for s in subtasks[:5]]
        logger.info(f'triage.decompose_task: "{title}" → {len(result)} subtasks')
        return result

    except Exception as exc:
        logger.warning(f"triage.decompose_task failed ({exc!r}); treating as atomic")
        return None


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
