from __future__ import annotations

import pytest
from datetime import date, datetime

from agents.formatter import (
    _bottom_border,
    _detail_line,
    _display_width,
    _energy_label,
    _header_line,
    _line,
    _progress_bar,
    _separator,
    _title_lines,
    _top_border,
    _truncate,
    render_carryover,
    render_chain,
    render_habit,
    render_morning_header,
    render_ondemand,
    render_oneoff,
    render_recurring,
    render_shopping,
    render_subtask,
)
from config.settings import MIN_SLIP_LINES, SLIP_WIDTH
from db.models import Habit, HabitStack, Recurring, ShoppingItem, Task

TODAY = date(2026, 6, 7)


# ── Master invariant ──────────────────────────────────────────────────────────

def assert_valid_slip(slip: str) -> None:
    lines = slip.split('\n')
    for i, ln in enumerate(lines):
        w = _display_width(ln)
        assert w == SLIP_WIDTH, f"line {i}: width {w} != {SLIP_WIDTH}: {ln!r}"
    assert len(lines) >= MIN_SLIP_LINES, (
        f"slip has {len(lines)} lines, min is {MIN_SLIP_LINES}"
    )


# ── _display_width ────────────────────────────────────────────────────────────

class TestDisplayWidth:
    def test_ascii(self):
        assert _display_width('hello') == 5

    def test_empty(self):
        assert _display_width('') == 0

    def test_box_drawing_chars(self):
        assert _display_width('│─┌┐└┘├┤') == 8

    def test_ellipsis(self):
        assert _display_width('…') == 1

    def test_bracket_chars(self):
        assert _display_width('[ ]') == 3

    def test_emoji_is_width_2(self):
        # U+1F3CB WEIGHT LIFTER — codepoint >= 0x1F000
        assert _display_width('\U0001F3CB') == 2

    def test_variation_selector_ignored(self):
        # U+FE0F (Cf category) adds zero width
        assert _display_width('\U0001F3CB️') == 2

    def test_combining_mark_ignored(self):
        # combining grave accent (Mn) adds zero width
        assert _display_width('à') == 1

    def test_emoji_with_text(self):
        # U+1F4B3 CREDIT CARD (2) + space (1) + PAY (3) = 6
        assert _display_width('\U0001F4B3 PAY') == 6


# ── _truncate ─────────────────────────────────────────────────────────────────

class TestTruncate:
    def test_short_unchanged(self):
        assert _truncate('hello', 10) == 'hello'

    def test_exact_fit_unchanged(self):
        assert _truncate('hello', 5) == 'hello'

    def test_truncated_ends_with_ellipsis(self):
        result = _truncate('hello world', 7)
        assert result.endswith('…')

    def test_truncated_fits_budget(self):
        for budget in range(3, 15):
            result = _truncate('abcdefghijklmnop', budget)
            assert _display_width(result) <= budget

    def test_ascii_truncation(self):
        assert _truncate('abcde', 3) == 'ab…'


# ── Border helpers ────────────────────────────────────────────────────────────

class TestBorders:
    def test_top_border_width(self):
        assert _display_width(_top_border()) == SLIP_WIDTH

    def test_bottom_border_width(self):
        assert _display_width(_bottom_border()) == SLIP_WIDTH

    def test_separator_width(self):
        assert _display_width(_separator()) == SLIP_WIDTH

    def test_line_empty_width(self):
        assert _display_width(_line('')) == SLIP_WIDTH

    def test_line_full_content_width(self):
        assert _display_width(_line('x' * 38)) == SLIP_WIDTH

    def test_header_line_width(self):
        content = _header_line('TASK', TODAY)
        assert _display_width(content) == 38

    def test_header_line_contains_date(self):
        content = _header_line('TASK', TODAY)
        assert '2026-06-07' in content

    def test_header_line_no_date(self):
        content = _header_line('TASK', None)
        assert _display_width(content) == 38


# ── _energy_label ─────────────────────────────────────────────────────────────

class TestEnergyLabel:
    def test_all_levels(self):
        for i in range(1, 6):
            label = _energy_label(i)
            assert label == f'[{i}/5]'
            assert _display_width(label) == 5

    def test_clamp_low(self):
        assert _energy_label(0) == '[1/5]'

    def test_clamp_high(self):
        assert _energy_label(9) == '[5/5]'


# ── _progress_bar ─────────────────────────────────────────────────────────────

class TestProgressBar:
    def test_zero_completed(self):
        assert _progress_bar(0, 5) == '[----------]'

    def test_fully_completed(self):
        assert _progress_bar(5, 5) == '[##########]'

    def test_partial(self):
        result = _progress_bar(3, 5)
        assert '#' in result and '-' in result
        assert len(result) == 12

    def test_zero_total_no_error(self):
        assert _progress_bar(0, 0) == '[----------]'

    def test_over_quota_clamps(self):
        assert _progress_bar(10, 5) == '[##########]'

    def test_always_12_chars(self):
        for n in range(6):
            assert len(_progress_bar(n, 5)) == 12


