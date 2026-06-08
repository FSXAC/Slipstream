from __future__ import annotations

import unicodedata
from datetime import date, datetime
from typing import Optional

from config.settings import CONTENT_WIDTH, INTERIOR_WIDTH, MIN_SLIP_LINES, SLIP_WIDTH
from db.models import Habit, HabitStack, Recurring, ShoppingItem, Task


# ── Display width ─────────────────────────────────────────────────────────────

def _display_width(s: str) -> int:
    """Column width of s. Handles combining chars and emoji. stdlib only.

    Ambiguous-width chars (box-drawing, misc symbols) are treated as 1.
    Emoji and symbols with codepoint >= 0x1F000 are treated as 2.
    If emoji rendering edge-cases arise, swap in the wcwidth package here.
    """
    width = 0
    for ch in s:
        cat = unicodedata.category(ch)
        if cat in ('Mn', 'Me', 'Cf'):  # combining / enclosing / format (incl. U+FE0F)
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
    """Truncate text to at most budget display columns, appending … if cut."""
    if _display_width(text) <= budget:
        return text
    result = ''
    for ch in text:
        if _display_width(result + ch) > budget - 1:
            break
        result += ch
    return result + '…'


def _pad_to(text: str, width: int) -> str:
    """Right-pad text with spaces to exactly width display columns."""
    return text + ' ' * max(0, width - _display_width(text))


# ── Line assembly ─────────────────────────────────────────────────────────────

def _line(content: str) -> str:
    """Wrap a ≤38-col content string into a full 42-char bordered slip line."""
    return '│ ' + _pad_to(content, CONTENT_WIDTH) + ' │'


def _top_border() -> str:
    return '┌' + '─' * INTERIOR_WIDTH + '┐'


def _bottom_border() -> str:
    return '└' + '─' * INTERIOR_WIDTH + '┘'


def _separator() -> str:
    return '├' + '─' * INTERIOR_WIDTH + '┤'


def _blank_line() -> str:
    return _line('')


# ── UI elements ───────────────────────────────────────────────────────────────

def _header_line(label: str, dt: date | datetime | None = None) -> str:
    """38-col content: label left, ISO date right."""
    if isinstance(dt, datetime):
        dt = dt.date()
    date_str = dt.strftime('%Y-%m-%d') if dt else ''
    date_w = _display_width(date_str)
    max_label_w = CONTENT_WIDTH - date_w - (1 if date_str else 0)
    if _display_width(label) > max_label_w:
        label = _truncate(label, max_label_w)
    gap = CONTENT_WIDTH - _display_width(label) - date_w
    return label + ' ' * max(0, gap) + date_str


def _energy_label(score: int) -> str:
    """'[3/5]' — always 5 chars."""
    return f'[{max(1, min(5, score))}/5]'


def _progress_bar(completed: int, total: int) -> str:
    """'[######----]' — always 12 chars."""
    if total <= 0:
        return '[----------]'
    completed = max(0, min(completed, total))
    filled = round(completed / total * 10)
    return '[' + '#' * filled + '-' * (10 - filled) + ']'


def _spread(left: str, right: str) -> str:
    """Left + right flush within CONTENT_WIDTH. Truncates left if needed."""
    right_w = _display_width(right)
    left = _truncate(left, CONTENT_WIDTH - right_w - 1)
    gap = CONTENT_WIDTH - _display_width(left) - right_w
    return left + ' ' * gap + right


def _title_lines(text: str, prefix: str = '[ ] ') -> list[str]:
    """1–2 content strings for a task/habit title with checkbox prefix.

    Wraps on the last word boundary that fits; hard-truncates if no boundary.
    Returns content strings (not full bordered lines) — caller wraps with _line().
    """
    budget = CONTENT_WIDTH - _display_width(prefix)
    if _display_width(text) <= budget:
        return [prefix + text]

    indent = ' ' * _display_width(prefix)
    indent_budget = CONTENT_WIDTH - _display_width(indent)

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

    return [_truncate(prefix + text, CONTENT_WIDTH)]


def _detail_line(minutes: Optional[int], score: Optional[int]) -> Optional[str]:
    """Time (left) and energy (right) detail. Returns None if both absent."""
    if minutes is None and score is None:
        return None
    left = f'    ~{minutes}min' if minutes is not None else '    '
    right = _energy_label(score) if score is not None else ''
    if not right:
        return left
    return _spread(left, right)


# ── Box compositor ────────────────────────────────────────────────────────────

