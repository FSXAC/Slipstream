"""NL parsing for habit and recurring task configuration commands.

Called inline by bot handlers. Uses Sonnet for config accuracy.
Falls back to {} on any failure so the caller can show a friendly error.
"""
import json
import re
from datetime import date
from typing import Optional

from loguru import logger

from agents.claude_client import SONNET, call

_HABIT_SYSTEM = """\
You are a habit management assistant for a personal task manager.

Parse the user's command and return JSON with exactly these fields:

  "action"         — "add" | "pause" | "resume" | "remove" | "done" | "list" | "graduate"
  "name"           — canonical habit name, 2–4 words, title-case (omit for "list")
  "prints_as"      — short imperative label for the printed slip, ≤30 chars (add only)
  "quota"          — integer: how many times per window (add only)
  "window"         — "week" or "month" (add only)
  "preferred_days" — list of day abbreviations e.g. ["Mon","Wed","Fri"], or [] (add only, optional)

Rules:
- Infer "prints_as" from the name if not specified (keep it concise and imperative)
- "x/week", "times a week", "per week" → window "week"; "x/month" → "month"
- "pause" and "deactivate" mean the same thing
- "resume" and "reactivate" and "unpause" mean the same thing
- "remove" and "delete" and "stop" mean the same thing
- "done", "completed", "did", "log" mean action "done"
- "show", "list", "what habits" with no other action → "list"
- "graduate", "promote", "maintain", "maintaining" → action "graduate"

Respond with valid JSON only. No explanation, no markdown fences."""


def parse_habit_command(text: str) -> dict:
    """Parse a /habit NL command via Sonnet.

    Returns a dict with at least 'action'. Returns {} on any failure.
    """
    try:
        raw = call(
            messages=[{"role": "user", "content": text}],
            system=_HABIT_SYSTEM,
            model=SONNET,
            max_tokens=256,
        )
        match = re.search(r"\{[^{}]*\}", raw, re.DOTALL)
        if not match:
            raise ValueError(f"no JSON in response: {raw!r}")
        data = json.loads(match.group())
        if "action" not in data:
            raise ValueError(f"missing 'action' field: {data!r}")
        logger.info(f"nl_config.parse_habit_command: {text!r} → {data}")
        return data
    except Exception as exc:
        logger.warning(f"nl_config.parse_habit_command failed ({exc!r}); returning {{}}")
        return {}


_RECURRING_SYSTEM = """\
You are a recurring task management assistant for a personal task manager.

Parse the user's command and return JSON with exactly these fields:

  "action"       — "add" | "done" | "remove" | "pause" | "resume" | "list"
  "name"         — canonical task name (omit for "list")
  "prints_as"    — short imperative label for the printed slip, ≤30 chars (add only)
  "recurrence"   — "daily" | "weekly" | "monthly" | "yearly" (add only)
  "advance_days" — integer: how many days before due_date to surface the item (add only, default 7)
  "due_date"     — "YYYY-MM-DD": the NEXT time this is due (add only)
  "priority"     — "low" | "medium" | "high" (add only, default "medium")

Today's date: {today}

Rules:
- Infer "prints_as" from the name if not specified (short, imperative)
- "due_date" is the next upcoming occurrence derived from today and timing cues
  ("every month" with no date → first of next month; "every week" → next Monday; etc.)
- "advance_days": use 1 for daily, 3 for weekly, 7 for monthly, 14 for yearly if not specified
- "pause", "deactivate", "disable" → "pause"
- "resume", "reactivate", "enable" → "resume"
- "remove", "delete", "stop" → "remove"
- "done", "completed", "did", "finished" → "done"
- "show", "list", "what" with no action → "list"

Respond with valid JSON only. No explanation, no markdown fences."""


def parse_recurring_command(text: str, today: Optional[date] = None) -> dict:
    """Parse a /recurring NL command via Sonnet.

    Returns a dict with at least 'action'. Returns {} on any failure.
    """
    _today = today or date.today()
    system = _RECURRING_SYSTEM.format(today=_today.isoformat())
    try:
        raw = call(
            messages=[{"role": "user", "content": text}],
            system=system,
            model=SONNET,
            max_tokens=256,
        )
        match = re.search(r"\{[^{}]*\}", raw, re.DOTALL)
        if not match:
            raise ValueError(f"no JSON in response: {raw!r}")
        data = json.loads(match.group())
        if "action" not in data:
            raise ValueError(f"missing 'action' field: {data!r}")
        logger.info(f"nl_config.parse_recurring_command: {text!r} → {data}")
        return data
    except Exception as exc:
        logger.warning(f"nl_config.parse_recurring_command failed ({exc!r}); returning {{}}")
        return {}


