"""Tests for agents/triage.py — score_energy, decompose_task, check_duplicate, parse_constraint_tag, extract_from_ramble."""
from datetime import date
from unittest.mock import patch

import pytest

from agents.triage import check_duplicate, decompose_task, extract_from_ramble, parse_constraint_tag, score_energy, triage_task
from db.models import Task


def _mock_call(response: str):
    """Return a patch context that makes agents.triage.call return response."""
    return patch("agents.triage.call", return_value=response)


# ── score_energy happy path ───────────────────────────────────────────────────

def test_score_energy_returns_score_and_minutes():
    with _mock_call('{"energy_score": 2, "estimated_minutes": 15}'):
        score, minutes = score_energy("Buy groceries")
    assert score == 2
    assert minutes == 15


def test_score_energy_null_minutes_returns_none():
    with _mock_call('{"energy_score": 3, "estimated_minutes": null}'):
        score, minutes = score_energy("Think about Q3 goals")
    assert score == 3
    assert minutes is None


def test_score_energy_high_effort_task():
    with _mock_call('{"energy_score": 5, "estimated_minutes": 240}'):
        score, minutes = score_energy("Migrate database schema")
    assert score == 5
    assert minutes == 240


def test_score_energy_includes_description_in_call():
    captured = {}

    def fake_call(messages, **kwargs):
        captured["content"] = messages[0]["content"]
        return '{"energy_score": 3, "estimated_minutes": 30}'

    with patch("agents.triage.call", side_effect=fake_call):
        score_energy("Call dentist", "Mon–Fri 9am–5pm only")

    assert "Call dentist" in captured["content"]
    assert "Mon–Fri 9am–5pm only" in captured["content"]


def test_score_energy_title_only_no_separator():
    captured = {}

    def fake_call(messages, **kwargs):
        captured["content"] = messages[0]["content"]
        return '{"energy_score": 1, "estimated_minutes": 2}'

    with patch("agents.triage.call", side_effect=fake_call):
        score_energy("Reply to email")

    assert captured["content"] == "Reply to email"


# ── score_energy fallback: (None, None) on any failure ───────────────────────

def test_score_energy_out_of_range_falls_back():
    with _mock_call('{"energy_score": 6, "estimated_minutes": 10}'):
        score, minutes = score_energy("Impossible task")
    assert score is None
    assert minutes is None


def test_score_energy_no_json_in_response_falls_back():
    with _mock_call("Sure, here is your score!"):
        score, minutes = score_energy("Vague task")
    assert score is None
    assert minutes is None


def test_score_energy_api_exception_falls_back():
    with patch("agents.triage.call", side_effect=RuntimeError("network error")):
        score, minutes = score_energy("Any task")
    assert score is None
    assert minutes is None


def test_score_energy_missing_energy_score_key_falls_back():
    with _mock_call('{"estimated_minutes": 10}'):
        score, minutes = score_energy("Missing key task")
    assert score is None
    assert minutes is None


def test_score_energy_json_embedded_in_prose():
    with _mock_call('Here is the result: {"energy_score": 4, "estimated_minutes": 60} done.'):
        score, minutes = score_energy("Complex task")
    assert score == 4
    assert minutes == 60


# ── decompose_task happy path ─────────────────────────────────────────────────

def test_decompose_returns_subtasks_for_complex_task():
    payload = '{"decomposable": true, "subtasks": ["Clean kitchen", "Vacuum living room", "Clean bathroom"]}'
    with _mock_call(payload):
        result = decompose_task("Clean the apartment")
    assert result == ["Clean kitchen", "Vacuum living room", "Clean bathroom"]


def test_decompose_returns_none_for_atomic_task():
    with _mock_call('{"decomposable": false}'):
        result = decompose_task("Buy groceries")
    assert result is None


def test_decompose_caps_at_five_subtasks():
    payload = '{"decomposable": true, "subtasks": ["a", "b", "c", "d", "e", "f", "g"]}'
    with _mock_call(payload):
        result = decompose_task("Giant task")
    assert result is not None
    assert len(result) == 5


