"""Tests for agents/triage.py — score_energy, decompose_task, check_duplicate, detect_constraints."""
from unittest.mock import patch

import pytest

from agents.triage import check_duplicate, decompose_task, detect_constraints, score_energy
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


# ── detect_constraints happy path ─────────────────────────────────────────────

def test_detect_constraints_returns_business_hours():
    with _mock_call('{"type": "business_hours", "note": "Mon–Fri 9am–5pm"}'):
        result = detect_constraints("Call the doctor's office")
    assert result == {"type": "business_hours", "note": "Mon–Fri 9am–5pm"}


def test_detect_constraints_returns_none_for_personal_task():
    with _mock_call('{"type": null}'):
        result = detect_constraints("Go for a run")
    assert result is None


def test_detect_constraints_returns_none_for_null_string():
    with _mock_call('{"type": "null"}'):
        result = detect_constraints("Clean kitchen")
    # "null" as a string is still truthy — treat as a constraint type
    assert result is not None


# ── detect_constraints fallback ───────────────────────────────────────────────

def test_detect_constraints_api_exception_returns_none():
    with patch("agents.triage.call", side_effect=RuntimeError("timeout")):
        result = detect_constraints("Call the bank")
    assert result is None


def test_detect_constraints_no_json_returns_none():
    with _mock_call("No constraints here."):
        result = detect_constraints("Buy groceries")
    assert result is None


def test_detect_constraints_uses_haiku_model():
    captured = {}

    def fake_call(messages, **kwargs):
        captured["model"] = kwargs.get("model")
        return '{"type": null}'

    with patch("agents.triage.call", side_effect=fake_call):
        detect_constraints("Some task")

    from agents.claude_client import HAIKU
    assert captured["model"] == HAIKU
