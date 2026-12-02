"""Detection rules (app/exceptions/detect.py) and the company clock (app/local_time.py)."""

from datetime import datetime, timedelta, timezone

import pytest

from app.exceptions import detect
from app.exceptions.constants import DRIVER_REASONS, TICKET_CATEGORIES
from app.local_time import clock, duration, next_business_day_deadline, start_of_today, zone_at

NOW = datetime(2026, 12, 1, 17, 0, tzinfo=timezone.utc)


def iso(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- Driver reports -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "reason,expected",
    [("nobody_home", "failed_attempt"), ("wrong_address", "wrong_address"), ("damaged", "damaged"),
     ("refused", "refused"), ("other", "other")],
)
def test_not_delivered_is_typed_by_the_reason_picked(reason, expected):
    assert detect.driver_report(False, reason) == (expected, "driver_report")


def test_every_driver_reason_has_a_rule():
    assert {detect.driver_report(False, r)[0] for r in DRIVER_REASONS} == set(DRIVER_REASONS.values())


def test_delivered_is_not_an_exception():
    assert detect.driver_report(True, None) is None


@pytest.mark.parametrize("reason", [None, "", "lost"])
def test_not_delivered_needs_a_known_reason(reason):
    with pytest.raises(ValueError):
        detect.driver_report(False, reason)


# --- The delay rule -------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["pending", "assigned", "out-for-delivery"])
def test_an_order_still_on_its_way_after_the_deadline_is_a_delay(status):
    order = {"status": status, "promised_by": iso(NOW - timedelta(minutes=1))}
    assert detect.past_promised_by(order, NOW) == ("delay", "past_promised_by")


@pytest.mark.parametrize("status", ["completed", "under-review"])
def test_delivered_or_failed_orders_are_not_delays(status):
    assert detect.past_promised_by({"status": status, "promised_by": iso(NOW - timedelta(hours=3))}, NOW) is None


def test_not_late_yet_or_no_deadline_is_not_a_delay():
    assert detect.past_promised_by({"status": "assigned", "promised_by": iso(NOW)}, NOW) is None
    assert detect.past_promised_by({"status": "assigned", "promised_by": iso(NOW + timedelta(hours=1))}, NOW) is None
    assert detect.past_promised_by({"status": "assigned", "promised_by": None}, NOW) is None


# --- Carrier events and tickets ---------------------------------------------------------------


@pytest.mark.parametrize(
    "event,expected",
    [("pickup_missed", "missed_pickup"), ("damaged", "damaged"), ("delay_reported", "delay")],
)
def test_carrier_events_map_straight_to_a_type(event, expected):
    assert detect.carrier_event(event) == (expected, "carrier_event")


@pytest.mark.parametrize("event", ["picked_up", "in_transit", "delivered", "made_up"])
def test_routine_carrier_events_are_not_exceptions(event):
    assert detect.carrier_event(event) is None


@pytest.mark.parametrize("category", TICKET_CATEGORIES)
def test_a_ticket_category_is_the_type(category):
    assert detect.customer_ticket(category) == (category, "customer_ticket")


def test_an_unknown_ticket_category_is_refused():
    with pytest.raises(ValueError):
        detect.customer_ticket("refused")  # not a ticket category


# --- Attaching to an open case -----------------------------------------------------------------


def test_a_delay_takes_the_more_specific_type():
    assert detect.attached_type("delay", "damaged") == "damaged"
    assert detect.attached_type("delay", "delay") == "delay"


def test_other_types_stay():
    assert detect.attached_type("failed_attempt", "damaged") == "failed_attempt"
    assert detect.attached_type("damaged", "delay") == "damaged"


# --- The company clock ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "placed,due",
    [
        ("2026-12-02T15:00:00Z", "2026-12-03T22:00:00Z"),  # Wednesday -> Thursday 5 PM EST
        ("2026-12-04T15:00:00Z", "2026-12-07T22:00:00Z"),  # Friday -> Monday
        ("2026-12-05T15:00:00Z", "2026-12-07T22:00:00Z"),  # Saturday -> Monday
        ("2026-12-05T04:00:00Z", "2026-12-07T22:00:00Z"),  # Friday 11 PM Eastern -> Monday
        ("2026-07-01T15:00:00Z", "2026-07-02T21:00:00Z"),  # summer: 5 PM EDT
    ],
)
def test_default_deadline_is_5pm_eastern_next_business_day(placed, due):
    placed_at = datetime.fromisoformat(placed.replace("Z", "+00:00"))
    assert iso(next_business_day_deadline(placed_at)) == due


def test_daylight_saving_switches_on_the_us_dates():
    assert zone_at(datetime(2026, 3, 8, 6, 59, tzinfo=timezone.utc)).utcoffset(None) == timedelta(hours=-5)
    assert zone_at(datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc)).utcoffset(None) == timedelta(hours=-4)
    assert zone_at(datetime(2026, 11, 1, 5, 59, tzinfo=timezone.utc)).utcoffset(None) == timedelta(hours=-4)
    assert zone_at(datetime(2026, 11, 1, 6, 0, tzinfo=timezone.utc)).utcoffset(None) == timedelta(hours=-5)


def test_clock_and_today_are_eastern():
    assert clock(datetime(2026, 12, 1, 20, 42, tzinfo=timezone.utc)) == "3:42 PM"
    assert clock(datetime(2026, 12, 1, 5, 0, tzinfo=timezone.utc)) == "12:00 AM"
    assert clock(datetime(2026, 12, 1, 17, 5, tzinfo=timezone.utc)) == "12:05 PM"
    assert iso(start_of_today(datetime(2026, 12, 2, 3, 0, tzinfo=timezone.utc))) == "2026-12-01T05:00:00Z"


def test_durations_read_short():
    assert [duration(m) for m in (0, 52, 60, 100, 1500, 2880)] == ["0m", "52m", "1h", "1h 40m", "1d 1h", "2d"]