def test_decompose_strips_whitespace_from_subtasks():
    payload = '{"decomposable": true, "subtasks": ["  Sort bills  ", " Pay outstanding invoices "]}'
    with _mock_call(payload):
        result = decompose_task("Sort out finances")
    assert result == ["Sort bills", "Pay outstanding invoices"]


def test_decompose_includes_description_in_call():
    captured = {}

    def fake_call(messages, **kwargs):
        captured["content"] = messages[0]["content"]
        return '{"decomposable": false}'

    with patch("agents.triage.call", side_effect=fake_call):
        decompose_task("Clean apartment", "focus on kitchen and bathrooms")

    assert "Clean apartment" in captured["content"]
    assert "focus on kitchen and bathrooms" in captured["content"]


def test_decompose_uses_sonnet_model():
    captured = {}

    def fake_call(messages, **kwargs):
        captured["model"] = kwargs.get("model")
        return '{"decomposable": false}'

    with patch("agents.triage.call", side_effect=fake_call):
        decompose_task("Some task")

    from agents.claude_client import SONNET
    assert captured["model"] == SONNET


# ── decompose_task fallback: None on any failure ──────────────────────────────

def test_decompose_api_exception_returns_none():
    with patch("agents.triage.call", side_effect=RuntimeError("timeout")):
        result = decompose_task("Any task")
    assert result is None


def test_decompose_no_json_returns_none():
    with _mock_call("This task is quite complex."):
        result = decompose_task("Complex thing")
    assert result is None


def test_decompose_empty_subtasks_list_returns_none():
    with _mock_call('{"decomposable": true, "subtasks": []}'):
        result = decompose_task("Edge case")
    assert result is None


def test_decompose_missing_subtasks_key_returns_none():
    with _mock_call('{"decomposable": true}'):
        result = decompose_task("Edge case 2")
    assert result is None


# ── check_duplicate happy path ────────────────────────────────────────────────

def _make_task(title: str) -> Task:
    return Task(title=title, source="telegram", status="backlog")


def test_check_duplicate_finds_match():
    existing = _make_task("Buy oat milk")
    payload = f'{{"duplicate": true, "matching_id": "{existing.id}"}}'
    with _mock_call(payload):
        is_dup, mid = check_duplicate("Get oat milk", [existing])
    assert is_dup is True
    assert mid == existing.id


def test_check_duplicate_no_match():
    existing = _make_task("Buy oat milk")
    with _mock_call('{"duplicate": false}'):
        is_dup, mid = check_duplicate("Go for a run", [existing])
    assert is_dup is False
    assert mid is None


def test_check_duplicate_empty_backlog_skips_api():
    called = []
    with patch("agents.triage.call", side_effect=lambda **kw: called.append(1) or "{}"):
        is_dup, mid = check_duplicate("Buy milk", [])
    assert is_dup is False
    assert mid is None
    assert called == []


# ── check_duplicate — phantom ID validation ──────────────────────────────────

def test_check_duplicate_ignores_phantom_id():
    existing = _make_task("Buy eggs")
    with _mock_call('{"duplicate": true, "matching_id": "00000000-0000-0000-0000-000000000000"}'):
        is_dup, mid = check_duplicate("Get eggs", [existing])
    assert is_dup is False
    assert mid is None


def test_check_duplicate_returns_false_on_api_failure():
    existing = _make_task("Some task")
    with patch("agents.triage.call", side_effect=RuntimeError("network error")):
        is_dup, mid = check_duplicate("Some task", [existing])
    assert is_dup is False
    assert mid is None


def test_check_duplicate_returns_false_on_no_json():
    existing = _make_task("Some task")
    with _mock_call("No JSON here."):
        is_dup, mid = check_duplicate("Some task", [existing])
    assert is_dup is False
    assert mid is None


def test_check_duplicate_uses_haiku_model():
    captured = {}

    def fake_call(messages, **kwargs):
        captured["model"] = kwargs.get("model")
        return '{"duplicate": false}'

    existing = _make_task("Buy milk")
    with patch("agents.triage.call", side_effect=fake_call):
        check_duplicate("Get milk", [existing])

    from agents.claude_client import HAIKU
    assert captured["model"] == HAIKU


