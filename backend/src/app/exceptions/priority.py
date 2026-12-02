"""The priority score (FR-3): 100 points, every one of them explained.

80 points come from rules (deadline, delay, customer segment, type) and 20 from
the stored sentiment of the driver's message and the customer's words. Nothing
here calls the sentiment model: it only reads what was stored on the case.

The score is computed when the queue is read, because the deadline and delay
parts change with the clock. Each factor is rounded to a whole number and the
score is their sum, so the chips always add up to the score.

Weights and curves are the constants below. Unit tests pin the scores of fixed
example cases, so changing a weight is a deliberate act.
"""

import json
import math
from datetime import datetime

from app.exceptions.constants import SEGMENT_LABELS, TYPE_LABELS
from app.local_time import duration, parse_iso

DEADLINE_MAX = 30
DEADLINE_WINDOW_HOURS = 8  # 0 points this far (or further) ahead of the deadline, 30 when due
DELAY_MAX = 20
DELAY_FULL_MINUTES = 240  # 4h late or more: all 20 points
SEGMENT_MAX = 15
SEGMENT_POINTS = {"key_account": 15, "business": 8, "occasional": 3}
SEVERITY_MAX = 15
SEVERITY_POINTS = {
    "damaged": 15,
    "missed_pickup": 12,
    "wrong_address": 10,
    "refused": 8,
    "failed_attempt": 6,
    "other": 6,
    "delay": 5,
}
SENTIMENT_MAX = 10  # each for the driver's message and the customer's words
TOP_CHIPS = 3


def half_up(value: float) -> int:
    """Round halves up (Python's round() sends 2.5 to 2)."""
    return int(math.floor(value + 0.5))


def sentiment_points(negativity: float | None) -> int:
    """round(10 x negativity). Absent (not analyzed) counts as 0."""
    if negativity is None:
        return 0
    return half_up(SENTIMENT_MAX * min(max(negativity, 0.0), 1.0))


def _factor(key: str, label: str, points: float, max_points: int, detail: str, **extra) -> dict:
    return {"key": key, "label": label, "points": half_up(points), "max": max_points, "detail": detail, **extra}


def _times(case: dict, now: datetime) -> tuple[datetime, datetime | None]:
    """(the moment the clock factors are measured at, when the customer got the goods or None).

    A resolved case is measured at its resolution, so its score stops moving.
    A completed order means the goods arrived, except on a damaged case, where
    what arrived is the problem.
    """
    at = now
    if case.get("resolved_at"):
        at = min(at, parse_iso(case["resolved_at"]))
    received = None
    if case.get("order_status") == "completed" and case.get("delivered_at") and case["type"] != "damaged":
        received = parse_iso(case["delivered_at"])
        if received > at:
            received = None  # arrived after the case was closed; it didn't count then
    return at, received


def deadline_factor(case: dict, at: datetime, received: datetime | None) -> dict:
    key, top = "deadline", DEADLINE_MAX
    if not case.get("promised_by"):
        return _factor(key, "No deadline", 0, top, "The order has no delivery deadline.")
    if received is not None:
        return _factor(key, "Delivered", 0, top, "The goods have arrived, so the deadline no longer presses.")
    hours_left = (parse_iso(case["promised_by"]) - at).total_seconds() / 3600
    if hours_left <= 0:
        return _factor(key, "Overdue", top, top,
                       f"The deadline passed {duration(-hours_left * 60)} ago; overdue cases get all {top}.")
    label = f"Due in {duration(hours_left * 60)}"
    if hours_left >= DEADLINE_WINDOW_HOURS:
        return _factor(key, label, 0, top, f"Points start {DEADLINE_WINDOW_HOURS}h before the deadline.")
    points = top * (1 - hours_left / DEADLINE_WINDOW_HOURS)
    return _factor(key, label, points, top,
                   f"Rises in a straight line from 0 at {DEADLINE_WINDOW_HOURS}h before the deadline to {top} when due.")