# ── _title_lines ──────────────────────────────────────────────────────────────

class TestTitleLines:
    def test_short_title_single_line(self):
        lines = _title_lines('Short title')
        assert len(lines) == 1
        assert lines[0].startswith('[ ] ')

    def test_exact_fit_single_line(self):
        # 34 chars exactly fit with default prefix (38 - 4 = 34)
        text = 'a' * 34
        lines = _title_lines(text)
        assert len(lines) == 1

    def test_long_title_wraps(self):
        long_title = 'This is a very long title that needs to wrap onto a second line here'
        lines = _title_lines(long_title)
        assert len(lines) == 2
        assert lines[1].startswith('    ')

    def test_single_long_word_hard_truncates(self):
        lines = _title_lines('a' * 50)
        assert len(lines) == 1
        assert lines[0].endswith('…')

    def test_custom_prefix(self):
        lines = _title_lines('My habit', prefix='[<] ')
        assert lines[0].startswith('[<] ')

    def test_content_fits_in_38_cols(self):
        for content in _title_lines('A moderately long title for testing'):
            assert _display_width(content) <= 38


# ── _detail_line ──────────────────────────────────────────────────────────────

class TestDetailLine:
    def test_both_none_returns_none(self):
        assert _detail_line(None, None) is None

    def test_minutes_only(self):
        result = _detail_line(30, None)
        assert result is not None
        assert '~30min' in result

    def test_score_only(self):
        result = _detail_line(None, 4)
        assert result is not None
        assert '[4/5]' in result

    def test_both_present_spread(self):
        result = _detail_line(45, 2)
        assert '~45min' in result
        assert '[2/5]' in result
        assert _display_width(result) <= 38


# ── render_oneoff ─────────────────────────────────────────────────────────────

class TestRenderOneoff:
    def test_basic_valid_slip(self):
        assert_valid_slip(render_oneoff(Task(title='Write formatter module'), today=TODAY))

    def test_label_in_header(self):
        assert 'TASK' in render_oneoff(Task(title='T'), today=TODAY)

    def test_date_in_header(self):
        assert '2026-06-07' in render_oneoff(Task(title='T'), today=TODAY)

    def test_checkbox_present(self):
        assert '[ ]' in render_oneoff(Task(title='T'), today=TODAY)

    def test_with_time_and_energy(self):
        task = Task(title='Test task', estimated_minutes=30, energy_score=3)
        slip = render_oneoff(task, today=TODAY)
        assert_valid_slip(slip)
        assert '~30min' in slip
        assert '[3/5]' in slip

    def test_no_energy_no_time_no_detail_line(self):
        slip = render_oneoff(Task(title='Test task'), today=TODAY)
        assert_valid_slip(slip)
        assert '~' not in slip
        assert '/5]' not in slip

    def test_long_title_wraps(self):
        task = Task(title='This is a very long title that must wrap onto a second line')
        assert_valid_slip(render_oneoff(task, today=TODAY))

    def test_single_long_word_truncates(self):
        slip = render_oneoff(Task(title='a' * 50), today=TODAY)
        assert_valid_slip(slip)
        assert '…' in slip

    def test_constraint_note_appears(self):
        task = Task(
            title='Call client',
            constraints={'type': 'business_hours', 'note': 'Mon-Fri 9am-5pm'},
        )
        slip = render_oneoff(task, today=TODAY)
        assert_valid_slip(slip)
        assert '!' in slip

    def test_minimum_height(self):
        slip = render_oneoff(Task(title='Short'), today=TODAY)
        assert len(slip.split('\n')) >= MIN_SLIP_LINES


# ── render_carryover ──────────────────────────────────────────────────────────

class TestRenderCarryover:
    def test_valid_slip(self):
        assert_valid_slip(render_carryover(Task(title='Carry me over', carryover_count=1), today=TODAY))

    def test_label_is_carry(self):
        assert 'CARRY' in render_carryover(Task(title='T'), today=TODAY)

    def test_uses_return_marker(self):
        assert '[<]' in render_carryover(Task(title='T', carryover_count=1), today=TODAY)

    def test_day_count_correct(self):
        slip = render_carryover(Task(title='T', carryover_count=2), today=TODAY)
        assert 'day 3' in slip

    def test_energy_shown_when_set(self):
        slip = render_carryover(Task(title='T', carryover_count=1, energy_score=4), today=TODAY)
        assert_valid_slip(slip)
        assert '[4/5]' in slip


