from __future__ import annotations

import pytest
from datetime import date, datetime

from agents.formatter import (
    _detail_line,
    _display_width,
    _energy_label,
    _habit_slots,
    _rule_header,
    _title_lines,
    _truncate,
    render_carryover,
    render_carryover_summary,
    render_chain,
    render_habit,
    render_maintenance_block,
    render_oneoff,
    render_recurring,
    render_shopping,
    render_subtask,
)
from config.settings import SLIP_WIDTH
from db.models import Habit, HabitStack, Recurring, ShoppingItem, Task

TODAY = date(2026, 6, 7)  # Sunday, weekday=6, days_left=1


# ── Master invariant ──────────────────────────────────────────────────────────

def assert_valid_slip(slip: str) -> None:
    lines = slip.split('\n')
    assert len(lines) >= 2, f"slip has only {len(lines)} lines"
    assert _display_width(lines[0]) == SLIP_WIDTH, (
        f"header width {_display_width(lines[0])} != {SLIP_WIDTH}: {lines[0]!r}"
    )
    for i, ln in enumerate(lines):
        w = _display_width(ln)
        assert w <= SLIP_WIDTH, f"line {i}: width {w} > {SLIP_WIDTH}: {ln!r}"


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
        assert _display_width('\U0001F3CB') == 2

    def test_variation_selector_ignored(self):
        assert _display_width('\U0001F3CB️') == 2

    def test_combining_mark_ignored(self):
        assert _display_width('à') == 1

    def test_emoji_with_text(self):
        assert _display_width('\U0001F4B3 PAY') == 6


# ── _truncate ─────────────────────────────────────────────────────────────────

class TestTruncate:
    def test_short_unchanged(self):
        assert _truncate('hello', 10) == 'hello'

    def test_exact_fit_unchanged(self):
        assert _truncate('hello', 5) == 'hello'

    def test_truncated_ends_with_ellipsis(self):
        assert _truncate('hello world', 7).endswith('…')

    def test_truncated_fits_budget(self):
        for budget in range(3, 15):
            result = _truncate('abcdefghijklmnop', budget)
            assert _display_width(result) <= budget

    def test_ascii_truncation(self):
        assert _truncate('abcde', 3) == 'ab…'


# ── _rule_header ──────────────────────────────────────────────────────────────

class TestRuleHeader:
    def test_exactly_slip_width(self):
        assert _display_width(_rule_header('TASK', TODAY)) == SLIP_WIDTH

    def test_label_present(self):
        assert 'TASK' in _rule_header('TASK', TODAY)

    def test_date_present(self):
        assert '2026-06-07' in _rule_header('TASK', TODAY)

    def test_no_date_still_slip_width(self):
        assert _display_width(_rule_header('TASK', None)) == SLIP_WIDTH

    def test_carry_n_label(self):
        h = _rule_header('CARRY(3)', TODAY)
        assert 'CARRY(3)' in h
        assert _display_width(h) == SLIP_WIDTH

    def test_long_label_still_valid(self):
        h = _rule_header('RECURRING', TODAY)
        assert _display_width(h) == SLIP_WIDTH

    def test_starts_with_double_dash(self):
        assert _rule_header('TASK', TODAY).startswith('-- ')

    def test_accepts_datetime(self):
        dt = datetime(2026, 6, 7, 7, 0, 0)
        h = _rule_header('TASK', dt)
        assert '2026-06-07' in h
        assert _display_width(h) == SLIP_WIDTH


# ── _energy_label ─────────────────────────────────────────────────────────────

class TestEnergyLabel:
    def test_all_levels(self):
        for i in range(1, 6):
            label = _energy_label(i)
            assert label == f'E={i}'
            assert _display_width(label) == 3

    def test_clamp_low(self):
        assert _energy_label(0) == 'E=1'

    def test_clamp_high(self):
        assert _energy_label(9) == 'E=5'

    def test_always_3_chars(self):
        for i in range(1, 6):
            assert len(_energy_label(i)) == 3


# ── _habit_slots ──────────────────────────────────────────────────────────────