def _box(label: str, dt: date | datetime | None, body_lines: list[str]) -> str:
    """Assemble a complete slip with borders, header, and min-height padding."""
    lines: list[str] = [
        _top_border(),
        _line(_header_line(label, dt)),
        _separator(),
        *body_lines,
    ]
    while len(lines) + 1 < MIN_SLIP_LINES:
        lines.append(_blank_line())
    lines.append(_bottom_border())
    return '\n'.join(lines)


# ── Public render functions ───────────────────────────────────────────────────

def render_oneoff(task: Task, today: Optional[date] = None) -> str:
    if today is None:
        today = date.today()
    body: list[str] = []
    for content in _title_lines(task.title):
        body.append(_line(content))
    detail = _detail_line(task.estimated_minutes, task.energy_score)
    if detail:
        body.append(_line(detail))
    if task.constraints and task.constraints.get('type') == 'business_hours':
        note = task.constraints.get('note', 'business hours only')
        body.append(_line(_truncate('    ! ' + note, CONTENT_WIDTH)))
    return _box('TASK', today, body)


def render_carryover(task: Task, today: Optional[date] = None) -> str:
    if today is None:
        today = date.today()
    body: list[str] = []
    for content in _title_lines(task.title, prefix='[<] '):
        body.append(_line(content))
    day_label = f'    day {task.carryover_count + 1}'
    if task.energy_score is not None:
        body.append(_line(_spread(day_label, _energy_label(task.energy_score))))
    else:
        body.append(_line(day_label))
    return _box('CARRY', today, body)


def render_subtask(task: Task, parent_title: str, today: Optional[date] = None) -> str:
    if today is None:
        today = date.today()
    body: list[str] = []
    parent_prefix = 're: '
    parent_content = parent_prefix + _truncate(
        parent_title, CONTENT_WIDTH - _display_width(parent_prefix)
    )
    body.append(_line(parent_content))
    for content in _title_lines(task.title):
        body.append(_line(content))
    detail = _detail_line(task.estimated_minutes, task.energy_score)
    if detail:
        body.append(_line(detail))
    return _box('SUBTASK', today, body)


def render_habit(
    habit: Habit,
    completed: int,
    window_total: int,
    today: Optional[date] = None,
) -> str:
    if today is None:
        today = date.today()
    body: list[str] = []
    for content in _title_lines(habit.prints_as):
        body.append(_line(content))
    if habit.show_progress:
        left = f'    {completed}/{window_total} this {habit.window}'
        body.append(_line(_spread(left, _progress_bar(completed, window_total))))
    return _box('HABIT', today, body)


def render_chain(
    stack: HabitStack,
    habits: list[Habit],
    today: Optional[date] = None,
) -> str:
    if not habits:
        raise ValueError('chain has no habits')
    if today is None:
        today = date.today()
    body: list[str] = []
    for i, habit in enumerate(habits):
        prefix = '[ ] ' if i == 0 else '[+] '
        for content in _title_lines(habit.prints_as, prefix=prefix):
            body.append(_line(content))
    return _box('CHAIN', today, body)


def render_recurring(item: Recurring, today: Optional[date] = None) -> str:
    if today is None:
        today = date.today()
    body: list[str] = []
    for content in _title_lines(item.prints_as):
        body.append(_line(content))
    due_str = item.due_date.strftime('%Y-%m-%d')
    due_left = f'    due {due_str}'
    if item.priority == 'high':
        body.append(_line(_spread(due_left, '[!]')))
    else:
        body.append(_line(due_left))
    return _box('RECURRING', today, body)


def render_ondemand(task: Task, today: Optional[date] = None) -> str:
    if today is None:
        today = date.today()
    body: list[str] = []
    for content in _title_lines(task.title):
        body.append(_line(content))
    detail = _detail_line(task.estimated_minutes, task.energy_score)
    if detail:
        body.append(_line(detail))
    return _box('IF TIME', today, body)


def render_shopping(items: list[ShoppingItem], today: Optional[date] = None) -> str:
    if today is None:
        today = date.today()
    body: list[str] = []
    if not items:
        body.append(_line('    (nothing on list)'))
    else:
        for item in items:
            for content in _title_lines(item.title):
                body.append(_line(content))
    return _box('SHOPPING', today, body)


def render_morning_header(
    dt: date | datetime,
    task_count: int,
    energy_used: int,
    budget: int,
) -> str:
    if isinstance(dt, datetime):
        dt = dt.date()
    body: list[str] = []
    body.append(_line(f'    {task_count} tasks today'))
    energy_left = f'    energy {energy_used}/{budget}'
    body.append(_line(_spread(energy_left, _progress_bar(energy_used, budget))))
    return _box('MORNING', dt, body)