def delay_factor(case: dict, at: datetime, received: datetime | None) -> dict:
    key, top = "delay", DELAY_MAX
    if not case.get("promised_by"):
        return _factor(key, "No deadline", 0, top, "The order has no delivery deadline.")
    end = received or at
    late = (end - parse_iso(case["promised_by"])).total_seconds() / 60
    if late <= 0:
        return _factor(key, "Delivered on time" if received else "Not late", 0, top,
                       "Delay points count the minutes past the deadline.")
    label = f"Delivered {duration(late)} late" if received else f"{duration(late)} late"
    return _factor(key, label, top * min(1.0, late / DELAY_FULL_MINUTES), top,
                   f"{int(late)} min past the deadline; all {top} points at {DELAY_FULL_MINUTES // 60}h or more.")


def segment_factor(case: dict) -> dict:
    segment = case.get("segment")
    if segment not in SEGMENT_POINTS:
        return _factor("segment", "No segment", 0, SEGMENT_MAX, "The order isn't linked to a customer.")
    label = SEGMENT_LABELS[segment]
    return _factor("segment", label, SEGMENT_POINTS[segment], SEGMENT_MAX, f"Customer segment: {label.lower()}.")


def severity_factor(case: dict) -> dict:
    label = TYPE_LABELS[case["type"]]
    return _factor("severity", label, SEVERITY_POINTS[case["type"]], SEVERITY_MAX, f"Type severity: {label.lower()}.")


def sentiment_factor(case: dict, prefix: str) -> dict:
    """The driver's message (prefix "driver") or the customer's words (prefix "cs").

    `status` is the analysis status ("none", "analyzed", "failed"; None with no
    words), so a frontend can show "not analyzed" and offer "Analyze again".
    """
    who, missing, missing_detail, source = (
        ("Driver", "No driver message", "The driver wrote nothing.", "the driver's message")
        if prefix == "driver"
        else ("Customer", "No customer ticket", "No customer ticket on this case.", "the customer's words")
    )
    key = f"{prefix}_sentiment"
    text = case.get(f"{prefix}_text")
    status = case.get(f"{prefix}_sentiment_status") or "none"
    if not text:
        return _factor(key, missing, 0, SENTIMENT_MAX, missing_detail, status=None)
    if status != "analyzed":
        why = "The sentiment service didn't answer" if status == "failed" else "Not analyzed yet"
        return _factor(key, f"{who}: not analyzed", 0, SENTIMENT_MAX, f"{why}; counts as 0.", text=text,
                       status=status)
    negativity = case[f"{prefix}_sentiment"]
    scores = case[f"{prefix}_sentiment_scores"]
    scores = json.loads(scores) if isinstance(scores, str) else dict(scores)
    top_label = case[f"{prefix}_sentiment_label"]
    share = scores.get(top_label, negativity)
    points = sentiment_points(negativity)
    return _factor(key, f"{who}: {top_label} {half_up(share * 100)}%", points, SENTIMENT_MAX,
                   f"Model negativity of {source}: {negativity:.2f}, so {points} of {SENTIMENT_MAX} points.",
                   text=text, scores=scores, status=status)


def score(case: dict, now: datetime) -> dict:
    """{score, factors, chips} for a case row (exception columns plus order_status,
    promised_by, delivered_at and segment).

    `factors` is every factor, in a fixed order; `chips` the top three that score.
    """
    at, received = _times(case, now)
    factors = [
        deadline_factor(case, at, received),
        delay_factor(case, at, received),
        segment_factor(case),
        severity_factor(case),
        sentiment_factor(case, "driver"),
        sentiment_factor(case, "cs"),
    ]
    chips = sorted((f for f in factors if f["points"] > 0), key=lambda f: -f["points"])[:TOP_CHIPS]
    return {"score": sum(f["points"] for f in factors), "factors": factors, "chips": chips}
