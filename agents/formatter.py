from __future__ import annotations

import unicodedata
from datetime import date, datetime
from typing import Optional

from config.settings import SLIP_WIDTH
from db.models import Habit, HabitStack, Recurring, ShoppingItem, Task


# ── Display width ─────────────────────────────────────────────────────────────

def _display_width(s: str) -> int:
    width = 0
    for ch in s:
        cat = unicodedata.category(ch)
        if cat in ('Mn', 'Me', 'Cf'):
            continue
        cp = ord(ch)
        if cp >= 0x1F000:
            width += 2
        else:
            ea = unicodedata.east_asian_width(ch)
            width += 2 if ea in ('W', 'F') else 1
    return width


# ── Text primitives ───────────────────────────────────────────────────────────

def _truncate(text: str, budget: int) -> str:
    if _display_width(text) <= budget:
        return text
    result = ''
    for ch in text:
        if _display_width(result + ch) > budget - 1:
            break
        result += ch
    return result + '…'


def _pad_to(text: str, width: int) -> str:
    return text + ' ' * max(0, width - _display_width(text))


def _spread(left: str, right: str) -> str:
    """Left + right flush within SLIP_WIDTH."""
    right_w = _display_width(right)
    left = _truncate(left, SLIP_WIDTH - right_w - 1)
    gap = SLIP_WIDTH - _display_width(left) - right_w
    return left + ' ' * max(0, gap) + right


# ── Header rule ───────────────────────────────────────────────────────────────

def _rule_header(label: str, dt: date | datetime | None = None) -> str:
    """Full 42-char dashed rule: -- LABEL -------- YYYY-MM-DD"""
    if isinstance(dt, datetime):
        dt = dt.date()
    prefix = f'-- {label} '
    date_str = dt.strftime('%Y-%m-%d') if dt else ''
    suffix = f' {date_str}' if date_str else ''
    dashes = SLIP_WIDTH - _display_width(prefix) - _display_width(suffix)
    return prefix + '-' * max(0, dashes) + suffix


# ── UI elements ───────────────────────────────────────────────────────────────

def _energy_label(score: int) -> str:
    """'E=3' — always 3 chars."""
    return f'E={max(1, min(5, score))}'


def _habit_slots(completed: int, quota: int, days_left: int) -> str:
    """'(X X -)               2/3  5d left' — always 42 chars.

    Visual slots match the quota (capped at 7 for display width).
    The count label always shows the true quota.
    """
    display_slots = min(max(quota, 1), 7)
    completed_clamped = max(0, min(completed, display_slots))
    parts = ['X' if i < completed_clamped else '-' for i in range(display_slots)]
    slots_str = '(' + ' '.join(parts) + ')'
    right = f'{completed}/{quota}  {days_left}d left'
    return _spread(slots_str, right)


def _days_left(window: str, today: date) -> int:
    """Days remaining in the current quota window."""
    if window == 'week':
        return 7 - today.weekday()  # Mon=6d, Sun=1d
    import calendar as _cal
    last = _cal.monthrange(today.year, today.month)[1]
    return last - today.day + 1


def _title_lines(text: str, prefix: str = '') -> list[str]:
    """1–2 content strings for a title, with optional prefix.

    Budget is SLIP_WIDTH minus prefix width. Wraps on last word boundary
    that fits; hard-truncates if no boundary exists.
    """
    budget = SLIP_WIDTH - _display_width(prefix)
    if _display_width(text) <= budget:
        return [prefix + text]

    indent = ' ' * _display_width(prefix)
    indent_budget = SLIP_WIDTH - _display_width(indent)

    words = text.split(' ')
    line1_words: list[str] = []
    rest_start = 0
    for i, word in enumerate(words):
        candidate = ' '.join(line1_words + [word])
        if _display_width(candidate) <= budget:
            line1_words.append(word)
            rest_start = i + 1
        else:
            break

    if line1_words:
        rest_text = ' '.join(words[rest_start:])
        return [
            prefix + ' '.join(line1_words),
            indent + _truncate(rest_text, indent_budget),
        ]

    return [_truncate(prefix + text, SLIP_WIDTH)]