# ── render_subtask ────────────────────────────────────────────────────────────

class TestRenderSubtask:
    def test_valid_slip(self):
        assert_valid_slip(
            render_subtask(Task(title='Write tests', energy_score=2, estimated_minutes=15),
                           parent_title='Build formatter', today=TODAY)
        )

    def test_parent_title_shown(self):
        slip = render_subtask(Task(title='Write tests'), parent_title='Build formatter', today=TODAY)
        assert 're:' in slip
        assert 'Build formatter' in slip

    def test_long_parent_truncated(self):
        slip = render_subtask(Task(title='Subtask'), parent_title='A' * 60, today=TODAY)
        assert_valid_slip(slip)

    def test_label_is_subtask(self):
        slip = render_subtask(Task(title='T'), parent_title='P', today=TODAY)
        assert 'SUBTASK' in slip


# ── render_habit ──────────────────────────────────────────────────────────────

class TestRenderHabit:
    def test_valid_slip(self):
        habit = Habit(name='Morning run', prints_as='MORNING RUN', quota=5, window='week')
        assert_valid_slip(render_habit(habit, completed=3, window_total=5, today=TODAY))

    def test_uses_prints_as_not_name(self):
        habit = Habit(name='run', prints_as='MORNING RUN', quota=5, window='week')
        slip = render_habit(habit, completed=0, window_total=5, today=TODAY)
        # 'run' appears only inside 'MORNING RUN', not standalone
        assert 'MORNING RUN' in slip

    def test_emoji_prints_as_valid_width(self):
        habit = Habit(name='gym', prints_as='\U0001F3CB  GYM SESSION', quota=4, window='week')
        assert_valid_slip(render_habit(habit, completed=2, window_total=4, today=TODAY))

    def test_progress_bar_shown(self):
        habit = Habit(name='run', prints_as='RUN', quota=5, window='week', show_progress=True)
        slip = render_habit(habit, completed=3, window_total=5, today=TODAY)
        assert '[' in slip and '#' in slip

    def test_progress_bar_hidden(self):
        habit = Habit(name='run', prints_as='RUN', quota=5, window='week', show_progress=False)
        slip = render_habit(habit, completed=3, window_total=5, today=TODAY)
        assert_valid_slip(slip)
        assert '3/5 this week' not in slip

    def test_label_is_habit(self):
        habit = Habit(name='run', prints_as='RUN', quota=5, window='week')
        assert 'HABIT' in render_habit(habit, completed=0, window_total=5, today=TODAY)


# ── render_chain ──────────────────────────────────────────────────────────────

class TestRenderChain:
    @pytest.fixture
    def two_habits(self):
        return [
            Habit(name='run', prints_as='MORNING RUN', quota=5, window='week'),
            Habit(name='stretch', prints_as='STRETCHING', quota=5, window='week'),
        ]

    def test_valid_slip(self, two_habits):
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        assert_valid_slip(render_chain(stack, two_habits, today=TODAY))

    def test_first_has_checkbox(self, two_habits):
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        slip = render_chain(stack, two_habits, today=TODAY)
        body_lines = [ln for ln in slip.split('\n') if '[ ]' in ln or '[+]' in ln]
        assert body_lines[0].lstrip('│ ').startswith('[ ]')

    def test_subsequent_have_chain_marker(self):
        habits = [
            Habit(name='a', prints_as='A', quota=5, window='week'),
            Habit(name='b', prints_as='B', quota=5, window='week'),
            Habit(name='c', prints_as='C', quota=5, window='week'),
        ]
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        slip = render_chain(stack, habits, today=TODAY)
        assert '[+]' in slip

    def test_empty_habits_raises(self):
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        with pytest.raises(ValueError):
            render_chain(stack, [], today=TODAY)

    def test_single_habit_valid(self):
        habits = [Habit(name='run', prints_as='RUN', quota=5, window='week')]
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        assert_valid_slip(render_chain(stack, habits, today=TODAY))

    def test_label_is_chain(self, two_habits):
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        assert 'CHAIN' in render_chain(stack, two_habits, today=TODAY)


# ── render_recurring ──────────────────────────────────────────────────────────

