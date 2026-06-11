"""Triage agent: energy scoring, decomposition, deduplication, constraint parsing.

Called inline by bot handlers (not a separate process). All subtasks fall back
gracefully on API failure so task capture is never blocked.
"""
import json
import re
from datetime import date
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


_TRIAGE_SYSTEM = """\
You are a task triage assistant for a personal productivity system.

Given a task message and today's date, return JSON with:
  "title"             — clean, imperative task title
  "energy_score"      — integer 1–5, mental/physical effort required
  "estimated_minutes" — integer estimate of completion time, or null
  "due_date"          — YYYY-MM-DD if a deadline or timeframe was mentioned, else null
  "note"              — brief scheduling label shown to the user (e.g. "tomorrow", "this week"), else null
  "constraint_type"   — one of: "business_hours", "weekend_only", "weekday_only", "custom_window", or null
  "constraint_note"   — human-readable window description when constraint_type is set, else null
  "is_appointment"    — true if this is a calendar event the user will attend (a meeting, appointment,
                        dinner, lunch, concert, show, visit, going somewhere on a specific date);
                        false for actionable tasks the user performs independently (call, pay, buy, fix,
                        clean, make, write, etc.). When in doubt, false.

Title rules:
- Strip intent phrases: "I want to", "I need to", "remind me to", "I should", "I'm going to", etc.
- Use imperative form: "Go for a run" not "I want to go on a run"
- Preserve any leading prefix like "urgent:" exactly as-is
- If already a clean imperative with no filler or time reference, return as-is
- Strip explicit constraint phrases from the title (e.g. "business hours only", "weekdays only")

Energy scale:
  1 = trivial  (< 5 min, pay a bill, send a reply, quick lookup)
  2 = easy     (< 30 min, light errand, quick tidy)
  3 = medium   (30 min, fold laundry, plant care, cooking)
  4 = hard     (45 min, deep clean, admin batch, longer errand)
  5 = demanding (60–75 min, gym session, a run, side project session)

Due date rules — derive from today's date:
- "tomorrow" → today + 1 day
- "today" / "tonight" / "this morning/evening" → today's date
- "this week" / "sometime this week" → Sunday of current week
- "this weekend" → Saturday of current week
- "next week" → Sunday of next week
- "by [weekday]" / "on [weekday]" → next upcoming occurrence of that weekday
- Vague ("soon", "eventually") or no time reference → null

Constraint rules — only set constraint_type when the user EXPLICITLY mentions timing restrictions:
- "business hours", "during business hours", "office hours", "business hours only" → business_hours
- "weekdays only", "only on weekdays", "on a weekday" → weekday_only
- "weekends only", "only on weekends", "on a weekend" → weekend_only
- Custom window like "before 10am", "after 6pm" → custom_window with window as constraint_note
- DO NOT infer from task type alone — "call dentist" is NOT business_hours unless user says so
- Time references ("this weekend", "by Friday") affect due_date only — they are NOT constraints
- If business_hours and no custom window given, set constraint_note to "Mon–Fri 9am–5pm"
- If weekend_only or weekday_only, set constraint_note to null

Appointment examples (is_appointment: true):
  "Go to casa molina June 22" → is_appointment: true
  "Doctor appointment Thursday" → is_appointment: true
  "Dinner at Le Crocodile Friday" → is_appointment: true
  "Meeting with Bob Tuesday" → is_appointment: true

Non-appointment examples (is_appointment: false):
  "call dentist tomorrow, business hours only" → is_appointment: false, constraint_type: "business_hours"
  "pay rent this weekend" → is_appointment: false
  "buy groceries, weekends only" → is_appointment: false
  "fix leaky faucet" → is_appointment: false

Respond with valid JSON only. No explanation, no markdown fences."""