def _wrap_lines(text: str, prefix: str = '') -> list[str]:
    """Word-wrap text into as many lines as needed to fit within SLIP_WIDTH."""
    prefix_w = _display_width(prefix)
    indent = ' ' * prefix_w
    budgets = [SLIP_WIDTH - prefix_w, SLIP_WIDTH - prefix_w]  # same for both; indent = prefix width
    # Recompute: first line has prefix, subsequent lines have same-width indent
    first_budget = SLIP_WIDTH - prefix_w
    cont_budget = SLIP_WIDTH - _display_width(indent)

    words = text.split(' ')
    lines: list[str] = []
    current: list[str] = []
    is_first = True

    for word in words:
        budget = first_budget if is_first else cont_budget
        candidate = ' '.join(current + [word])
        if _display_width(candidate) <= budget:
            current.append(word)
        else:
            if current:
                pfx = prefix if is_first else indent
                lines.append(pfx + ' '.join(current))
                is_first = False
                current = [word]
            else:
                pfx = prefix if is_first else indent
                lines.append(_truncate(pfx + word, SLIP_WIDTH))
                is_first = False
    if current:
        pfx = prefix if is_first else indent
        lines.append(pfx + ' '.join(current))

    return lines or [prefix]


def _detail_line(minutes: Optional[int], score: Optional[int]) -> Optional[str]:
    """Time and energy together, right-floated. Returns None if both absent."""
    if minutes is None and score is None:
        return None
    parts = []
    if minutes is not None:
        parts.append(f'~{minutes}min')
    if score is not None:
        parts.append(_energy_label(score))
    return _spread('', '  '.join(parts))


# ── Slip compositor ───────────────────────────────────────────────────────────

def _slip(label: str, dt: date | datetime | None, body_lines: list[str]) -> str:
    """Assemble a slip: rule header + body lines joined by newlines."""
    return '\n'.join([_rule_header(label, dt)] + body_lines)


# ── Public render functions ───────────────────────────────────────────────────

def render_oneoff(task: Task, today: Optional[date] = None) -> str:
    if today is None:
        today = date.today()
    body: list[str] = []
    for content in _title_lines(task.title):
        body.append(content)
    detail = _detail_line(task.estimated_minutes, task.energy_score)
    if detail:
        body.append(detail)
    if task.constraints and task.constraints.get('type') == 'business_hours':
        note = task.constraints.get('note', 'business hours only')
        body.append(_truncate('    ! ' + note, SLIP_WIDTH))
    return _slip('TASK', today, body)


def render_carryover(task: Task, today: Optional[date] = None) -> str:
    if today is None:
        today = date.today()
    label = f'CARRY({task.carryover_count + 1})'
    body: list[str] = []
    for content in _title_lines(task.title, prefix='[<] '):
        body.append(content)
    detail = _detail_line(task.estimated_minutes, task.energy_score)
    if detail:
        body.append(detail)
    return _slip(label, today, body)


def render_carryover_summary(tasks: list[Task], today: Optional[date] = None) -> str:
    """One disposable slip listing all carried-over tasks (compact reminder).

    The physical slips from previous days still exist, so this stands in for
    reprinting each task as a full slip. One line per task: '[<] title  (n)'
    where n is carryover_count + 1, matching the CARRY(n) label convention
    used by render_carryover.
    """
    if today is None:
        today = date.today()
    body: list[str] = []
    for task in tasks:
        marker = f'({task.carryover_count + 1})'
        avail = SLIP_WIDTH - _display_width('[<] ') - _display_width(marker) - 1
        line = _spread('[<] ' + _truncate(task.title, avail), marker)
        body.append(line)
    return _slip('CARRY-OVER', today, body)


def render_subtask(task: Task, parent_title: str, today: Optional[date] = None) -> str:
    if today is None:
        today = date.today()
    body: list[str] = []
    parent_prefix = 're: '
    body.append(parent_prefix + _truncate(
        parent_title, SLIP_WIDTH - _display_width(parent_prefix)
    ))
    for content in _title_lines(task.title):
        body.append(content)
    detail = _detail_line(task.estimated_minutes, task.energy_score)
    if detail:
        body.append(detail)
    return _slip('SUBTASK', today, body)