def test_check_duplicate_sends_backlog_titles_to_api():
    captured = {}

    def fake_call(messages, **kwargs):
        captured["content"] = messages[0]["content"]
        return '{"duplicate": false}'

    t1 = _make_task("Clean kitchen")
    t2 = _make_task("Go for a run")
    with patch("agents.triage.call", side_effect=fake_call):
        check_duplicate("Tidy the kitchen", [t1, t2])

    assert "Clean kitchen" in captured["content"]
    assert "Go for a run" in captured["content"]
    assert t1.id in captured["content"]
    assert t2.id in captured["content"]


# ── triage_task combined call ─────────────────────────────────────────────────

def test_triage_task_returns_all_fields():
    response = '{"title": "Pay Mastercard", "energy_score": 1, "estimated_minutes": 5, "due_date": null, "note": null, "constraint_type": null, "constraint_note": null}'
    with _mock_call(response):
        title, energy, minutes, due, note, constraint, _ = triage_task("Pay Mastercard")
    assert title == "Pay Mastercard"
    assert energy == 1
    assert minutes == 5
    assert due is None
    assert note is None
    assert constraint is None


def test_triage_task_normalises_nl_title():
    response = '{"title": "Go for a run", "energy_score": 5, "estimated_minutes": 60, "due_date": "2026-06-09", "note": "tomorrow", "constraint_type": null, "constraint_note": null}'
    with _mock_call(response):
        from datetime import date
        title, energy, minutes, due, note, constraint, _ = triage_task("I want to go on a run tomorrow", today=date(2026, 6, 8))
    assert title == "Go for a run"
    assert energy == 5
    assert due == date(2026, 6, 9)
    assert note == "tomorrow"
    assert constraint is None


def test_triage_task_preserves_urgent_prefix():
    response = '{"title": "urgent: submit tax return", "energy_score": 3, "estimated_minutes": 30, "due_date": null, "note": null}'
    with _mock_call(response):
        title, *_ = triage_task("urgent: submit tax return")
    assert title.startswith("urgent:")


def test_triage_task_api_failure_returns_original_text():
    with patch("agents.triage.call", side_effect=RuntimeError("timeout")):
        title, energy, minutes, due, note, constraint, _ = triage_task("Some task")
    assert title == "Some task"
    assert energy is None
    assert due is None
    assert constraint is None


def test_triage_task_invalid_energy_raises_and_falls_back():
    response = '{"title": "Task", "energy_score": 99, "estimated_minutes": 10, "due_date": null, "note": null}'
    with _mock_call(response):
        title, energy, *_ = triage_task("Task")
    assert title == "Task"
    assert energy is None


def test_triage_task_invalid_due_date_is_ignored():
    response = '{"title": "Call dentist", "energy_score": 1, "estimated_minutes": 15, "due_date": "not-a-date", "note": "sometime", "constraint_type": null, "constraint_note": null}'
    with _mock_call(response):
        title, energy, minutes, due, note, constraint, _ = triage_task("Call dentist sometime")
    assert title == "Call dentist"
    assert due is None
    assert note == "sometime"
    assert constraint is None


def test_triage_task_passes_today_in_content():
    captured = {}

    def fake_call(messages, **kwargs):
        captured["content"] = messages[0]["content"]
        return '{"title": "Go for a run", "energy_score": 5, "estimated_minutes": 60, "due_date": null, "note": null}'

    with patch("agents.triage.call", side_effect=fake_call):
        from datetime import date
        triage_task("Go for a run", today=date(2026, 6, 8))

    assert "2026-06-08" in captured["content"]
    assert "Monday" in captured["content"]


def test_triage_task_uses_haiku_model():
    captured = {}

    def fake_call(messages, **kwargs):
        captured["model"] = kwargs.get("model")
        return '{"title": "Buy milk", "energy_score": 1, "estimated_minutes": 5, "due_date": null, "note": null}'

    with patch("agents.triage.call", side_effect=fake_call):
        triage_task("Buy milk")

    from agents.claude_client import HAIKU
    assert captured["model"] == HAIKU