class TestHabitSlots:
    def test_exactly_slip_width(self):
        assert _display_width(_habit_slots(3, 5, 1)) == SLIP_WIDTH

    def test_zero_completions_quota7(self):
        result = _habit_slots(0, 7, 7)
        assert '(- - - - - - -)' in result

    def test_partial_completions_quota5(self):
        # quota=5 → 5 visual slots
        result = _habit_slots(2, 5, 5)
        assert '(X X - - -)' in result

    def test_partial_completions_quota3(self):
        result = _habit_slots(1, 3, 5)
        assert '(X - -)' in result

    def test_full_completions_quota7(self):
        result = _habit_slots(7, 7, 1)
        assert '(X X X X X X X)' in result

    def test_quota_above_7_caps_visual_at_7(self):
        # high quota: visual still 7 slots, label shows true quota
        result = _habit_slots(3, 20, 10)
        assert '(X X X - - - -)' in result
        assert '3/20' in result

    def test_completion_count_shows_true_quota(self):
        # completed=3, quota=5 → label 3/5 not 3/7
        assert '3/5' in _habit_slots(3, 5, 4)

    def test_over_completions_clamped_to_display_slots(self):
        result = _habit_slots(10, 7, 2)
        assert '(X X X X X X X)' in result

    def test_days_left_present(self):
        assert '1d left' in _habit_slots(2, 5, 1)
        assert '7d left' in _habit_slots(0, 5, 7)

    def test_always_slip_width_various(self):
        for quota in range(1, 8):
            for completed in range(quota + 1):
                for days in range(1, 8):
                    assert _display_width(_habit_slots(completed, quota, days)) == SLIP_WIDTH


# ── _title_lines ──────────────────────────────────────────────────────────────

class TestTitleLines:
    def test_short_title_single_line(self):
        lines = _title_lines('Short title')
        assert len(lines) == 1
        assert lines[0] == 'Short title'

    def test_exact_fit_single_line(self):
        # budget = SLIP_WIDTH (no prefix)
        text = 'a' * SLIP_WIDTH
        lines = _title_lines(text)
        assert len(lines) == 1

    def test_long_title_wraps(self):
        long_title = 'This is a very long title that needs to wrap onto a second line here today'
        lines = _title_lines(long_title)
        assert len(lines) == 2

    def test_single_long_word_hard_truncates(self):
        lines = _title_lines('a' * 50)
        assert len(lines) == 1
        assert lines[0].endswith('…')

    def test_custom_prefix(self):
        lines = _title_lines('My habit', prefix='[<] ')
        assert lines[0].startswith('[<] ')

    def test_content_fits_in_slip_width(self):
        for content in _title_lines('A moderately long title for testing'):
            assert _display_width(content) <= SLIP_WIDTH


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
        assert 'E=4' in result

    def test_both_present_right_floated(self):
        result = _detail_line(45, 2)
        assert '~45min' in result
        assert 'E=2' in result
        assert _display_width(result) == SLIP_WIDTH

    def test_energy_and_time_together(self):
        result = _detail_line(30, 3)
        # Both appear, time before energy
        ti = result.index('~30min')
        ei = result.index('E=3')
        assert ti < ei

    def test_right_floated_no_leading_content(self):
        result = _detail_line(20, 1)
        assert result.startswith(' ')


# ── render_oneoff ─────────────────────────────────────────────────────────────

class TestRenderOneoff:
    def test_basic_valid_slip(self):
        assert_valid_slip(render_oneoff(Task(title='Write formatter module'), today=TODAY))

    def test_label_in_header(self):
        assert 'TASK' in render_oneoff(Task(title='T'), today=TODAY)

    def test_date_in_header(self):
        assert '2026-06-07' in render_oneoff(Task(title='T'), today=TODAY)

    def test_header_starts_with_dashes(self):
        slip = render_oneoff(Task(title='T'), today=TODAY)
        assert slip.split('\n')[0].startswith('-- TASK')

    def test_no_checkbox(self):
        assert '[ ]' not in render_oneoff(Task(title='T'), today=TODAY)

    def test_with_time_and_energy(self):
        task = Task(title='Test task', estimated_minutes=30, energy_score=3)
        slip = render_oneoff(task, today=TODAY)
        assert_valid_slip(slip)
        assert '~30min' in slip
        assert 'E=3' in slip

    def test_no_energy_no_time_no_detail_line(self):
        slip = render_oneoff(Task(title='Test task'), today=TODAY)
        assert_valid_slip(slip)
        assert '~' not in slip
        assert 'E=' not in slip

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

    def test_no_box_drawing_borders(self):
        slip = render_oneoff(Task(title='T'), today=TODAY)
        assert '│' not in slip
        assert '┌' not in slip
        assert '└' not in slip


