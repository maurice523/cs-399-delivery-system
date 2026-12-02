"""The priority score (app/exceptions/priority.py). The pinned scores below change
only when a weight or curve is changed on purpose."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from app.exceptions import priority

NOW = datetime(2026, 12, 1, 17, 0, tzinfo=timezone.utc)


def at(**delta) -> str:
    return (NOW + timedelta(**delta)).strftime("%Y-%m-%dT%H:%M:%SZ")


def analyzed(prefix, text, negativity, label="negative"):
    scores = {"negative": negativity, "neutral": round(1 - negativity, 4) - 0.01, "positive": 0.01}
    return {f"{prefix}_text": text, f"{prefix}_sentiment": negativity, f"{prefix}_sentiment_label": label,
            f"{prefix}_sentiment_scores": json.dumps(scores), f"{prefix}_sentiment_status": "analyzed"}


def case(**values) -> dict:
    row = {"type": "delay", "status": "open", "resolved_at": None, "promised_by": None, "order_status": "assigned",
           "delivered_at": None, "segment": None,
           "driver_text": None, "driver_sentiment": None, "driver_sentiment_label": None,
           "driver_sentiment_scores": None, "driver_sentiment_status": "none",
           "cs_text": None, "cs_sentiment": None, "cs_sentiment_label": None,
           "cs_sentiment_scores": None, "cs_sentiment_status": "none"}
    return {**row, **values}


def points(result) -> dict:
    return {f["key"]: f["points"] for f in result["factors"]}


# --- Pinned examples -------------------------------------------------------------------------

EXAMPLES = {
    # Damaged, key account, 1h 40m overdue, upset driver and customer: the plan's example chips.
    "damaged_key_account_overdue": (
        case(type="damaged", segment="key_account", promised_by=at(minutes=-100),
             **analyzed("driver", "Box is crushed and leaking", 0.8),
             **analyzed("cs", "Third time asking, where is my order??", 0.91)),
        {"deadline": 30, "delay": 8, "segment": 15, "severity": 15, "driver_sentiment": 8, "cs_sentiment": 9},
        85,
    ),
    # Delay for an occasional customer, due in 2h: 30 x (1 - 2/8) = 22.5, rounded up.
    "delay_due_in_2h": (
        case(segment="occasional", promised_by=at(hours=2)),
        {"deadline": 23, "delay": 0, "segment": 3, "severity": 5, "driver_sentiment": 0, "cs_sentiment": 0},
        31,
    ),
    # Failed attempt, business, due in 10h, driver text not analyzed yet.
    "failed_attempt_far_off": (
        case(type="failed_attempt", segment="business", promised_by=at(hours=10), driver_text="Nobody home"),
        {"deadline": 0, "delay": 0, "segment": 8, "severity": 6, "driver_sentiment": 0, "cs_sentiment": 0},
        14,
    ),
    # A store order with no customer and no deadline: only the type scores.
    "wrong_address_unlinked": (
        case(type="wrong_address", order_status="under-review"),
        {"deadline": 0, "delay": 0, "segment": 0, "severity": 10, "driver_sentiment": 0, "cs_sentiment": 0},
        10,
    ),
    # A delayed order that arrived 52 min late: no more deadline pressure, the delay is frozen.
    "delay_delivered_late": (
        case(segment="key_account", promised_by=at(hours=-3), order_status="completed",
             delivered_at=at(hours=-3, minutes=52)),
        {"deadline": 0, "delay": 4, "segment": 15, "severity": 5, "driver_sentiment": 0, "cs_sentiment": 0},
        24,
    ),
    # Damaged goods were "delivered", but the customer still has nothing usable: the clock keeps running.
    "damaged_but_delivered": (
        case(type="damaged", segment="business", promised_by=at(hours=-5), order_status="completed",
             delivered_at=at(hours=-6)),
        {"deadline": 30, "delay": 20, "segment": 8, "severity": 15, "driver_sentiment": 0, "cs_sentiment": 0},
        73,
    ),
    # Resolved 3h ago, when it was 1h late: measured at resolution, not now.
    "resolved_case_stops_moving": (
        case(type="missed_pickup", status="resolved", resolved_at=at(hours=-3), segment="occasional",
             promised_by=at(hours=-4), order_status="pending", **analyzed("cs", "Still waiting", 0.25)),
        {"deadline": 30, "delay": 5, "segment": 3, "severity": 12, "driver_sentiment": 0, "cs_sentiment": 3},
        53,
    ),
}


@pytest.mark.parametrize("name", EXAMPLES)
def test_pinned_scores(name):
    row, expected_points, expected_score = EXAMPLES[name]
    result = priority.score(row, NOW)
    assert points(result) == expected_points
    assert result["score"] == expected_score == sum(expected_points.values())


def test_chips_read_like_the_plan():
    row = EXAMPLES["damaged_key_account_overdue"][0]
    chips = [f"{f['label']} +{f['points']}" for f in priority.score(row, NOW)["factors"]]
    assert chips == ["Overdue +30", "1h 40m late +8", "Key account +15", "Damaged +15",
                     "Driver: negative 80% +8", "Customer: negative 91% +9"]


def test_the_top_three_chips_are_the_highest_scoring():
    result = priority.score(EXAMPLES["damaged_key_account_overdue"][0], NOW)
    assert [c["key"] for c in result["chips"]] == ["deadline", "segment", "severity"]
    zero_heavy = priority.score(EXAMPLES["wrong_address_unlinked"][0], NOW)
    assert [c["key"] for c in zero_heavy["chips"]] == ["severity"]  # factors with no points are not chips


def test_factors_have_the_api_shape_and_maxima_add_to_100():
    result = priority.score(EXAMPLES["delay_due_in_2h"][0], NOW)
    for factor in result["factors"]:
        assert {"key", "label", "points", "max", "detail"} <= set(factor)
        assert 0 <= factor["points"] <= factor["max"]
    assert sum(f["max"] for f in result["factors"]) == 100
    rule_max = sum(f["max"] for f in result["factors"] if not f["key"].endswith("sentiment"))
    assert rule_max == 80


def test_sentiment_factor_carries_the_text_and_every_score():
    result = priority.score(EXAMPLES["damaged_key_account_overdue"][0], NOW)
    cs = next(f for f in result["factors"] if f["key"] == "cs_sentiment")
    assert cs["text"] == "Third time asking, where is my order??"
    assert cs["scores"]["negative"] == 0.91


@pytest.mark.parametrize("status,label", [("none", "Driver: not analyzed"), ("failed", "Driver: not analyzed")])
def test_unanalyzed_sentiment_counts_as_zero(status, label):
    result = priority.score(case(driver_text="Leaking box", driver_sentiment_status=status), NOW)
    driver = next(f for f in result["factors"] if f["key"] == "driver_sentiment")
    assert (driver["label"], driver["points"], driver["text"]) == (label, 0, "Leaking box")


@pytest.mark.parametrize(
    "negativity,expected",
    [(None, 0), (0.0, 0), (0.04, 0), (0.05, 1), (0.25, 3), (0.494, 5), (0.91, 9), (1.0, 10)],
)
def test_negativity_to_points(negativity, expected):
    assert priority.sentiment_points(negativity) == expected


def test_deadline_rises_in_a_straight_line():
    def deadline(hours):
        return points(priority.score(case(promised_by=at(hours=hours)), NOW))["deadline"]

    assert [deadline(h) for h in (12, 8, 6, 4, 2, 0, -1)] == [0, 0, 8, 15, 23, 30, 30]


def test_delay_rises_to_20_at_4h():
    def delay(minutes):
        return points(priority.score(case(promised_by=at(minutes=-minutes)), NOW))["delay"]

    assert [delay(m) for m in (0, 60, 120, 240, 600)] == [0, 5, 10, 20, 20]
