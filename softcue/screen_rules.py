from __future__ import annotations

import re


VALID_VLM_LABELS = {"related", "distracting", "uncertain"}
GOAL_STOP_WORDS = {
    "about",
    "after",
    "before",
    "from",
    "into",
    "notes",
    "study",
    "take",
    "that",
    "the",
    "this",
    "watch",
    "with",
    "write",
    "writing",
}


def _matches(rule: str, process_name: str, window_title: str) -> bool:
    needle = rule.strip().casefold()
    if not needle:
        return False
    haystack = f"{process_name}\n{window_title}".casefold()
    return needle in haystack


def classify_by_rules(
    process_name: str,
    window_title: str,
    allow_rules: list[str],
    distraction_rules: list[str],
) -> tuple[str, str]:
    if "softcue" in window_title.casefold():
        return "related", "SoftCue controls are allowed"
    for rule in allow_rules:
        if _matches(rule, process_name, window_title):
            return "related", f"Matched allow rule: {rule.strip()}"
    for rule in distraction_rules:
        if _matches(rule, process_name, window_title):
            return "distracting", f"Matched distraction rule: {rule.strip()}"
    return "uncertain", "No foreground-window rule matched"


def classify_goal_title(goal: str, window_title: str) -> tuple[str, str]:
    """Safely recognize obvious study-title overlap before consulting a VLM."""

    def tokens(value: str) -> set[str]:
        return {
            token
            for token in re.findall(r"[a-z0-9]+", value.casefold())
            if len(token) >= 4 and token not in GOAL_STOP_WORDS
        }

    overlap = tokens(goal) & tokens(window_title)
    if len(overlap) >= 2:
        words = ", ".join(sorted(overlap)[:3])
        return "related", f"Window title matches the study goal: {words}"
    return "uncertain", "Window title does not clearly match the study goal"


def parse_vlm_label(response: str) -> str:
    normalized = response.strip().casefold()
    match = re.match(r"^(related|distracting|uncertain)\b", normalized)
    if not match:
        return "uncertain"
    label = match.group(1)
    return label if label in VALID_VLM_LABELS else "uncertain"