# ── render_carryover ──────────────────────────────────────────────────────────

class TestRenderCarryover:
    def test_valid_slip(self):
        assert_valid_slip(render_carryover(Task(title='Carry me over', carryover_count=1), today=TODAY))

    def test_label_contains_carry_n(self):
        slip = render_carryover(Task(title='T', carryover_count=2), today=TODAY)
        assert 'CARRY(3)' in slip

    def test_label_n_is_count_plus_one(self):
        for count in range(5):
            slip = render_carryover(Task(title='T', carryover_count=count), today=TODAY)
            assert f'CARRY({count + 1})' in slip

    def test_uses_return_marker(self):
        assert '[<]' in render_carryover(Task(title='T', carryover_count=1), today=TODAY)

    def test_no_day_count_in_body(self):
        slip = render_carryover(Task(title='T', carryover_count=2), today=TODAY)
        body_lines = slip.split('\n')[1:]
        assert not any('day ' in ln for ln in body_lines)

    def test_energy_shown_when_set(self):
        slip = render_carryover(Task(title='T', carryover_count=1, energy_score=4), today=TODAY)
        assert_valid_slip(slip)
        assert 'E=4' in slip

    def test_time_and_energy_right_floated(self):
        slip = render_carryover(
            Task(title='T', carryover_count=1, energy_score=2, estimated_minutes=20),
            today=TODAY,
        )
        detail_line = [ln for ln in slip.split('\n') if '~' in ln][0]
        assert detail_line.endswith('E=2')


# ── render_carryover_summary ──────────────────────────────────────────────────

