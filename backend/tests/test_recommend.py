"""The recommendations table (exceptions/recommend.py): every type in every status,
the system rules (delivered, waiting, redelivery under way), and that every
prefill is a submit the API would accept from that status."""

from datetime import datetime, timedelta, timezone

import pytest

from app.db import to_iso
from app.exceptions import recommend
from app.exceptions.constants import TRANSITIONS, TYPES
from app.schemas import CaseActionIn

NOW = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)


def case(case_type="failed_attempt", status="in_progress", **extra) -> dict:
    row = {
        "type": case_type,
        "status": status,
        "outcome": None,
        "order_status": "under-review",
        "delivered_at": None,
        "promised_by": to_iso(NOW + timedelta(hours=2)),
        "waiting_on": None,
        "waiting_since": None,
        "logged_actions": "opened",
        "carrier_kind": "company",
    }
    return {**row, **extra}


def waiting(case_type, on="customer", hours=1.0, **extra) -> dict:
    return case(case_type, "waiting", waiting_on=on, waiting_since=to_iso(NOW - timedelta(hours=hours)), **extra)


def assert_submittable(advice: dict, status: str) -> None:
    """Every prefill (and alternative) passes the request model and is a status change allowed from `status`."""
    forms = ([advice["prefill"]] if advice["prefill"] else []) + [a["prefill"] for a in advice["alternatives"]]
    for form in forms:
        if form["action_type"] == "note" and form["status"] is None and form["note"] is None:
            form = {**form, "note": "Typed by the dispatcher"}  # a blank note for the person to write
        CaseActionIn(**form, version=1)  # raises if the fields don't fit together
        if form["status"] is not None:
            assert form["status"] in TRANSITIONS[status], (advice["rule"], form)


# The plan's table: first recommendation, and the escalation after 4h waiting on the customer.
FIRST = {
    "delay": ("Send the customer an updated ETA", "called_customer"),
    "failed_attempt": ("Call the customer to arrange a redelivery window", "called_customer"),
    "wrong_address": ("Call the customer to confirm the address", "confirmed_address"),
    "damaged": ("Request a reship, and send an apology update", "requested_reship"),
    "refused": ("Call the customer to confirm the refusal reason", "called_customer"),
    "missed_pickup": ("Contact the carrier coordinator", "contacted_carrier"),
    "other": ("Review the timeline and add a note", "note"),
}
ESCALATION = {
    "delay": ("Contact the carrier or driver for a new ETA", "contacted_driver", "in_progress", None),
    "failed_attempt": ("Schedule a redelivery anyway, or return to sender", "scheduled_redelivery", "in_progress", None),
    "wrong_address": ("Return to sender", "note", "resolved", "returned_to_sender"),
    "damaged": ("Issue a credit", "issued_credit", "resolved", "credited"),
    "refused": ("Return to sender", "note", "resolved", "returned_to_sender"),
    "missed_pickup": ("Reassign to the company fleet (manual)", "note", "in_progress", None),
}


@pytest.mark.parametrize("case_type", TYPES)
def test_an_open_case_gets_the_first_step_and_is_taken_by_submitting_it(case_type):
    advice = recommend.recommend(case(case_type, "open"), NOW)
    assert advice["rule"] == f"{case_type}.first"
    assert (advice["action"], advice["prefill"]["action_type"]) == FIRST[case_type]
    assert advice["prefill"]["status"] == "in_progress"
    assert "takes it" in advice["why"]
    assert_submittable(advice, "open")


@pytest.mark.parametrize("case_type", TYPES)
def test_customer_service_is_not_told_that_submitting_takes_the_case(case_type):
    # they can't own cases, so their note wouldn't take it; the step itself is the same
    advice = recommend.recommend(case(case_type, "open"), NOW, can_own=False)
    owner = recommend.recommend(case(case_type, "open"), NOW)
    assert "submitting this takes it" not in advice["why"]
    assert "a dispatcher or manager takes it" in advice["why"]
    assert {**advice, "why": None} == {**owner, "why": None}


@pytest.mark.parametrize("case_type", TYPES)
def test_in_progress_gets_the_first_step_without_a_status_change(case_type):
    advice = recommend.recommend(case(case_type, "in_progress"), NOW)
    assert advice["rule"] == f"{case_type}.first"
    assert (advice["action"], advice["prefill"]["action_type"]) == FIRST[case_type]
    assert advice["prefill"]["status"] is None
    assert advice["customer_update"] == (case_type in ("delay", "damaged"))
    assert_submittable(advice, "in_progress")


