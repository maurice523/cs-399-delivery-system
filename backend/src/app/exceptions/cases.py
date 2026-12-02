"""How signals become cases: open a new one, or attach to the order's open case.

Functions here plan statements; they don't run them. Each returns
(guards, writes) so the caller can put every guard at the front of its one
batch, next to its own (for a driver report, the delivery's guard and writes).

One open case per order: a new case is guarded by repo.require_no_open_case
(and the unique index behind it); attaching to an open case is guarded by its
version, and adds 1 to it. If either guard fails, someone else changed things
between our read and our write: the caller reads again and re-plans.
"""

from datetime import datetime

from app import repo
from app.db import Database, Stmt, to_iso
from app.exceptions import detect
from app.exceptions.constants import DRIVER_REASON_LABELS, TYPE_LABELS
from app.local_time import clock, parse_iso, stamp

Plan = tuple[list[Stmt], list[Stmt]]

# The driver's own words, cleared of any analysis made of the old words.
_FRESH_DRIVER_SENTIMENT = {
    "driver_sentiment": None,
    "driver_sentiment_label": None,
    "driver_sentiment_scores": None,
    "driver_sentiment_status": "none",  # the sentiment service fills these in after the batch (analysis.py)
}


def failed_delivery(order_id: int, case: dict | None, reason_code: str, text: str | None, now: str) -> Plan:
    """A driver reported Not delivered, picking `reason_code` and maybe writing `text`.

    No open case: open one, typed by the reason, holding the driver's text.
    An open case: log the report on it, keep the newest driver text, and let a
    `delay` case take the more specific type (detect.attached_type).
    """
    case_type, rule = detect.driver_report(False, reason_code)
    label = DRIVER_REASON_LABELS[reason_code]
    if case is None:
        note = f"Opened by rule {rule}: driver reported Not delivered ({label})"
        return [repo.require_no_open_case(order_id)], repo.open_case(order_id, case_type, rule, note, now, driver_text=text)

    fields = {}
    new_type = detect.attached_type(case["type"], case_type)
    if new_type != case["type"]:
        fields["type"] = new_type
    if text:
        fields.update(driver_text=text, **_FRESH_DRIVER_SENTIMENT)
    writes = [
        repo.update_case(case["id"], now, **fields),
        repo.add_case_action(case["id"], None, "event_added", f"Driver reported Not delivered ({label})", now),
    ]
    if new_type != case["type"]:
        writes.append(repo.add_case_action(
            case["id"], None, "type_changed", f"Type changed from {case['type']} to {new_type} by rule {rule}", now))
    return [repo.require_exception_version(case["id"], case["version"])], writes


def customer_ticket(order_id: int, case: dict | None, category: str, text: str, staff_id: int | None, now: str,
                    imported_batch_id: int | None = None, ticket_at: str | None = None) -> Plan:
    """Customer service logged a ticket on the order (staff_id), or it came in a CSV
    import (imported_batch_id; staff_id None, so the history lines are the system's).
    `ticket_at` is when the customer got in touch, if not `now` (an imported ticket's time).

    No open case: open one, typed by the ticket's category, with the ticket.
    An open case: the ticket attaches to it (version + 1), and a `delay` case
    takes the more specific type (detect.attached_type), as for a driver report.

    Either way the ticket starts unanalyzed and the case's cs_* columns are
    worked out again from its tickets (repo.refresh_cs_sentiment), so a case that
    already holds an angrier, analyzed ticket keeps it. History: [type_changed],
    then ticket_added by the person who logged it, so a 409 on someone's case page
    names them, not "an automatic update".
    """
    case_type, rule = detect.customer_ticket(category)
    added = repo.add_case_action
    line = f"Customer ticket: {category}"
    if case is None:
        note = f"Opened by rule {rule}: customer ticket ({TYPE_LABELS[case_type].lower()})"
        writes = repo.open_case(order_id, case_type, rule, note, now)
        writes += [
            repo.insert_ticket(order_id, staff_id, category, text, ticket_at or now, imported_batch_id=imported_batch_id),
            repo.refresh_cs_sentiment_for_open_case(order_id),
            Stmt(
                "INSERT INTO exception_actions (exception_id, staff_id, action_type, note, created_at)"
                " SELECT id, ?, 'ticket_added', ?, ? FROM exceptions WHERE order_id = ? AND status != 'resolved'",
                (staff_id, line, now, order_id),
            ),
        ]
        return [repo.require_no_open_case(order_id)], writes

    new_type = detect.attached_type(case["type"], case_type)
    writes = [repo.update_case(case["id"], now, **({"type": new_type} if new_type != case["type"] else {}))]
    if new_type != case["type"]:
        writes.append(added(case["id"], None, "type_changed",
                            f"Type changed from {case['type']} to {new_type} by rule {rule}", now))
    writes += [
        repo.insert_ticket(order_id, staff_id, category, text, ticket_at or now, exception_id=case["id"],
                           imported_batch_id=imported_batch_id),
        repo.refresh_cs_sentiment(case["id"]),
        added(case["id"], staff_id, "ticket_added", line, now),
    ]
    return [repo.require_exception_version(case["id"], case["version"])], writes


def delivered(order: dict, case: dict | None, at: datetime, now: str | None = None) -> Plan:
    """The order was delivered. An open case logs it, with how late it was, for the
    dispatcher to resolve (with delivered_late or redelivered); nothing is resolved automatically.
    `now` is when it's logged, if not `at` (a carrier's delivery that came in a CSV import)."""
    if case is None:
        return [], []
    note = f"Delivered at {clock(at)}"
    if order.get("promised_by"):
        late = round((at - parse_iso(order["promised_by"])).total_seconds() / 60)
        if late > 0:
            note += f" ({late} min late)"
    now = now or to_iso(at)
    return (
        [repo.require_exception_version(case["id"], case["version"])],
        [repo.update_case(case["id"], now), repo.add_case_action(case["id"], None, "event_added", note, now)],
    )


async def detect_delays(db: Database, now: datetime) -> int:
    """The delay rule: open a case for every order still on its way after its deadline.

    Runs on every queue read, so no scheduled job is needed. Idempotent: the
    inserts re-check the rule inside the batch, so running it twice, or twice
    at once, opens each case once. Returns how many cases it opened.
    """
    current = to_iso(now)
    stmts = []
    for order in await repo.delay_candidates(db, current):
        detection = detect.past_promised_by(order, now)
        if detection is None:
            continue
        status = order["status"].replace("-", " ")
        note = f"Opened by rule {detection[1]}: still {status} after the {stamp(parse_iso(order['promised_by']))} deadline"
        stmts += repo.open_delay_case(order["id"], note, current)
    if not stmts:
        return 0
    results = await db.batch(stmts)
    return sum(result.changes for result in results[::2])  # the case inserts, not their history lines