class TestRenderCarryoverSummary:
    def test_valid_slip(self):
        tasks = [Task(title='Do laundry', carryover_count=1), Task(title='Email Bob', carryover_count=2)]
        assert_valid_slip(render_carryover_summary(tasks, today=TODAY))

    def test_header_is_carryover(self):
        slip = render_carryover_summary([Task(title='X', carryover_count=1)], today=TODAY)
        assert slip.startswith('-- CARRY-OVER')

    def test_lists_all_tasks(self):
        tasks = [Task(title='Alpha', carryover_count=1), Task(title='Beta', carryover_count=1)]
        slip = render_carryover_summary(tasks, today=TODAY)
        assert 'Alpha' in slip and 'Beta' in slip

    def test_one_line_per_task(self):
        tasks = [Task(title=f'task {i}', carryover_count=1) for i in range(5)]
        slip = render_carryover_summary(tasks, today=TODAY)
        # header + one body line per task
        assert len(slip.split('\n')) == 1 + len(tasks)

    def test_shows_carry_count(self):
        slip = render_carryover_summary([Task(title='X', carryover_count=2)], today=TODAY)
        assert '(3)' in slip

    def test_long_title_truncated_within_width(self):
        slip = render_carryover_summary(
            [Task(title='A very long task title that will not fit on one line at all', carryover_count=1)],
            today=TODAY,
        )
        assert_valid_slip(slip)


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
        assert 'MORNING RUN' in slip

    def test_emoji_prints_as_valid_width(self):
        habit = Habit(name='gym', prints_as='\U0001F3CB  GYM SESSION', quota=4, window='week')
        assert_valid_slip(render_habit(habit, completed=2, window_total=4, today=TODAY))

    def test_slots_shown_when_show_progress(self):
        habit = Habit(name='run', prints_as='RUN', quota=5, window='week', show_progress=True)
        slip = render_habit(habit, completed=3, window_total=5, today=TODAY)
        assert '(X X X - -)' in slip

    def test_slots_hidden_when_no_show_progress(self):
        habit = Habit(name='run', prints_as='RUN', quota=5, window='week', show_progress=False)
        slip = render_habit(habit, completed=3, window_total=5, today=TODAY)
        assert_valid_slip(slip)
        assert '(X' not in slip

    def test_completion_count_in_slots(self):
        habit = Habit(name='run', prints_as='RUN', quota=5, window='week', show_progress=True)
        slip = render_habit(habit, completed=2, window_total=5, today=TODAY)
        assert '2/5' in slip

    def test_days_left_in_slots(self):
        # TODAY is Sunday (weekday=6), days_left = 7-6 = 1
        habit = Habit(name='run', prints_as='RUN', quota=5, window='week', show_progress=True)
        slip = render_habit(habit, completed=1, window_total=5, today=TODAY)
        assert '1d left' in slip

    def test_label_is_habit(self):
        habit = Habit(name='run', prints_as='RUN', quota=5, window='week')
        assert 'HABIT' in render_habit(habit, completed=0, window_total=5, today=TODAY)

    def test_monday_gives_7d_left(self):
        monday = date(2026, 6, 8)  # Monday after TODAY (Sunday)
        habit = Habit(name='run', prints_as='RUN', quota=5, window='week', show_progress=True)
        slip = render_habit(habit, completed=0, window_total=5, today=monday)
        assert '7d left' in slip

    def test_developing_habit_has_star_marker(self):
        habit = Habit(name='run', prints_as='RUN', quota=5, window='week', stage='developing')
        slip = render_habit(habit, completed=0, window_total=5, today=TODAY)
        title_line = slip.split('\n')[1]
        assert title_line == '[*] RUN'

    def test_maintaining_habit_has_no_star_marker(self):
        habit = Habit(name='run', prints_as='RUN', quota=5, window='week', stage='maintaining')
        slip = render_habit(habit, completed=0, window_total=5, today=TODAY)
        title_line = slip.split('\n')[1]
        assert title_line == 'RUN'
        assert '[*]' not in slip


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

    def test_first_developing_habit_has_star_marker(self, two_habits):
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        slip = render_chain(stack, two_habits, today=TODAY)
        body_lines = slip.split('\n')[1:]
        assert body_lines[0] == '[*] MORNING RUN'

    def test_first_maintaining_habit_has_no_marker(self):
        habits = [
            Habit(name='run', prints_as='MORNING RUN', quota=5, window='week', stage='maintaining'),
            Habit(name='stretch', prints_as='STRETCHING', quota=5, window='week', stage='maintaining'),
        ]
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        slip = render_chain(stack, habits, today=TODAY)
        body_lines = slip.split('\n')[1:]
        assert body_lines[0] == 'MORNING RUN'

    def test_no_checkbox(self, two_habits):
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        slip = render_chain(stack, two_habits, today=TODAY)
        assert '[ ]' not in slip

    def test_vertical_connector_between_habits(self):
        habits = [
            Habit(name='a', prints_as='A', quota=5, window='week'),
            Habit(name='b', prints_as='B', quota=5, window='week'),
            Habit(name='c', prints_as='C', quota=5, window='week'),
        ]
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        slip = render_chain(stack, habits, today=TODAY)
        assert ' │' in slip
        assert '[+]' not in slip

    def test_connector_count_matches_gaps(self):
        # 3 habits → 2 connectors
        habits = [
            Habit(name='a', prints_as='A', quota=5, window='week'),
            Habit(name='b', prints_as='B', quota=5, window='week'),
            Habit(name='c', prints_as='C', quota=5, window='week'),
        ]
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        slip = render_chain(stack, habits, today=TODAY)
        assert slip.count(' │') == 2

    def test_single_habit_no_connector(self):
        habits = [Habit(name='run', prints_as='RUN', quota=5, window='week')]
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        slip = render_chain(stack, habits, today=TODAY)
        assert ' │' not in slip
        assert_valid_slip(slip)

    def test_empty_habits_raises(self):
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        with pytest.raises(ValueError):
            render_chain(stack, [], today=TODAY)

    def test_label_is_chain(self, two_habits):
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        assert 'CHAIN' in render_chain(stack, two_habits, today=TODAY)

    def test_progress_shown_when_provided(self, two_habits):
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        slip = render_chain(stack, two_habits, today=TODAY, progress=[(2, 5), (1, 5)])
        assert '2/5' in slip
        assert '1/5' in slip

    def test_progress_omitted_without_arg(self, two_habits):
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        slip = render_chain(stack, two_habits, today=TODAY)
        assert '/5' not in slip

    def test_progress_valid_width(self, two_habits):
        # progress lines must also respect the 42-char invariant
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        assert_valid_slip(render_chain(stack, two_habits, today=TODAY, progress=[(3, 5), (0, 5)]))

    def test_mixed_stages_in_chain(self):
        habits = [
            Habit(name='a', prints_as='GYM', quota=5, window='week', stage='developing'),
            Habit(name='b', prints_as='PROTEIN', quota=5, window='week', stage='maintaining'),
        ]
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        slip = render_chain(stack, habits, today=TODAY)
        lines = slip.split('\n')
        assert '[*] GYM' in lines
        assert 'PROTEIN' in slip
        # maintaining member must NOT have [*]
        assert '[*] PROTEIN' not in slip


