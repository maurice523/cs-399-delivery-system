"""Detection rules (FR-2): which signals open a case, and of what type.

Classification is rules only. Each rule is a plain function that returns
(type, rule_name), or None when the signal is not an exception. The rule name
is stored in exceptions.detected_by, so a case always says which rule opened it.

The callers (cases.py, and later the ticket form and the CSV import) decide
whether the result opens a new case or attaches to the order's open one.
"""

from datetime import datetime

from app.exceptions.constants import (
    DRIVER_REASONS,
    IN_TRANSIT,
    RULE_CARRIER_EVENT,
    RULE_CUSTOMER_TICKET,
    RULE_DRIVER_REPORT,
    RULE_PAST_PROMISED_BY,
    TICKET_CATEGORIES,
)
from app.local_time import parse_iso

Detection = tuple[str, str] | None

# Carrier portal events that are exceptions. Others (picked_up, in_transit, delivered) are not.
CARRIER_EVENT_TYPES = {
    "pickup_missed": "missed_pickup",
    "damaged": "damaged",
    "delay_reported": "delay",
}


def driver_report(success: bool, reason_code: str | None) -> Detection:
    """A driver reported a delivery. Not delivered opens a case typed by the reason they picked."""
    if success:
        return None
    if reason_code not in DRIVER_REASONS:
        raise ValueError(f"unknown driver reason {reason_code!r}")
    return DRIVER_REASONS[reason_code], RULE_DRIVER_REPORT


def past_promised_by(order: dict, now: datetime) -> Detection:
    """The goods are still on their way (pending, assigned or out for delivery) after the deadline."""
    promised_by = order.get("promised_by")
    if order["status"] not in IN_TRANSIT or not promised_by:
        return None
    if parse_iso(promised_by) >= now:
        return None
    return "delay", RULE_PAST_PROMISED_BY


def carrier_event(event_type: str) -> Detection:
    """A carrier portal event (from the CSV import) that maps straight to a type."""
    case_type = CARRIER_EVENT_TYPES.get(event_type)
    return (case_type, RULE_CARRIER_EVENT) if case_type else None


def customer_ticket(category: str) -> Detection:
    """A customer-service ticket: its category is the type."""
    if category not in TICKET_CATEGORIES:
        raise ValueError(f"unknown ticket category {category!r}")
    return category, RULE_CUSTOMER_TICKET


def attached_type(current: str, incoming: str) -> str:
    """The type of an open case after another signal attaches to it.

    `delay` only says the goods are late, not why. When a later signal names the
    cause (the driver picks "Damaged", say), the case takes that type; the
    change is logged. Any other type was picked by a rule with a reason, or by a
    dispatcher, so it stays.
    """
    return incoming if current == "delay" and incoming != "delay" else current