def test_triage_task_nl_business_hours_constraint():
    response = '{"title": "Call dentist", "energy_score": 1, "estimated_minutes": 15, "due_date": "2026-06-09", "note": "tomorrow", "constraint_type": "business_hours", "constraint_note": "Mon–Fri 9am–5pm"}'
    with _mock_call(response):
        title, energy, minutes, due, note, constraint, _ = triage_task("Call dentist tomorrow, business hours only", today=date(2026, 6, 8))
    assert title == "Call dentist"
    assert constraint == {"type": "business_hours", "note": "Mon–Fri 9am–5pm"}


def test_triage_task_nl_weekend_only_constraint():
    response = '{"title": "Buy groceries", "energy_score": 2, "estimated_minutes": 45, "due_date": null, "note": null, "constraint_type": "weekend_only", "constraint_note": null}'
    with _mock_call(response):
        title, energy, minutes, due, note, constraint, _ = triage_task("Buy groceries, weekends only")
    assert constraint == {"type": "weekend_only"}
    assert "note" not in constraint


def test_triage_task_no_constraint_when_not_explicit():
    response = '{"title": "Call dentist", "energy_score": 1, "estimated_minutes": 15, "due_date": null, "note": null, "constraint_type": null, "constraint_note": null}'
    with _mock_call(response):
        title, energy, minutes, due, note, constraint, _ = triage_task("Call dentist")
    assert constraint is None


def test_triage_task_constraint_null_on_fallback():
    with patch("agents.triage.call", side_effect=RuntimeError("API down")):
        title, energy, minutes, due, note, constraint, _ = triage_task("Call dentist business hours only")
    assert constraint is None


def test_triage_task_is_appointment_true():
    response = '{"title": "Go to Casa Molina", "energy_score": 3, "estimated_minutes": 120, "due_date": "2026-06-22", "note": "Jun 22", "constraint_type": null, "constraint_note": null, "is_appointment": true}'
    with _mock_call(response):
        title, energy, minutes, due, note, constraint, is_appt = triage_task("Go to casa molina June 22")
    assert is_appt is True


def test_triage_task_is_appointment_false_for_action():
    response = '{"title": "Call dentist", "energy_score": 1, "estimated_minutes": 15, "due_date": null, "note": null, "constraint_type": null, "constraint_note": null, "is_appointment": false}'
    with _mock_call(response):
        title, energy, minutes, due, note, constraint, is_appt = triage_task("Call dentist")
    assert is_appt is False


def test_triage_task_is_appointment_defaults_false_when_absent():
    response = '{"title": "Buy milk", "energy_score": 1, "estimated_minutes": 10, "due_date": null, "note": null}'
    with _mock_call(response):
        title, energy, minutes, due, note, constraint, is_appt = triage_task("Buy milk")
    assert is_appt is False


# ── parse_constraint_tag ──────────────────────────────────────────────────────

def test_parse_constraint_tag_biz_shorthand():
    title, constraint = parse_constraint_tag("Call the doctor's office [biz]")
    assert title == "Call the doctor's office"
    assert constraint == {"type": "business_hours", "note": "Mon–Fri 9am–5pm"}


def test_parse_constraint_tag_business_full():
    title, constraint = parse_constraint_tag("Call insurance [business]")
    assert title == "Call insurance"
    assert constraint["type"] == "business_hours"


def test_parse_constraint_tag_biz_with_custom_note():
    title, constraint = parse_constraint_tag("Call Vancouver office [biz: 8am-4pm PT]")
    assert title == "Call Vancouver office"
    assert constraint == {"type": "business_hours", "note": "8am-4pm PT"}


def test_parse_constraint_tag_weekend():
    title, constraint = parse_constraint_tag("Groceries run [weekend]")
    assert title == "Groceries run"
    assert constraint == {"type": "weekend_only"}


def test_parse_constraint_tag_weekday():
    title, constraint = parse_constraint_tag("Call dentist [weekday]")
    assert title == "Call dentist"
    assert constraint == {"type": "weekday_only"}


def test_parse_constraint_tag_wday_alias():
    title, constraint = parse_constraint_tag("Dentist follow-up [wday]")
    assert constraint == {"type": "weekday_only"}