# ── render_maintenance_block ──────────────────────────────────────────────────

class TestRenderMaintenanceBlock:
    @pytest.fixture
    def two_maintaining(self):
        return [
            Habit(name='run', prints_as='MORNING RUN', quota=5, window='week', stage='maintaining'),
            Habit(name='read', prints_as='READ', quota=3, window='week', stage='maintaining'),
        ]

    def test_valid_slip_standalone_habits(self, two_maintaining):
        slip = render_maintenance_block(
            habits=two_maintaining,
            stacks=[],
            today=TODAY,
            habit_progress=[(3, 5), (2, 3)],
        )
        assert_valid_slip(slip)

    def test_label_is_maintain(self, two_maintaining):
        slip = render_maintenance_block(
            habits=two_maintaining,
            stacks=[],
            today=TODAY,
        )
        assert 'MAINTAIN' in slip

    def test_circle_prefix_on_habits(self, two_maintaining):
        slip = render_maintenance_block(
            habits=two_maintaining,
            stacks=[],
            today=TODAY,
        )
        assert '○ MORNING RUN' in slip
        assert '○ READ' in slip

    def test_progress_shown_with_progress_arg(self, two_maintaining):
        slip = render_maintenance_block(
            habits=two_maintaining,
            stacks=[],
            today=TODAY,
            habit_progress=[(3, 5), (2, 3)],
        )
        assert '3/5' in slip
        assert '2/3' in slip

    def test_progress_omitted_without_arg(self, two_maintaining):
        slip = render_maintenance_block(
            habits=two_maintaining,
            stacks=[],
            today=TODAY,
        )
        assert '/5' not in slip
        assert '/3' not in slip

    def test_valid_slip_with_stack(self):
        habits = [
            Habit(name='med', prints_as='MEDITATE', quota=5, window='week', stage='maintaining'),
            Habit(name='jnl', prints_as='JOURNAL', quota=5, window='week', stage='maintaining'),
        ]
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        slip = render_maintenance_block(
            habits=[],
            stacks=[(stack, habits)],
            today=TODAY,
            stack_progress=[[(2, 5), (1, 5)]],
        )
        assert_valid_slip(slip)
        assert '○ MEDITATE' in slip
        assert '○ JOURNAL' in slip
        assert ' │' in slip

    def test_stack_progress_shown(self):
        habits = [
            Habit(name='med', prints_as='MEDITATE', quota=5, window='week', stage='maintaining'),
            Habit(name='jnl', prints_as='JOURNAL', quota=5, window='week', stage='maintaining'),
        ]
        stack = HabitStack(anchor_type='time', anchor_id='morning', steps=[])
        slip = render_maintenance_block(
            habits=[],
            stacks=[(stack, habits)],
            today=TODAY,
            stack_progress=[[(2, 5), (1, 5)]],
        )
        assert '2/5' in slip
        assert '1/5' in slip

    def test_all_lines_within_slip_width(self, two_maintaining):
        slip = render_maintenance_block(
            habits=two_maintaining,
            stacks=[],
            today=TODAY,
            habit_progress=[(3, 5), (2, 3)],
        )
        for ln in slip.split('\n'):
            assert _display_width(ln) <= SLIP_WIDTH

    def test_empty_habits_and_stacks_still_renders(self):
        # A block with no content renders a header-only slip without crashing.
        # In practice _build_maintenance_block returns [] when there's nothing to show.
        slip = render_maintenance_block(habits=[], stacks=[], today=TODAY)
        assert 'MAINTAIN' in slip
        assert _display_width(slip.split('\n')[0]) == SLIP_WIDTH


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

    def test_many_items_all_within_slip_width(self):
        items = [ShoppingItem(title=f'Item {i}') for i in range(12)]
        slip = render_shopping(items, today=TODAY)
        for ln in slip.split('\n'):
            assert _display_width(ln) <= SLIP_WIDTH

    def test_label_is_shopping(self):
        assert 'SHOPPING' in render_shopping([], today=TODAY)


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

    def test_qr_captured(self):
        from tests.helpers import DummyPrinter
        p = DummyPrinter()
        p.qr('hello world')
        assert '[QR:hello world]' in p.getvalue()

    def test_set_is_noop(self):
        from tests.helpers import DummyPrinter
        p = DummyPrinter()
        p.set(align='left')
        assert p.getvalue() == ''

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