def triage_task(
    text: str,
    today: Optional[date] = None,
) -> tuple[str, Optional[int], Optional[int], Optional[date], Optional[str], Optional[dict], bool]:
    """Single Haiku call: normalise title, score energy, extract scheduling + constraints.

    Returns (clean_title, energy_score, estimated_minutes, due_date, note, constraint, is_appointment).
    constraint is a dict like {"type": "business_hours", "note": "Mon–Fri 9am–5pm"} or None.
    Falls back to (text, None, None, None, None, None, False) on any failure so capture is
    never blocked.
    """
    _today = today or date.today()
    content = f"Today: {_today.isoformat()} ({_today.strftime('%A')})\nTask: {text}"
    try:
        raw = call(
            messages=[{"role": "user", "content": content}],
            system=_TRIAGE_SYSTEM,
            model=HAIKU,
            max_tokens=256,
        )
        match = re.search(r"\{[^{}]*\}", raw, re.DOTALL)
        if not match:
            raise ValueError(f"no JSON in response: {raw!r}")
        data = json.loads(match.group())

        clean = str(data.get("title") or "").strip() or text

        score = data.get("energy_score")
        energy = int(score) if score is not None else None
        if energy is not None and not 1 <= energy <= 5:
            raise ValueError(f"energy_score {energy} out of range")

        minutes_raw = data.get("estimated_minutes")
        minutes = int(minutes_raw) if minutes_raw is not None else None

        note = data.get("note") or None
        due: Optional[date] = None
        due_raw = data.get("due_date")
        if due_raw:
            try:
                due = date.fromisoformat(str(due_raw))
            except ValueError:
                logger.warning(f'triage_task: invalid due_date {due_raw!r} — ignoring')

        constraint: Optional[dict] = None
        ctype = data.get("constraint_type") or None
        if ctype:
            cnote = data.get("constraint_note") or None
            constraint = {"type": ctype}
            if cnote:
                constraint["note"] = cnote

        is_appointment = bool(data.get("is_appointment", False))

        mins_str = f"~{minutes}min" if minutes else "?"
        logger.info(
            f'triage_task: {text!r} → title={clean!r} E={energy} {mins_str}'
            + (f' due={due} note={note!r}' if due or note else '')
            + (f' constraint={constraint!r}' if constraint else '')
            + (' [appointment]' if is_appointment else '')
        )
        return clean, energy, minutes, due, note, constraint, is_appointment

    except Exception as exc:
        logger.warning(f"triage_task failed ({exc!r}); leaving metadata NULL")
        return text, None, None, None, None, None, False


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


_CONSTRAINT_TAG = re.compile(r'\s*\[([^\]]+)\]\s*$')


def parse_constraint_tag(title: str) -> tuple[str, Optional[dict]]:
    """Extract an inline constraint tag from the end of a task title.

    Supported forms (case-insensitive, must appear at end of title):
      [biz]               → business_hours, Mon–Fri 9am–5pm
      [biz: 9am-5pm ET]  → business_hours with custom note
      [weekend]           → weekend_only
      [weekday]           → weekday_only
      [hours: 7am-3pm PT] → custom_window

    Returns (clean_title, constraint_dict) or (original_title, None) if no tag.
    """
    m = _CONSTRAINT_TAG.search(title)
    if not m:
        return title, None

    tag = m.group(1).strip()
    clean = title[:m.start()].strip()
    tag_lower = tag.lower()

    if tag_lower in ('biz', 'business'):
        return clean, {"type": "business_hours", "note": "Mon–Fri 9am–5pm"}

    if tag_lower.startswith(('biz:', 'business:')):
        note = tag.split(':', 1)[1].strip()
        return clean, {"type": "business_hours", "note": note}

    if tag_lower == 'weekend':
        return clean, {"type": "weekend_only"}

    if tag_lower in ('weekday', 'wday'):
        return clean, {"type": "weekday_only"}

    if tag_lower.startswith('hours:'):
        note = tag.split(':', 1)[1].strip()
        return clean, {"type": "custom_window", "note": note}

    return title, None


