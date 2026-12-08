"""The recommended next action (FR-4): a table keyed by type and status.

A recommendation never does anything by itself. It names the rule that
produced it (explainability), says why, and gives the action form's prefill:
the same fields POST /api/exceptions/{id}/actions takes. A person reads it,
edits it if they like, and submits.

The rules, first match wins:

1. resolved                 nothing to do
2. delivered                the goods arrived (not on a damaged case: its reship or
                            credit flow goes on): resolve with the outcome that fits
                            the type. "Redelivered" (and "address corrected") only
                            when there was a redelivery: a failed delivery, or one
                            scheduled on the case.
   delivered_first_time     the goods arrived on the first attempt, with no failure
                            and no redelivery, on a failed attempt, wrong address,
                            refused or other case (a customer's ticket, usually):
                            call the customer about the complaint, then
   delivered_first_time.called  resolve as no action needed (or issue a credit)
3. waiting on the customer  over 4h: the type's escalation (the plan's second column);
                            under 4h: wait, and log their reply when it comes
4. waiting on the carrier   follow up with the carrier
5. redelivery under way     a redelivery was scheduled and the order is back with dispatch
                            (pending, assigned or out): wait for the driver, nothing to do
6. <type>.next              the type's first step is already in the history: the step after it
7. <type>.first             the type's first step (the plan's first column). On an
                            open case the prefill also moves it to in_progress, which
                            makes the person submitting it the owner

Works on a case row from repo.queue_cases / repo.get_case (it needs status,
type, outcome, order_status, delivered_at, promised_by, waiting_on,
waiting_since, logged_actions, had_failed_delivery and carrier_kind).
"""

from datetime import datetime

from app.exceptions.constants import IN_TRANSIT, OUTCOME_LABELS, TYPE_LABELS
from app.local_time import duration, parse_iso

WAITING_ESCALATE_MINUTES = 240  # waiting on the customer this long: escalate


def prefill(action_type: str, note: str | None = None, status: str | None = None,
            outcome: str | None = None, waiting_on: str | None = None) -> dict:
    """The action form, filled in: every field POST .../actions takes except version."""
    return {"action_type": action_type, "note": note, "status": status, "outcome": outcome, "waiting_on": waiting_on}


def step(action: str, form: dict | None, customer_update: bool = False, alternatives: list | None = None) -> dict:
    return {"action": action, "prefill": form, "customer_update": customer_update, "alternatives": alternatives or []}


def resolve(outcome: str, note: str, action_type: str = "note") -> dict:
    return prefill(action_type, note, status="resolved", outcome=outcome)


# The plan's first column: what to do first, by type. `customer_update` means the
# step includes a customer update (GET .../draft, then POST .../messages; see messages.py).
FIRST = {
    "delay": step("Send the customer an updated ETA",
                  prefill("called_customer", "Gave the customer an updated ETA."), customer_update=True),
    "failed_attempt": step("Call the customer to arrange a redelivery window",
                           prefill("called_customer", "Arranged a redelivery window with the customer.")),
    "wrong_address": step("Call the customer to confirm the address",
                          prefill("confirmed_address", "Confirmed the delivery address with the customer.")),
    "damaged": step("Request a reship, and send an apology update",
                    prefill("requested_reship", "Replacement requested from the warehouse."), customer_update=True),
    "refused": step("Call the customer to confirm the refusal reason",
                    prefill("called_customer", "Asked the customer why the delivery was refused.")),
    "missed_pickup": step("Contact the carrier coordinator",
                          prefill("contacted_carrier", "Asked the carrier coordinator for a new pickup time.")),
    "other": step("Review the timeline and add a note", prefill("note")),
}

# The work actions that count as having done the first step.
FIRST_DONE = {
    "delay": ("called_customer", "message_sent"),
    "failed_attempt": ("called_customer",),
    "wrong_address": ("confirmed_address",),
    "damaged": ("requested_reship",),
    "refused": ("called_customer",),
    "missed_pickup": ("contacted_carrier",),
    "other": (),
}

