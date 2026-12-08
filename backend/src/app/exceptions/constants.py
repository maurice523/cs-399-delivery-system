"""The words a case is made of. The database CHECKs the fixed lists (types,
statuses, outcomes, segments, sources, ticket categories); the lists that will
grow (event types, action types, rule names) are only checked here."""

STAFF_ROLES = ("manager", "dispatcher", "customer_service")
SEGMENTS = ("key_account", "business", "occasional")
SEGMENT_LABELS = {"key_account": "Key account", "business": "Business", "occasional": "Occasional"}

TYPES = ("delay", "failed_attempt", "wrong_address", "damaged", "refused", "missed_pickup", "other")
TYPE_LABELS = {
    "delay": "Delay",
    "failed_attempt": "Failed attempt",
    "wrong_address": "Wrong address",
    "damaged": "Damaged",
    "refused": "Refused",
    "missed_pickup": "Missed pickup",
    "other": "Other",
}
STATUSES = ("open", "in_progress", "waiting", "resolved")
WAITING_ON = ("customer", "carrier")
OUTCOMES = (
    "redelivered",
    "delivered_late",
    "address_corrected",
    "reshipped",
    "returned_to_sender",
    "credited",
    "no_action_needed",
)

# Resolving a case whose order is held under review (after a failed delivery):
# these outcomes close the order in dispatch (under-review -> completed, in the
# same batch); the others mean the goods reach the customer, so they need the
# redelivery scheduled first (scheduled_redelivery sends the order back to pending).
CLOSING_OUTCOMES = ("returned_to_sender", "credited", "reshipped", "no_action_needed")
# Outcomes that are also an event in the order's stream (source "system"), as in the seeded history.
OUTCOME_EVENTS = {"returned_to_sender": None, "reshipped": "Replacement shipped"}

# Allowed status changes; the database trigger trg_exceptions_valid_transition has the same list.
TRANSITIONS = {
    "open": ("in_progress", "resolved"),
    "in_progress": ("waiting", "resolved"),
    "waiting": ("in_progress", "resolved"),
    "resolved": ("in_progress",),  # reopening
}

# What a driver picks on Not delivered, and the case type it opens.
DRIVER_REASONS = {
    "nobody_home": "failed_attempt",
    "wrong_address": "wrong_address",
    "damaged": "damaged",
    "refused": "refused",
    "other": "other",
}
DRIVER_REASON_LABELS = {
    "nobody_home": "Nobody home",
    "wrong_address": "Wrong address",
    "damaged": "Damaged",
    "refused": "Refused",
    "other": "Other",
}

# Order statuses in which the goods are still on their way: the delay rule watches these.
# (under-review already has a case from the failed attempt; completed is delivered.)
IN_TRANSIT = ("pending", "assigned", "out-for-delivery")

# A ticket's category is the case type it opens (or attaches to).
TICKET_CATEGORIES = ("delay", "failed_attempt", "wrong_address", "damaged", "other")

# Who noticed the problem: exceptions.detected_by holds one of these, or "staff:<id>".
RULE_DRIVER_REPORT = "driver_report"
RULE_PAST_PROMISED_BY = "past_promised_by"
RULE_CARRIER_EVENT = "carrier_event"
RULE_CUSTOMER_TICKET = "customer_ticket"

EVENT_SOURCES = ("driver_app", "store", "carrier_portal", "cs_ticket", "system")
EVENT_TYPES = {
    "store": ("order_placed",),
    "driver_app": ("out_for_delivery", "delivered", "not_delivered"),
    "carrier_portal": ("picked_up", "pickup_missed", "in_transit", "delay_reported", "damaged", "delivered"),
    "cs_ticket": ("customer_contact", "customer_complaint"),  # CSV ticket rows; stored as tickets, not events
    # bumped_for_redelivery / redelivery_prioritized: a waiting redelivery took the
    # slot of an order a driver hadn't started yet (services.auto_assign with swap)
    "system": ("returned_to_sender", "reshipped", "bumped_for_redelivery", "redelivery_prioritized"),
}

# The case history. The first group is what a person does from the action form;
# the second is written by the app itself when something changes.
WORK_ACTIONS = (
    "called_customer",
    "contacted_carrier",
    "contacted_driver",
    "scheduled_redelivery",
    "requested_reship",
    "confirmed_address",
    "issued_credit",
    "note",
)
CHANGE_ACTIONS = (
    "opened",
    "assigned",
    "status_changed",
    "type_changed",
    "reopened",
    "ticket_added",
    "event_added",
    "message_sent",
)
ACTION_TYPES = WORK_ACTIONS + CHANGE_ACTIONS

# Who may own a case (the database trigger trg_exceptions_owner_can_own_* has the same list).
OWNER_ROLES = ("manager", "dispatcher")

OUTCOME_LABELS = {
    "redelivered": "Redelivered",
    "delivered_late": "Delivered late",
    "address_corrected": "Address corrected",
    "reshipped": "Reshipped",
    "returned_to_sender": "Returned to sender",
    "credited": "Credited",
    "no_action_needed": "No action needed",
}
STATUS_LABELS = {"open": "open", "in_progress": "in progress", "waiting": "waiting", "resolved": "resolved"}

# Titles for the case timeline.
ACTION_LABELS = {
    "called_customer": "Called the customer",
    "contacted_carrier": "Contacted the carrier",
    "contacted_driver": "Contacted the driver",
    "scheduled_redelivery": "Scheduled a redelivery",
    "requested_reship": "Requested a reship",
    "confirmed_address": "Confirmed the address",
    "issued_credit": "Issued a credit",
    "note": "Note",
    "opened": "Case opened",
    "assigned": "Assigned",
    "status_changed": "Status changed",
    "type_changed": "Type changed",
    "reopened": "Reopened",
    "ticket_added": "Ticket added",
    "event_added": "New event",
    "message_sent": "Customer update sent",
}
EVENT_LABELS = {
    "order_placed": "Order placed",
    "out_for_delivery": "Out for delivery",
    "delivered": "Delivered",
    "not_delivered": "Not delivered",
    "picked_up": "Picked up",
    "pickup_missed": "Pickup missed",
    "in_transit": "In transit",
    "delay_reported": "Delay reported",
    "damaged": "Damaged in transit",
    "customer_contact": "Customer contact",
    "customer_complaint": "Customer complaint",
    "returned_to_sender": "Returned to sender",
    "reshipped": "Reshipped",
    "bumped_for_redelivery": "Moved back to pending for a redelivery",
    "redelivery_prioritized": "Redelivery given a driver's slot",
}