def render_habit(
    habit: Habit,
    completed: int,
    window_total: int,
    today: Optional[date] = None,
) -> str:
    if today is None:
        today = date.today()
    body: list[str] = []
    prefix = '[*] ' if habit.stage == 'developing' else ''
    for content in _title_lines(habit.prints_as, prefix=prefix):
        body.append(content)
    if habit.show_progress:
        body.append(_habit_slots(completed, window_total, _days_left(habit.window, today)))
    return _slip('HABIT', today, body)


def render_chain(
    stack: HabitStack,
    habits: list[Habit],
    today: Optional[date] = None,
    progress: Optional[list[tuple[int, int]]] = None,
) -> str:
    """Render a habit chain slip.

    progress: optional list of (completed, quota) per habit (parallel to habits).
              When provided, a quota progress line is shown under each habit.
    """
    if not habits:
        raise ValueError('chain has no habits')
    if today is None:
        today = date.today()
    body: list[str] = []
    for i, habit in enumerate(habits):
        if i > 0:
            body.append(' │')  # box-drawing vertical connector between habits
        prefix = '[*] ' if habit.stage == 'developing' else ''
        for content in _title_lines(habit.prints_as, prefix=prefix):
            body.append(content)
        if progress is not None:
            completed, quota = progress[i]
            body.append(_habit_slots(completed, quota, _days_left(habit.window, today)))
    return _slip('CHAIN', today, body)


def render_maintenance_block(
    habits: list[Habit],
    stacks: list[tuple],
    today: Optional[date] = None,
    habit_progress: Optional[list[tuple[int, int]]] = None,
    stack_progress: Optional[list[list[tuple[int, int]]]] = None,
) -> str:
    """Render a single MAINTAIN slip for all maintaining habits and stacks.

    habits: standalone maintaining habits (parallel to habit_progress).
    stacks: list of (HabitStack, list[Habit]) for all-maintaining stacks
            (parallel to stack_progress).
    habit_progress / stack_progress: pre-computed (completed, quota) pairs.
    """
    if today is None:
        today = date.today()
    body: list[str] = []
    for i, habit in enumerate(habits):
        for content in _title_lines(habit.prints_as, prefix='○ '):
            body.append(content)
        if habit.show_progress and habit_progress is not None:
            completed, quota = habit_progress[i]
            body.append(_habit_slots(completed, quota, _days_left(habit.window, today)))
    for si, (stack, stack_habits) in enumerate(stacks):
        for hi, habit in enumerate(stack_habits):
            if hi > 0:
                body.append(' │')
            for content in _title_lines(habit.prints_as, prefix='○ '):
                body.append(content)
            if habit.show_progress and stack_progress is not None:
                completed, quota = stack_progress[si][hi]
                body.append(_habit_slots(completed, quota, _days_left(habit.window, today)))
    return _slip('MAINTAIN', today, body)


def render_recurring(item: Recurring, today: Optional[date] = None) -> str:
    if today is None:
        today = date.today()
    body: list[str] = []
    for content in _title_lines(item.prints_as):
        body.append(content)
    due_str = item.due_date.strftime('%Y-%m-%d')
    due_left = f'    due {due_str}'
    if item.priority == 'high':
        body.append(_spread(due_left, '[!]'))
    else:
        body.append(due_left)
    return _slip('RECURRING', today, body)


def render_note(text: str, today: Optional[date] = None) -> str:
    if today is None:
        today = date.today()
    body: list[str] = []
    for word_run in text.split('\n'):
        if not word_run.strip():
            body.append('')
            continue
        for content in _wrap_lines(word_run):
            body.append(content)
    return _slip('NOTE', today, body)


def render_shopping(items: list[ShoppingItem], today: Optional[date] = None) -> str:
    if today is None:
        today = date.today()
    body: list[str] = []
    if not items:
        body.append('    (nothing on list)')
    else:
        for item in items:
            for content in _title_lines(item.title, prefix='[ ] '):
                body.append(content)
    return _slip('SHOPPING', today, body)