def test_parse_constraint_tag_custom_hours():
    title, constraint = parse_constraint_tag("Call Tokyo team [hours: 7am-3pm PT]")
    assert title == "Call Tokyo team"
    assert constraint == {"type": "custom_window", "note": "7am-3pm PT"}


def test_parse_constraint_tag_no_tag():
    title, constraint = parse_constraint_tag("Go for a run")
    assert title == "Go for a run"
    assert constraint is None


def test_parse_constraint_tag_unknown_tag_ignored():
    # Unknown tag — title returned unchanged, no constraint
    title, constraint = parse_constraint_tag("Buy groceries [organic]")
    assert title == "Buy groceries [organic]"
    assert constraint is None


def test_parse_constraint_tag_strips_whitespace():
    title, constraint = parse_constraint_tag("Call dentist  [biz]  ")
    assert title == "Call dentist"
    assert constraint is not None


def test_parse_constraint_tag_case_insensitive():
    _, c1 = parse_constraint_tag("Task [BIZ]")
    _, c2 = parse_constraint_tag("Task [Weekend]")
    assert c1["type"] == "business_hours"
    assert c2["type"] == "weekend_only"


# ── extract_from_ramble happy path ────────────────────────────────────────────

_RAMBLE_RESPONSE = """\
{"tasks": [
  {"title": "Call dentist", "urgent": true, "important": true, "note": null},
  {"title": "Submit quarterly report", "urgent": true, "important": true, "note": null},
  {"title": "Review finances", "urgent": false, "important": true, "note": null},
  {"title": "Reply to newsletter", "urgent": false, "important": false, "note": "low value"},
  {"title": "Clean junk drawer", "urgent": false, "important": false, "note": "not time-sensitive"}
]}"""


def test_extract_from_ramble_returns_all_tasks():
    with _mock_call(_RAMBLE_RESPONSE):
        result = extract_from_ramble("I have so much to do...")
    assert len(result) == 5


def test_extract_from_ramble_q1_tasks_are_urgent_and_important():
    with _mock_call(_RAMBLE_RESPONSE):
        result = extract_from_ramble("...")
    q1 = [t for t in result if t["urgent"] and t["important"]]
    assert len(q1) == 2
    assert any(t["title"] == "Call dentist" for t in q1)


def test_extract_from_ramble_q4_tasks_have_note():
    with _mock_call(_RAMBLE_RESPONSE):
        result = extract_from_ramble("...")
    dropped = [t for t in result if not t["important"]]
    assert all(t["note"] is not None for t in dropped)
    assert any(t["note"] == "low value" for t in dropped)


def test_extract_from_ramble_title_is_string():
    with _mock_call(_RAMBLE_RESPONSE):
        result = extract_from_ramble("...")
    assert all(isinstance(t["title"], str) and t["title"] for t in result)


# ── extract_from_ramble fallback ──────────────────────────────────────────────

def test_extract_from_ramble_api_exception_returns_empty():
    with patch("agents.triage.call", side_effect=RuntimeError("timeout")):
        result = extract_from_ramble("I need to do everything")
    assert result == []


def test_extract_from_ramble_invalid_json_returns_empty():
    with _mock_call("Sorry, I can't help with that."):
        result = extract_from_ramble("lots of things")
    assert result == []


def test_extract_from_ramble_missing_tasks_key_returns_empty():
    with _mock_call('{"items": []}'):
        result = extract_from_ramble("something")
    assert result == []


def test_extract_from_ramble_skips_entries_without_title():
    response = '{"tasks": [{"urgent": true, "important": true}, {"title": "Valid task", "urgent": false, "important": true, "note": null}]}'
    with _mock_call(response):
        result = extract_from_ramble("something")
    assert len(result) == 1
    assert result[0]["title"] == "Valid task"


def test_extract_from_ramble_uses_sonnet_model():
    captured = {}

    def fake_call(messages, **kwargs):
        captured["model"] = kwargs.get("model")
        return _RAMBLE_RESPONSE

    with patch("agents.triage.call", side_effect=fake_call):
        extract_from_ramble("I have so much on my plate")

    from agents.claude_client import SONNET
    assert captured["model"] == SONNET