class TestRenderRecurring:
    def _make(self, **kwargs):
        defaults = dict(
            name='Pay bill',
            prints_as='PAY MASTERCARD',
            due_date=datetime(2026, 7, 1),
            recurrence='monthly',
            advance_days=3,
        )
        defaults.update(kwargs)
        return Recurring(**defaults)

    def test_valid_slip(self):
        assert_valid_slip(render_recurring(self._make(), today=TODAY))

    def test_due_date_iso_format(self):
        assert '2026-07-01' in render_recurring(self._make(), today=TODAY)

    def test_high_priority_indicator(self):
        slip = render_recurring(self._make(priority='high'), today=TODAY)
        assert_valid_slip(slip)
        assert '[!]' in slip

    def test_medium_priority_no_indicator(self):
        assert '[!]' not in render_recurring(self._make(priority='medium'), today=TODAY)

    def test_emoji_prints_as_valid_width(self):
        item = self._make(prints_as='\U0001F4B3 PAY MASTERCARD')
        assert_valid_slip(render_recurring(item, today=TODAY))

    def test_label_is_recurring(self):
        assert 'RECURRING' in render_recurring(self._make(), today=TODAY)


# ── render_ondemand ───────────────────────────────────────────────────────────

class TestRenderOndemand:
    def test_valid_slip(self):
        assert_valid_slip(
            render_ondemand(Task(title='Read chapter 3', energy_score=1, estimated_minutes=20), today=TODAY)
        )

    def test_label_is_if_time(self):
        assert 'IF TIME' in render_ondemand(Task(title='T'), today=TODAY)

    def test_checkbox_present(self):
        assert '[ ]' in render_ondemand(Task(title='T'), today=TODAY)


# ── render_shopping ───────────────────────────────────────────────────────────

class TestRenderShopping:
    def test_valid_slip(self):
        items = [ShoppingItem(title='Milk'), ShoppingItem(title='Eggs')]
        assert_valid_slip(render_shopping(items, today=TODAY))

    def test_checkboxes_present(self):
        items = [ShoppingItem(title='Milk'), ShoppingItem(title='Coffee')]
        assert '[ ]' in render_shopping(items, today=TODAY)

    def test_empty_list_no_error(self):
        slip = render_shopping([], today=TODAY)
        assert_valid_slip(slip)
        assert 'nothing' in slip.lower()

    def test_many_items_all_valid_width(self):
        items = [ShoppingItem(title=f'Item {i}') for i in range(12)]
        slip = render_shopping(items, today=TODAY)
        for ln in slip.split('\n'):
            assert _display_width(ln) == SLIP_WIDTH

    def test_many_items_can_exceed_min_height(self):
        items = [ShoppingItem(title=f'Item {i}') for i in range(12)]
        slip = render_shopping(items, today=TODAY)
        assert len(slip.split('\n')) > MIN_SLIP_LINES

    def test_label_is_shopping(self):
        assert 'SHOPPING' in render_shopping([], today=TODAY)


# ── render_morning_header ─────────────────────────────────────────────────────

class TestRenderMorningHeader:
    def test_valid_slip(self):
        assert_valid_slip(render_morning_header(TODAY, task_count=5, energy_used=11, budget=14))

    def test_label_is_morning(self):
        assert 'MORNING' in render_morning_header(TODAY, task_count=5, energy_used=11, budget=14)

    def test_task_count_present(self):
        assert '6' in render_morning_header(TODAY, task_count=6, energy_used=8, budget=14)

    def test_energy_present(self):
        slip = render_morning_header(TODAY, task_count=4, energy_used=9, budget=14)
        assert '9' in slip
        assert '14' in slip

    def test_accepts_datetime(self):
        dt = datetime(2026, 6, 7, 7, 0, 0)
        assert_valid_slip(render_morning_header(dt, task_count=3, energy_used=6, budget=14))

    def test_progress_bar_present(self):
        slip = render_morning_header(TODAY, task_count=4, energy_used=7, budget=14)
        assert '[' in slip and '#' in slip


# ── DummyPrinter ──────────────────────────────────────────────────────────────

class TestDummyPrinter:
    def test_captures_text(self):
        from tests.helpers import DummyPrinter
        p = DummyPrinter()
        p.text('hello')
        p.text(' world')
        assert p.getvalue() == 'hello world'

    def test_cut_appends_separator(self):
        from tests.helpers import DummyPrinter
        p = DummyPrinter()
        p.text('slip')
        p.cut()
        assert '-' * 42 in p.getvalue()

    def test_save_writes_file(self, tmp_path):
        from tests.helpers import DummyPrinter
        p = DummyPrinter()
        p.text('test output')
        out = tmp_path / 'preview.txt'
        p.save(out)
        assert out.read_text(encoding='utf-8') == 'test output'

    def test_print_slips_to_file(self, tmp_path):
        from tests.helpers import print_slips_to_file
        slips = [
            render_oneoff(Task(title='Task one'), today=TODAY),
            render_oneoff(Task(title='Task two'), today=TODAY),
        ]
        out = tmp_path / 'batch.txt'
        print_slips_to_file(slips, out)
        content = out.read_text(encoding='utf-8')
        assert 'Task one' in content
        assert 'Task two' in content
        assert '-' * 42 in content