@pytest.mark.parametrize("case_type", TYPES)
def test_waiting_on_the_customer_under_4h_waits_for_the_reply(case_type):
    advice = recommend.recommend(waiting(case_type, hours=3.9), NOW)
    assert advice["rule"] == "waiting_on_customer"
    assert advice["prefill"] == recommend.prefill("called_customer", "Customer replied.", status="in_progress")
    assert "3h 54m" in advice["why"]
    assert_submittable(advice, "waiting")


@pytest.mark.parametrize("case_type", sorted(ESCALATION))
def test_waiting_on_the_customer_over_4h_escalates(case_type):
    advice = recommend.recommend(waiting(case_type, hours=4.5), NOW)
    action, action_type, status, outcome = ESCALATION[case_type]
    assert advice["rule"] == f"{case_type}.waiting_on_customer_over_4h"
    assert advice["action"] == action
    assert (advice["prefill"]["action_type"], advice["prefill"]["status"], advice["prefill"]["outcome"]) == (
        action_type, status, outcome)
    assert "4h 30m" in advice["why"]
    assert_submittable(advice, "waiting")


def test_other_has_no_escalation_so_it_keeps_waiting():
    advice = recommend.recommend(waiting("other", hours=9), NOW)
    assert advice["rule"] == "waiting_on_customer" and "escalate" not in advice["why"]


def test_exactly_4h_is_not_over_4h():
    assert recommend.recommend(waiting("damaged", hours=4), NOW)["rule"] == "waiting_on_customer"


def test_a_late_delay_on_a_contract_route_asks_the_carrier():
    advice = recommend.recommend(waiting("delay", hours=5, carrier_kind="contract"), NOW)
    assert advice["prefill"]["action_type"] == "contacted_carrier"


def test_failed_attempt_escalation_offers_return_to_sender_too():
    advice = recommend.recommend(waiting("failed_attempt", hours=5), NOW)
    assert [a["action"] for a in advice["alternatives"]] == ["Return to sender"]
    assert advice["alternatives"][0]["prefill"]["outcome"] == "returned_to_sender"


@pytest.mark.parametrize("case_type", TYPES)
def test_waiting_on_the_carrier_follows_up_with_them(case_type):
    advice = recommend.recommend(waiting(case_type, on="carrier", hours=10), NOW)
    assert advice["rule"] == "waiting_on_carrier"
    assert advice["prefill"]["action_type"] == "contacted_carrier"
    assert_submittable(advice, "waiting")


@pytest.mark.parametrize("case_type", TYPES)
def test_a_resolved_case_needs_nothing(case_type):
    advice = recommend.recommend(case(case_type, "resolved", outcome="credited"), NOW)
    assert advice["rule"] == "resolved" and advice["prefill"] is None
    assert advice["action"] == "Nothing to do: resolved (credited)"


@pytest.mark.parametrize(
    "case_type,delivered_h,outcome",
    [
        ("delay", 3, "delivered_late"),  # after the deadline (2h from now)
        ("delay", 1, "no_action_needed"),  # before it
        ("missed_pickup", 3, "delivered_late"),
        ("failed_attempt", 1, "redelivered"),
        ("refused", 1, "redelivered"),
        ("other", 1, "redelivered"),
        ("wrong_address", 1, "address_corrected"),
    ],
)
def test_delivered_goods_close_the_case(case_type, delivered_h, outcome):
    # A driver's failed delivery came first (a true redelivery), except for the timing types.
    row = case(case_type, "in_progress", order_status="completed", had_failed_delivery=1,
               delivered_at=to_iso(NOW + timedelta(hours=delivered_h)))
    advice = recommend.recommend(row, NOW + timedelta(hours=4))
    assert advice["rule"] == "delivered"
    assert (advice["prefill"]["status"], advice["prefill"]["outcome"]) == ("resolved", outcome)
    assert_submittable(advice, "in_progress")


def test_a_redelivery_scheduled_on_the_case_counts_as_one():
    row = case("failed_attempt", "in_progress", order_status="completed", delivered_at=to_iso(NOW),
               logged_actions="opened,called_customer,scheduled_redelivery")
    advice = recommend.recommend(row, NOW)
    assert advice["rule"] == "delivered" and advice["action"] == "Resolve as redelivered"