_STACK_SYSTEM = """\
You are a habit stack management assistant for a personal task manager.

A habit stack is an ordered chain of 2–3 habits printed together each morning.

Parse the user's command and return JSON:

  "action"       — "create" | "remove" | "list"
  "habit_names"  — ordered list of habit names in the chain (create only)
  "inline_specs" — list of {{"name": "...", "quota": N, "window": "week|month"}} for habits
                   whose quota/window were specified inline; omit specs for habits that
                   already exist or where the user didn't specify (create only)
  "anchor_name"  — name of first habit, used to identify the stack (remove only)

Rules:
- Habit names should be title-cased, short (1–3 words)
- "then", "→", "->", "+", "followed by" all mean chain connectors
- "remove", "delete", "break up" → action "remove"
- "show", "list", "what stacks" → action "list"
- Anything else → action "create"
- If a quota is mentioned (e.g. "meditate 5x/week"), include it in inline_specs
- Maximum 3 habits per stack

Respond with valid JSON only. No explanation, no markdown fences."""


_TASK_SYSTEM = """\
You are a task management assistant. Parse the user's command and return JSON:

  "action"     — "urgent" | "boost" | "snooze" | "due" | "cancel" | "rename" | "info" | "time"
  "task_name"  — the task to act on, as the user referred to it (substring is fine)
  "value"      — depends on action:
                   urgent / boost / cancel / info → omit or null
                   due   → ISO date string "YYYY-MM-DD" resolved from today's date
                   snooze → integer number of days to defer (default 7 if unspecified)
                   rename → new title string
                   time  → integer number of minutes (convert "2h" → 120, "30min" → 30, "1.5h" → 90)

Actions:
- "urgent"  — escalate to highest priority (equivalent to "urgent:" prefix)
- "boost"   — add a moderate priority bump (+3)
- "snooze"  — defer by N days (sets due_date forward, reducing urgency)
- "due"     — set or update the due date
- "cancel"  — remove the task from the backlog
- "rename"  — change the task title
- "info"    — show current task details
- "time"    — update the time estimate in minutes ("time declutter den 2h" → 120 minutes)

Today's date will be provided in the user message.
Resolve relative dates ("tomorrow", "next week", "in 3 days") against it.
Respond with valid JSON only. No explanation, no markdown fences."""


def parse_task_command(text: str, today: date) -> dict:
    """Parse a /task NL command via Haiku.

    Returns a dict with at least 'action' and 'task_name'. Returns {} on failure.
    """
    from agents.claude_client import HAIKU
    prompt = f"Today is {today.isoformat()}.\n\n{text}"
    try:
        raw = call(
            messages=[{"role": "user", "content": prompt}],
            system=_TASK_SYSTEM,
            model=HAIKU,
            max_tokens=128,
        )
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            raise ValueError(f"no JSON in response: {raw!r}")
        data = json.loads(match.group())
        if "action" not in data or "task_name" not in data:
            raise ValueError(f"missing required fields: {data!r}")
        logger.info(f"nl_config.parse_task_command: {text!r} → {data}")
        return data
    except Exception as exc:
        logger.warning(f"nl_config.parse_task_command failed ({exc!r}); returning {{}}")
        return {}


def parse_stack_command(text: str) -> dict:
    """Parse a /stack NL command via Sonnet.

    Returns a dict with at least 'action'. Returns {} on any failure.
    """
    try:
        raw = call(
            messages=[{"role": "user", "content": text}],
            system=_STACK_SYSTEM,
            model=SONNET,
            max_tokens=256,
        )
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            raise ValueError(f"no JSON in response: {raw!r}")
        data = json.loads(match.group())
        if "action" not in data:
            raise ValueError(f"missing 'action' field: {data!r}")
        logger.info(f"nl_config.parse_stack_command: {text!r} → {data}")
        return data
    except Exception as exc:
        logger.warning(f"nl_config.parse_stack_command failed ({exc!r}); returning {{}}")
        return {}