_RAMBLE_SYSTEM = """\
You are a task extraction assistant for a personal productivity system.

The user has brain-dumped everything on their mind. Extract every distinct, actionable task and grade it on the Eisenhower matrix (urgent × important).

For each task return:
  "title"     — clean, imperative task title (short, actionable, ≤60 chars)
  "urgent"    — true if time-sensitive, has a near deadline, or is overdue; false otherwise
  "important" — true if it affects health, living environment, finances, relationships, work, or personal commitments; false otherwise
  "note"      — for non-important tasks only: one brief phrase (≤6 words) explaining why it can wait; null for important tasks

Rules:
- Extract every distinct task or obligation mentioned, no matter how small
- Skip vague feelings or thoughts that aren't actionable (e.g. "I'm stressed about work")
- De-duplicate: if the same thing is mentioned twice, list it once
- Important includes: home maintenance, cleaning, self-care, plant/pet care, errands, work tasks, finances — essentially anything real the person needs to do
- Not important: pure entertainment browsing, low-stakes social media, idle curiosity with no follow-up
- When in doubt, mark as important — it is better to over-capture than to drop a real obligation
- Keep titles short and imperative ("Call dentist", "Declutter desk", "Take out trash")

Return JSON only:
{"tasks": [{"title": "...", "urgent": bool, "important": bool, "note": "...or null"}, ...]}

Respond with valid JSON only. No explanation, no markdown fences."""


def extract_from_ramble(text: str) -> list[dict]:
    """Extract and grade tasks from a brain-dump using the Eisenhower matrix.

    Returns list of {"title", "urgent", "important", "note"} dicts.
    Returns [] on API or parse failure — caller handles the error reply.
    Uses Sonnet for reasoning quality over a potentially long, messy input.
    """
    try:
        raw = call(
            messages=[{"role": "user", "content": text}],
            system=_RAMBLE_SYSTEM,
            model=SONNET,
            max_tokens=1024,
        )
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            raise ValueError(f"no JSON in response: {raw!r}")
        data = json.loads(match.group())

        tasks = data.get("tasks", [])
        if not isinstance(tasks, list):
            raise ValueError(f"'tasks' is not a list: {tasks!r}")

        result = []
        for t in tasks:
            if not isinstance(t, dict) or not t.get("title"):
                continue
            result.append({
                "title": str(t["title"]).strip(),
                "urgent": bool(t.get("urgent", False)),
                "important": bool(t.get("important", False)),
                "note": str(t["note"]).strip() if t.get("note") else None,
            })

        q1 = sum(1 for t in result if t["urgent"] and t["important"])
        q2 = sum(1 for t in result if not t["urgent"] and t["important"])
        q_drop = len(result) - q1 - q2
        logger.info(f'triage.extract_from_ramble: {len(result)} tasks — Q1={q1} Q2={q2} dropped={q_drop}')
        return result

    except Exception as exc:
        logger.warning(f"triage.extract_from_ramble failed ({exc!r}); returning empty list")
        return []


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


def summarize_backlog(tasks: list) -> str:
    """Return a 2-3 sentence plain-text summary of the backlog via Haiku.

    Falls back to empty string on API failure — callers should handle gracefully.
    """
    if not tasks:
        return ""

    today = date.today()
    overdue_count = sum(1 for t in tasks if t.due_date and t.due_date.date() < today)

    lines = []
    for t in tasks:
        parts = [t.title]
        if t.due_date:
            delta = (t.due_date.date() - today).days
            if delta < 0:
                parts.append(f"[overdue {-delta}d]")
            elif delta <= 3:
                parts.append(f"[due in {delta}d]")
        if t.energy_score:
            parts.append(f"[E={t.energy_score}]")
        if t.carryover_count:
            parts.append(f"[carried {t.carryover_count}x]")
        lines.append(" ".join(parts))

    task_list = "\n".join(f"- {l}" for l in lines)
    prompt = (
        f"Backlog: {len(tasks)} tasks, {overdue_count} overdue.\n\n"
        f"{task_list}\n\n"
        "Write 2-3 sentences: main themes, what's time-sensitive or overdue, "
        "any pattern worth noting. Be direct and practical. Plain text only, no markdown."
    )

    try:
        return call(
            [{"role": "user", "content": prompt}],
            model=HAIKU,
            max_tokens=150,
        )
    except Exception as exc:
        logger.warning(f"triage.summarize_backlog failed ({exc!r}); skipping summary")
        return ""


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