# The step after the first, once it is in the history. None: the type has no
# further step of its own (the "delivered" rule closes a delay).
NEXT = {
    "delay": step("Watch for the delivery, then resolve the case", None),
    "failed_attempt": step("Schedule the redelivery",
                           prefill("scheduled_redelivery", "Redelivery booked for the agreed window.")),
    "wrong_address": step("Schedule the redelivery to the confirmed address",
                          prefill("scheduled_redelivery", "Redelivery to the confirmed address.")),
    "damaged": step("Resolve as reshipped once the replacement is on its way",
                    resolve("reshipped", "Replacement shipped.")),
    "refused": step("Return to sender, unless the customer wants a redelivery",
                    resolve("returned_to_sender", "Customer confirmed the refusal; returned to sender."),
                    alternatives=[{"action": "Schedule a redelivery",
                                   "prefill": prefill("scheduled_redelivery", "Customer asked for a redelivery.")}]),
    "missed_pickup": step("Wait on the carrier for the new pickup",
                          prefill("contacted_carrier", "Carrier is arranging a new pickup.",
                                  status="waiting", waiting_on="carrier")),
    "other": None,
}


def escalation(case_type: str, carrier_kind: str | None) -> dict | None:
    """The plan's second column: waiting on the customer for over 4h. Each one moves
    the case out of waiting (back to in progress, or resolved)."""
    if case_type == "delay":
        if carrier_kind == "contract":
            form = prefill("contacted_carrier", "Asked the carrier for a new ETA.", status="in_progress")
        else:
            form = prefill("contacted_driver", "Asked the driver for a new ETA.", status="in_progress")
        return step("Contact the carrier or driver for a new ETA", form)
    if case_type == "failed_attempt":
        return step("Schedule a redelivery anyway, or return to sender",
                    prefill("scheduled_redelivery", "No reply from the customer; redelivery scheduled anyway.",
                            status="in_progress"),
                    alternatives=[{"action": "Return to sender",
                                   "prefill": resolve("returned_to_sender",
                                                      "No reply from the customer; returned to sender.")}])
    if case_type in ("wrong_address", "refused"):
        return step("Return to sender", resolve("returned_to_sender", "No reply from the customer; returned to sender."))
    if case_type == "damaged":
        return step("Issue a credit", resolve("credited", "No reply from the customer; credit issued.", "issued_credit"))
    if case_type == "missed_pickup":
        return step("Reassign to the company fleet (manual)",
                    prefill("note", "Asked the manager to move the order to the company fleet.", status="in_progress"))
    return None  # other: no escalation; keep waiting


def delivered_outcome(case: dict) -> str:
    """How a case whose goods have arrived is resolved, by type."""
    if case["type"] in ("delay", "missed_pickup"):
        late = case.get("promised_by") and parse_iso(case["delivered_at"]) > parse_iso(case["promised_by"])
        return "delivered_late" if late else "no_action_needed"
    if case["type"] == "wrong_address":
        return "address_corrected"
    return "redelivered"


def logged(case: dict) -> set[str]:
    value = case.get("logged_actions") or ""
    return set(value.split(",")) if isinstance(value, str) else set(value)


# Types whose delivered outcome is about timing, not a second attempt.
TIMING_TYPES = ("delay", "missed_pickup")


def was_redelivered(case: dict) -> bool:
    """The goods reached the customer on a later attempt: a driver reported a failed
    delivery, or a redelivery was scheduled on the case."""
    return bool(case.get("had_failed_delivery")) or "scheduled_redelivery" in logged(case)


def delivered_first_time(case: dict) -> tuple[str, dict, str]:
    """(rule, step, why) for a case whose order arrived on the first attempt although
    the case is about a failure (a customer's ticket, usually). Not "redelivered":
    nothing was delivered twice. Check with the customer first, then close it."""
    label = TYPE_LABELS[case["type"]].lower()
    settle = resolve("no_action_needed", "Delivered on the first attempt; nothing else to do.")
    if "called_customer" in logged(case):
        return ("delivered_first_time.called",
                step("Resolve as no action needed", settle,
                     alternatives=[{"action": "Issue a credit",
                                    "prefill": resolve("credited", "Credit issued for the trouble.", "issued_credit")}]),
                "The order was delivered on the first attempt and the customer has been called.")
    status = "in_progress" if case["status"] in ("open", "waiting") else None
    call = prefill("called_customer", "Called the customer: the order was delivered on the first attempt.",
                   status=status)
    return ("delivered_first_time",
            step("Call the customer: the order was delivered on the first attempt", call,
                 alternatives=[{"action": "Resolve as no action needed", "prefill": settle}]),
            f"The order was delivered on the first attempt, with no failed delivery or redelivery, so this"
            f" {label} case needs checking with the customer before it is closed.")


