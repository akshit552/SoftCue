from __future__ import annotations

from dataclasses import dataclass

from .models import Evidence, EventTrigger, Sensitivity


@dataclass(frozen=True, slots=True)
class TemporalRules:
    phone_seconds: float = 8.0
    absence_seconds: float = 25.0
    away_seconds: float = 25.0
    screen_seconds: float = 20.0
    cooldown_seconds: float = 90.0

    @classmethod
    def for_sensitivity(cls, sensitivity: Sensitivity) -> "TemporalRules":
        if sensitivity == "strict":
            return cls(5.0, 8.0, 12.0, 12.0, 60.0)
        if sensitivity == "gentle":
            return cls(12.0, 25.0, 35.0, 35.0, 120.0)
        return cls(8.0, 12.0, 20.0, 20.0, 90.0)

    def threshold_for(self, category: str) -> float:
        return {
            "phone": self.phone_seconds,
            "absence": self.absence_seconds,
            "away": self.away_seconds,
            "screen": self.screen_seconds,
        }[category]


POSITIVE_LABELS = {
    "phone_present": "phone",
    "person_absent": "absence",
    "away": "away",
    "screen_distracting": "screen",
}

CLEAR_LABELS = {
    "no_phone": ("phone",),
    "person_present": ("absence",),
    "study_pose": ("away",),
    "screen_related": ("screen",),
    "screen_uncertain": ("screen",),
}

# Camera detections can flicker for an occasional frame. Require a short run of
# clear evidence before abandoning an in-progress camera candidate.
CLEAR_GRACE_SECONDS = {
    "phone": 2.0,
    "absence": 1.0,
    "away": 1.5,
    "screen": 0.0,
}


class DistractionStateMachine:
    """Converts sustained evidence into rate-limited alert decisions."""

    def __init__(self, rules: TemporalRules | None = None) -> None:
        self.rules = rules or TemporalRules()
        self.paused = True
        self._candidate_since: dict[str, float] = {}
        self._candidate_reason: dict[str, str] = {}
        self._candidate_confidence: dict[str, float] = {}
        self._last_trigger_at: dict[str, float] = {}
        self._clear_since: dict[str, float] = {}

    def reset(self, rules: TemporalRules | None = None) -> None:
        if rules is not None:
            self.rules = rules
        self._candidate_since.clear()
        self._candidate_reason.clear()
        self._candidate_confidence.clear()
        self._last_trigger_at.clear()
        self._clear_since.clear()
        self.paused = True

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        if paused:
            self._candidate_since.clear()
            self._candidate_reason.clear()
            self._candidate_confidence.clear()
            self._clear_since.clear()

    def process(self, evidence: Evidence) -> EventTrigger | None:
        if self.paused:
            return None

        clear_categories = CLEAR_LABELS.get(evidence.label)
        if clear_categories:
            for category in clear_categories:
                self._process_clear(category, evidence.timestamp)
            return None

        category = POSITIVE_LABELS.get(evidence.label)
        if category is None:
            return None
        clear_started = self._clear_since.get(category)
        if clear_started is not None:
            grace = CLEAR_GRACE_SECONDS.get(category, 0.0)
            if evidence.timestamp - clear_started >= grace:
                self._clear(category)
            else:
                self._clear_since.pop(category, None)

        if category not in self._candidate_since:
            self._candidate_since[category] = evidence.timestamp
            self._candidate_reason[category] = evidence.reason
            self._candidate_confidence[category] = evidence.confidence
            return None

        self._candidate_confidence[category] = max(
            self._candidate_confidence[category], evidence.confidence
        )
        elapsed = evidence.timestamp - self._candidate_since[category]
        if elapsed < self.rules.threshold_for(category):
            return None

        last_trigger = self._last_trigger_at.get(category)
        if (
            last_trigger is not None
            and evidence.timestamp - last_trigger < self.rules.cooldown_seconds
        ):
            return None

        self._last_trigger_at[category] = evidence.timestamp
        return EventTrigger(
            category=category,  # type: ignore[arg-type]
            started_at=self._candidate_since[category],
            triggered_at=evidence.timestamp,
            reason=self._candidate_reason[category],
            confidence=self._candidate_confidence[category],
        )

    def candidate_progress(self, category: str, now: float) -> tuple[float, float]:
        """Return elapsed and required seconds for a pending category."""
        threshold = self.rules.threshold_for(category)
        started_at = self._candidate_since.get(category)
        if started_at is None:
            return 0.0, threshold
        return max(0.0, now - started_at), threshold

    def active_distraction_started_at(self, now: float) -> float | None:
        """Return the earliest sustained active candidate, if there is one."""
        sustained = [
            started_at
            for category, started_at in self._candidate_since.items()
            if now - started_at >= self.rules.threshold_for(category)
        ]
        return min(sustained) if sustained else None

    def _clear(self, category: str) -> None:
        self._candidate_since.pop(category, None)
        self._candidate_reason.pop(category, None)
        self._candidate_confidence.pop(category, None)
        self._clear_since.pop(category, None)

    def _process_clear(self, category: str, timestamp: float) -> None:
        if category not in self._candidate_since:
            self._clear_since.pop(category, None)
            return
        grace = CLEAR_GRACE_SECONDS.get(category, 0.0)
        if grace <= 0:
            self._clear(category)
            return
        started_at = self._clear_since.setdefault(category, timestamp)
        if timestamp - started_at >= grace:
            self._clear(category)