@pytest.mark.parametrize("delivered_h,outcome", [(3, "delivered_late"), (1, "no_action_needed")])
def test_a_delay_without_any_failure_still_closes_on_timing(delivered_h, outcome):
    row = case("delay", "in_progress", order_status="completed", delivered_at=to_iso(NOW + timedelta(hours=delivered_h)))
    advice = recommend.recommend(row, NOW + timedelta(hours=4))
    assert advice["rule"] == "delivered" and advice["prefill"]["outcome"] == outcome


@pytest.mark.parametrize("case_type", ["failed_attempt", "other", "refused", "wrong_address"])
@pytest.mark.parametrize("status", ["open", "in_progress", "waiting"])
def test_a_complaint_on_an_order_delivered_first_time_calls_the_customer(case_type, status):
    """A ticket on a store order that arrived on the first attempt: no failure, no redelivery."""
    extra = {"waiting_on": "customer", "waiting_since": to_iso(NOW)} if status == "waiting" else {}
    row = case(case_type, status, order_status="completed", delivered_at=to_iso(NOW), **extra)
    advice = recommend.recommend(row, NOW)
    assert advice["rule"] == "delivered_first_time"
    assert advice["action"] == "Call the customer: the order was delivered on the first attempt"
    assert advice["prefill"]["action_type"] == "called_customer"
    outcomes = {a["prefill"]["outcome"] for a in advice["alternatives"]} | {advice["prefill"]["outcome"]}
    assert "redelivered" not in outcomes and "address_corrected" not in outcomes
    assert_submittable(advice, status)


def test_after_the_call_a_first_time_delivery_resolves_with_no_action_needed():
    row = case("other", "in_progress", order_status="completed", delivered_at=to_iso(NOW),
               logged_actions="opened,assigned,called_customer")
    advice = recommend.recommend(row, NOW)
    assert advice["rule"] == "delivered_first_time.called"
    assert advice["prefill"]["outcome"] == "no_action_needed"
    assert [a["prefill"]["outcome"] for a in advice["alternatives"]] == ["credited"]
    assert_submittable(advice, "in_progress")


@pytest.mark.parametrize("failed", [0, 1])
def test_a_damaged_delivery_is_not_closed_by_arriving(failed):
    # The goods arrived damaged: the damaged flow (reship or credit) applies, never "redelivered".
    row = case("damaged", "open", order_status="completed", delivered_at=to_iso(NOW), had_failed_delivery=failed)
    assert recommend.recommend(row, NOW)["rule"] == "damaged.first"


def test_delivered_beats_waiting():
    row = waiting("delay", hours=6, order_status="completed", delivered_at=to_iso(NOW))
    assert recommend.recommend(row, NOW)["rule"] == "delivered"


NEXT = {
    "delay": ("called_customer", None),
    "failed_attempt": ("called_customer", "scheduled_redelivery"),
    "wrong_address": ("confirmed_address", "scheduled_redelivery"),
    "damaged": ("requested_reship", "note"),
    "refused": ("called_customer", "note"),
    "missed_pickup": ("contacted_carrier", "contacted_carrier"),
}


@pytest.mark.parametrize("case_type", sorted(NEXT))
def test_once_the_first_step_is_logged_the_next_one_is_recommended(case_type):
    done, next_action = NEXT[case_type]
    advice = recommend.recommend(case(case_type, "in_progress", logged_actions=f"opened,assigned,{done}"), NOW)
    assert advice["rule"] == f"{case_type}.next"
    assert (advice["prefill"] or {}).get("action_type") == next_action
    assert_submittable(advice, "in_progress")


def test_other_has_no_next_step():
    advice = recommend.recommend(case("other", "in_progress", logged_actions="opened,note"), NOW)
    assert advice["rule"] == "other.first"


def test_a_scheduled_redelivery_on_its_way_waits_for_the_driver():
    row = case("failed_attempt", "in_progress", order_status="assigned",
               logged_actions="opened,called_customer,scheduled_redelivery")
    advice = recommend.recommend(row, NOW)
    assert advice["rule"] == "redelivery_under_way" and advice["prefill"] is None
    assert "No action is needed until it's delivered" in advice["why"]
    # Still waiting in the pending pool for a driver: the same, never "schedule it again".
    waiting = recommend.recommend({**row, "order_status": "pending"}, NOW)
    assert waiting["rule"] == "redelivery_under_way" and waiting["prefill"] is None and not waiting["alternatives"]
    # Failed again: back under review, so the table's next step applies again.
    again = recommend.recommend({**row, "order_status": "under-review"}, NOW)
    assert again["rule"] == "failed_attempt.next"