def recommend(case: dict, now: datetime, can_own: bool = True) -> dict:
    """{rule, action, why, customer_update, prefill, alternatives} for this case now.

    `can_own`: whether the person reading it may own cases (constants.OWNER_ROLES).
    Only the wording of an open case's `why` depends on it: submitting the first
    step takes the case for a dispatcher or manager, not for customer service."""
    case_type, status = case["type"], case["status"]
    label = TYPE_LABELS[case_type].lower()

    def result(rule: str, chosen: dict, why: str) -> dict:
        return {"rule": rule, "why": why, **chosen}

    if status == "resolved":
        outcome = OUTCOME_LABELS.get(case.get("outcome"), "resolved").lower()
        return result("resolved", step(f"Nothing to do: resolved ({outcome})", None),
                      "The case is closed. A manager can reopen it if something new comes up.")

    if case.get("order_status") == "completed" and case.get("delivered_at") and case_type != "damaged":
        if case_type not in TIMING_TYPES and not was_redelivered(case):
            return result(*delivered_first_time(case))
        outcome = delivered_outcome(case)
        return result("delivered", step(f"Resolve as {OUTCOME_LABELS[outcome].lower()}",
                                        resolve(outcome, f"Goods delivered; resolved as {OUTCOME_LABELS[outcome].lower()}.")),
                      "The order has been delivered, so the case only needs closing.")

    if status == "waiting" and case.get("waiting_on") == "customer":
        waited = None
        if case.get("waiting_since"):
            waited = (now - parse_iso(case["waiting_since"])).total_seconds() / 60
        escalated = escalation(case_type, case.get("carrier_kind"))
        if waited is not None and waited > WAITING_ESCALATE_MINUTES and escalated:
            return result(f"{case_type}.waiting_on_customer_over_4h", escalated,
                          f"Waiting on the customer for {duration(waited)}, over {WAITING_ESCALATE_MINUTES // 60}h,"
                          f" on a {label} case.")
        so_far = f" for {duration(waited)}" if waited is not None else ""
        later = f"; escalate after {WAITING_ESCALATE_MINUTES // 60}h" if escalated else ""
        return result("waiting_on_customer",
                      step("Wait for the customer's reply, then log it",
                           prefill("called_customer", "Customer replied.", status="in_progress")),
                      f"Waiting on the customer{so_far}{later}.")

    if status == "waiting":
        return result("waiting_on_carrier",
                      step("Follow up with the carrier",
                           prefill("contacted_carrier", "Carrier replied.", status="in_progress")),
                      "Waiting on the carrier; when they answer, log it and take the case back in progress.")

    history = logged(case)
    if "scheduled_redelivery" in history and case.get("order_status") in IN_TRANSIT:
        return result("redelivery_under_way", step("Wait for the redelivery, then resolve the case", None),
                      "A redelivery is scheduled and the order is back with dispatch. No action is needed until"
                      " it's delivered; the driver's report will show here.")

    if NEXT[case_type] and history & set(FIRST_DONE[case_type]):
        return result(f"{case_type}.next", NEXT[case_type],
                      f"The first step for a {label} case is done ({FIRST[case_type]['action'].lower()}).")

    first = FIRST[case_type]
    if status == "open":
        first = {**first, "prefill": {**first["prefill"], "status": "in_progress"}}
        why = (f"First step for a {label} case. Nobody owns it yet: submitting this takes it." if can_own
               else f"First step for a {label} case. Nobody owns it yet: a dispatcher or manager takes it"
                    " by logging this step.")
    else:
        why = f"First step for a {label} case."
    return result(f"{case_type}.first", first, why)
