from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


Sensitivity = Literal["gentle", "balanced", "strict"]
ReviewState = Literal["unreviewed", "correct", "false_alarm"]


@dataclass(slots=True)
class SessionConfig:
    goal: str
    duration_minutes: int = 30
    break_minutes: int = 5
    pomodoro_rounds: int = 4
    auto_start_phases: bool = True
    timer_preset: str = "custom"
    camera_index: int = 0
    sensitivity: Sensitivity = "balanced"
    screen_monitoring: bool = True
    distraction_notifications: bool = True
    phone_alert_seconds: int = 8
    absence_alert_seconds: int = 12
    away_alert_seconds: int = 20
    screen_alert_seconds: int = 20
    cooldown_seconds: int = 90
    allow_rules: list[str] = field(default_factory=list)
    distraction_rules: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Evidence:
    timestamp: float
    source: Literal["camera", "screen", "system"]
    label: str
    confidence: float
    reason: str


@dataclass(slots=True)
class EventTrigger:
    category: Literal["phone", "absence", "away", "screen"]
    started_at: float
    triggered_at: float
    reason: str
    confidence: float


@dataclass(slots=True)
class DistractionEvent:
    id: str
    session_id: str
    category: str
    started_at: float
    triggered_at: float
    reason: str
    confidence: float
    review_state: ReviewState
    webcam_path: str | None
    screen_path: str | None
    created_at: float


@dataclass(slots=True)
class SessionSummary:
    id: str
    goal: str
    started_at: float
    ended_at: float | None
    planned_minutes: int
    status: str
    study_seconds: float
    distracted_seconds: float
    break_seconds: float
    completed_rounds: int
    stats_available: bool
