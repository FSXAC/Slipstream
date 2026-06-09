from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional
import uuid


def _new_id() -> str:
    return str(uuid.uuid4())


@dataclass
class Task:
    title: str
    id: str = field(default_factory=_new_id)
    description: Optional[str] = None
    status: str = "inbox"
    print_type: Optional[str] = None
    parent_id: Optional[str] = None
    source: str = "telegram"
    created_at: Optional[datetime] = None
    due_date: Optional[datetime] = None
    last_printed: Optional[datetime] = None
    carryover_count: int = 0
    constraints: Optional[dict] = None
    priority_score: Optional[float] = None
    energy_score: Optional[int] = None       # 1–5, set by triage; None = treat as 3
    estimated_minutes: Optional[int] = None  # triage estimate; informational only
    url: Optional[str] = None                # URL stripped from capture text; printed as QR


@dataclass
class Habit:
    name: str
    prints_as: str
    quota: int
    window: str
    id: str = field(default_factory=_new_id)
    preferred_days: list = field(default_factory=list)
    rest_days: list = field(default_factory=list)
    nudge_threshold: float = 0.5
    show_progress: bool = True
    energy_score: int = 3
    stage: str = 'developing'
    consecutive_windows: int = 0
    promoted_at: Optional[str] = None
    notes: Optional[str] = None
    active: bool = True


@dataclass
class HabitCompletion:
    habit_id: str
    completed_at: datetime
    window_start: datetime
    id: str = field(default_factory=_new_id)


@dataclass
class HabitStack:
    anchor_type: str
    anchor_id: str
    steps: list
    id: str = field(default_factory=_new_id)
    active: bool = True


@dataclass
class Recurring:
    name: str
    prints_as: str
    due_date: datetime
    recurrence: str
    advance_days: int
    id: str = field(default_factory=_new_id)
    priority: str = "medium"
    constraints: Optional[dict] = None
    last_completed: Optional[datetime] = None
    active: bool = True


@dataclass
class PrintLog:
    task_id: Optional[str]
    printed_at: datetime
    slip_text: str
    print_type: str
    id: str = field(default_factory=_new_id)
    outcome: str = "pending"


@dataclass
class ShoppingItem:
    title: str
    id: str = field(default_factory=_new_id)
    added_at: Optional[datetime] = None
    purchased_at: Optional[datetime] = None
