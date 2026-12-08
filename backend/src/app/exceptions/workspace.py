"""The case workspace (FR-4): one case's page, and the writes people make on it.

Reads: `detail` is everything the case page shows: the queue row (score and
factors), the order and where it stands in dispatch, the timeline, the recommended next action, the order's
other cases, and what the viewer may do here.

Writes: assign, act (log a work action, maybe change status) and change_type.
Each follows read -> decide -> one batch:

    require_exception_version(id, version the user loaded)   <- guard, first
    [other guards, e.g. the order is still under review]
    UPDATE exceptions ... version = version + 1              <- the change
    INSERT exception_actions ...                             <- its history line(s)

so the case and its history change together or not at all (the reliability
requirement). A stale version is refused before writing, with who changed the
case and when (VersionConflict -> 409). If someone else's write lands between
our read and our batch, the guard rolls the batch back and we report the same
409 from a fresh read.

Roles (backend-enforced; the routers also gate assign and type changes):
- manager: everything, including reopening a resolved case and reassigning
  someone else's case
- dispatcher: take an unowned case or hand on their own; status, type and every
  work action; not reopen, not take a case someone else owns
- customer service: notes only (no status, owner or type changes)
"""

from datetime import datetime

from app import repo, sentiment, services
from app.db import ConflictError, Database, DatabaseConflict, Result, Stmt, to_iso
from app.exceptions import queue, recommend, timeline
from app.exceptions import analysis
from app.exceptions.constants import (
    CLOSING_OUTCOMES,
    OUTCOME_EVENTS,
    OUTCOME_LABELS,
    OUTCOMES,
    OWNER_ROLES,
    STAFF_ROLES,
    STATUS_LABELS,
    TRANSITIONS,
    TYPE_LABELS,
    WORK_ACTIONS,
)
from app.local_time import duration, parse_iso
from app.services import NotFoundError


class Forbidden(Exception):
    """The caller's role may not do this (403)."""


class Invalid(Exception):
    """The request names something that can't be used here, e.g. an owner who can't own cases (422)."""


class VersionConflict(ConflictError):
    """The case changed since the caller loaded it. Nothing was written (409).

    `info` is the `conflict` object of the 409 body: who changed it, when, and the
    version to reload to.
    """

    def __init__(self, message: str, info: dict):
        super().__init__(message)
        self.info = info


def ago(seconds: float) -> str:
    """'12s ago', '3m ago', '2h 5m ago'."""
    seconds = max(int(seconds), 0)
    return f"{seconds}s ago" if seconds < 60 else f"{duration(seconds / 60)} ago"


async def version_conflict(db: Database, case: dict, sent_version: int, user, now: datetime) -> VersionConflict:
    """Build the 409 for a case now at case["version"] when the caller sent `sent_version`.

    "Who" is the newest history line (every version bump writes one); "when" is
    the case's updated_at.
    """
    last = await repo.last_case_action(db, case["id"])
    if last and last["staff_id"] is not None:
        by = {"kind": "staff", "id": last["staff_id"], "name": last["staff_name"], "role": last["staff_role"]}
        who = "You" if user is not None and last["staff_id"] == user.id else last["staff_name"].split()[0]
    else:
        by = timeline.SYSTEM
        who = "An automatic update"
    seconds = (now - parse_iso(case["updated_at"])).total_seconds()
    message = f"{who} updated this case {ago(seconds)}. Reload to see it."
    info = {
        "exception_id": case["id"],
        "your_version": sent_version,
        "current_version": case["version"],
        "updated_at": case["updated_at"],
        "seconds_ago": max(int(seconds), 0),
        "updated_by": by,
        "last_action": {"action_type": last["action_type"], "note": last["note"]} if last else None,
    }
    return VersionConflict(message, info)


# --- Reading -------------------------------------------------------------------------------------


# An order's address may be corrected only while no driver has it and it isn't finished.
CORRECTABLE_ORDER_STATUSES = ("pending", "under-review")


def outcomes_for(case: dict) -> list[str]:
    """The outcomes a case may be resolved with now. On an order still held under
    review, only those that close the order; the rest need the redelivery first."""
    return list(CLOSING_OUTCOMES) if case.get("order_status") == "under-review" else list(OUTCOMES)


def permissions(case: dict, user, unanalyzed: bool = False) -> dict:
    """What this viewer may do on this case now, so a frontend shows only what will work.

    `unanalyzed`: the case has words the model hasn't scored (failed, or never sent).
    """
    role, status, owner = user.role, case["status"], case["owner_id"]
    resolved = status == "resolved"
    can_own = role in OWNER_ROLES
    can_assign = can_own and not resolved and (role == "manager" or owner in (None, user.id))
    if not can_own:
        statuses = []
    elif resolved:
        statuses = list(TRANSITIONS["resolved"]) if role == "manager" else []
    else:
        statuses = list(TRANSITIONS[status])
    return {
        "can_assign": can_assign,
        "can_take": can_assign and owner != user.id,
        "can_change_type": can_own and not resolved,
        "can_reopen": role == "manager" and resolved,
        "statuses": statuses,
        "action_types": ["note"] if role not in OWNER_ROLES or resolved else list(WORK_ACTIONS),
        "outcomes": outcomes_for(case) if "resolved" in statuses else [],
        "can_analyze": unanalyzed and sentiment.enabled(),
        "can_send_update": role in STAFF_ROLES,  # GET .../draft, POST .../messages (any status)
        "can_correct_address": can_own and not resolved and case.get("order_status") in CORRECTABLE_ORDER_STATUSES,
    }


async def detail(db: Database, exception_id: int, user, now: datetime) -> dict:
    """The case page: the queue row plus the order, timeline, recommendation,
    the order's other cases and the viewer's permissions."""
    case = await repo.get_case(db, exception_id)
    if case is None:
        raise NotFoundError(f"case {exception_id} not found")
    events = await repo.order_events(db, case["order_id"])
    entries = timeline.build(
        events,
        await repo.case_tickets(db, exception_id),
        await repo.case_actions(db, exception_id),
        await repo.case_messages(db, exception_id),
        case["carrier_name"],
    )
    row = queue.queue_row(case, now)
    driver = {"id": case["driver_id"], "name": case["driver_name"]} if case["driver_id"] else None
    tickets = await repo.ticket_sentiment_counts(db, exception_id)
    unanalyzed = await analysis.needs_analysis(db, case)
    return {
        **row,
        "customer": {**row["customer"], "phone": case["customer_phone"]},
        "updated_at": case["updated_at"],
        "order": {
            "id": case["order_id"],
            "tracking_number": case["tracking_number"],
            "status": case["order_status"],
            "address": case["address"],
            "city": case["city"],
            "state": case["state"],
            "package_description": case["package_description"],
            "weight_kg": case["weight_kg"],
            "created_at": case["order_created_at"],
            "promised_by": case["promised_by"],
            "delivered_at": case["delivered_at"],
            "driver": driver,
        },
        "order_dispatch": await services.order_dispatch(db, case["order_id"], case["order_status"],
                                                        case["carrier_kind"], case["carrier_name"], driver,
                                                        case["delivered_at"], events[-1] if events else None),
        "recommendation": recommend.recommend(case, now, can_own=user.role in OWNER_ROLES),
        "timeline": entries,
        "other_cases": [c for c in await repo.order_cases(db, case["order_id"]) if c["id"] != exception_id],
        "permissions": permissions(case, user, unanalyzed),
        "sentiment": {
            "enabled": sentiment.enabled(),
            "driver": case["driver_sentiment_status"] if case["driver_text"] else None,
            "customer": case["cs_sentiment_status"] if case["cs_text"] else None,
            "tickets": {status: tickets.get(status, 0) for status in ("analyzed", "failed", "none")},
        },
        "generated_at": to_iso(now),
    }


# --- Writing -------------------------------------------------------------------------------------


async def _case_at(db: Database, exception_id: int, version: int, user, now: datetime) -> dict:
    """The case, if it is still at the version the caller loaded."""
    case = await repo.get_case_row(db, exception_id)
    if case is None:
        raise NotFoundError(f"case {exception_id} not found")
    if case["version"] != version:
        raise await version_conflict(db, case, version, user, now)
    return case


async def _write(db: Database, case: dict, user, now: datetime, writes: list[Stmt],
                 guards: list[Stmt] = ()) -> list[Result]:
    """One batch: the version guard first, then any other guards, then the writes.
    Returns the batch's results (the guard's first)."""
    try:
        return await db.batch([repo.require_exception_version(case["id"], case["version"]), *guards, *writes])
    except DatabaseConflict:
        fresh = await repo.get_case_row(db, case["id"])
        if fresh is not None and fresh["version"] != case["version"]:
            raise await version_conflict(db, fresh, case["version"], user, now) from None
        raise  # something else changed (e.g. the order left under review): the generic 409


async def assign(db: Database, exception_id: int, user, owner_id: int, version: int, now: datetime) -> None:
    """Give the case an owner (a dispatcher or manager). An open case moves to in_progress.

    Managers may assign or reassign any case. Dispatchers may take an unowned
    case, or hand on one they own, to any dispatcher or manager; taking a case
    someone else owns is for a manager. A resolved case can't be assigned
    (reopen it first). There is no unassign: in_progress and waiting need an
    owner, and a case can't go back to open.
    """
    if user.role not in OWNER_ROLES:
        raise Forbidden("Only dispatchers and managers can assign cases")
    case = await _case_at(db, exception_id, version, user, now)
    if case["status"] == "resolved":
        raise ConflictError("This case is resolved. A manager can reopen it first.")
    if user.role == "dispatcher" and case["owner_id"] not in (None, user.id):
        raise Forbidden("Someone else owns this case; only a manager can reassign it")
    owner = await repo.get_staff(db, owner_id)
    if owner is None or owner["role"] not in OWNER_ROLES:
        raise Invalid("The owner must be a dispatcher or a manager")
    if owner_id == case["owner_id"]:
        raise ConflictError(f"{owner['name']} already owns this case")

    stamp = to_iso(now)
    fields = {"owner_id": owner_id}
    from_status = to_status = None
    if case["status"] == "open":
        fields["status"] = to_status = "in_progress"
        from_status = "open"
    if case["owner_id"] is not None:
        previous = await repo.get_staff(db, case["owner_id"])
        note = f"Reassigned from {previous['name'] if previous else 'someone'} to {owner['name']}"
    elif owner_id == user.id:
        note = f"{owner['name']} took the case"
    else:
        note = f"Assigned to {owner['name']}"
    await _write(db, case, user, now, [
        repo.update_case(exception_id, stamp, **fields),
        repo.add_case_action(exception_id, user.id, "assigned", note, stamp, from_status, to_status),
    ])


def _status_note(status: str, outcome: str | None, waiting_on: str | None, reopened: bool) -> str:
    """The default note on a status change logged without one."""
    if reopened:
        return "Reopened"
    if status == "resolved":
        return f"Resolved: {OUTCOME_LABELS[outcome].lower()}"
    if status == "waiting":
        return f"Waiting on {waiting_on}"
    return "Back in progress"


def address_change_note(order: dict, address: str, place: dict) -> str:
    """The history line's account of a corrected address: old -> new, and the route if it changed."""
    text = f"Address corrected: {order['address']}, {order['city']} → {address}, {place['city']}"
    if place["route_id"] != order["route_id"]:
        carrier = f", {place['carrier_name']}" if place["carrier_kind"] == "contract" else ""
        text += f" (now on {place['route_code']}{carrier})"
    return text + "."


async def address_correction(db: Database, order: dict, address: str, city: str, stamp: str,
                             ) -> tuple[list[Stmt], list[Stmt], str | None]:
    """(guards, writes, history text) for correcting the order's address; nothing when it
    is the address the order already has. Invalid if we don't serve the city; ConflictError
    if a driver has the order or it is finished."""
    if order["status"] not in CORRECTABLE_ORDER_STATUSES:
        raise ConflictError("The address can only be corrected while the order is pending or held under review,"
                            " not once a driver has it or it is finished.")
    try:
        place = await services.place_for(db, city)
    except services.UnservedCity as exc:
        raise Invalid(str(exc)) from None
    if address == order["address"] and place["city"] == order["city"] and place["route_id"] == order["route_id"]:
        return [], [], None
    return ([repo.require_order_status(order["id"], order["status"])],
            [repo.correct_address(order["id"], address, place["city"], place["route_id"], place["state"], stamp)],
            address_change_note(order, address, place))


async def act(db: Database, exception_id: int, user, action_type: str, note: str | None, status: str | None,
              outcome: str | None, waiting_on: str | None, version: int, now: datetime,
              address: str | None = None, city: str | None = None) -> None:
    """One submit of the action form: log a work action and, optionally, change status.

    The request model has already checked the field pairs (resolved needs an
    outcome, waiting needs waiting_on, a bare note needs text). Here:

    - Customer service may only log a `note`, with no status change (403).
    - A resolved case takes notes only, until a manager reopens it.
    - The status change must be in TRANSITIONS (409 otherwise); reopening
      (resolved -> in_progress) is manager-only and is logged as `reopened`.
    - A status change on a case nobody owns makes the person submitting it the
      owner (an `assigned` line), because in_progress and waiting need an owner
      and a dispatcher who works a case has taken it.
    - `scheduled_redelivery` on an order under review sends the order back to
      dispatch (services.requeue_plan) in the same batch, then auto-assigns with
      swaps (a redelivery may take the slot of an order a driver hasn't started).
      Still one history line and one version bump.
    - Resolving a case whose order is under review: with a closing outcome
      (returned to sender, credited, reshipped, no action needed) the same batch
      closes the order (services.close_order_plan, under-review -> completed);
      with any other outcome it is refused (409) unless the same submit is the
      scheduled_redelivery: the goods still have to reach the customer.
    - Resolving as returned to sender or reshipped also adds that `system` event
      to the order's stream.
    - `confirmed_address` with an `address` and `city` corrects the order's
      address while it is pending or held under review (409 otherwise; 422 for
      a city we don't serve). The same batch updates the order's address, city,
      route and state, guarded on the order's status, and the action's history
      line says old -> new (and the new route, if it changed). A pending order
      is then offered to auto-assign again: it may be on another route, or have
      moved between the fleet and a contract carrier. Correcting to the address
      the order already has logs the action alone.

    History lines: [assigned, if taken] then one line for the submit (the work
    action carrying the status change; `status_changed` for a bare note that
    changes status; `reopened` on a reopen, followed by the work action if it
    isn't a bare note).
    """
    if user.role not in OWNER_ROLES and (action_type != "note" or status or outcome or waiting_on):
        raise Forbidden("Customer service can add notes; status, owner and type changes are for dispatchers")
    case = await _case_at(db, exception_id, version, user, now)
    current = case["status"]
    if current == "resolved" and status is None and action_type != "note":
        raise ConflictError("This case is resolved. A manager can reopen it first.")
    reopened = False
    if address is not None and current == "resolved":
        raise ConflictError("This case is resolved. A manager can reopen it first.")
    if status is not None:
        if status == current:
            raise ConflictError(f"The case is already {STATUS_LABELS[current]}")
        if status not in TRANSITIONS[current]:
            raise ConflictError(f"A case can't go from {STATUS_LABELS[current]} to {STATUS_LABELS[status]}")
        if current == "resolved":
            if user.role != "manager":
                raise Forbidden("Only a manager can reopen a resolved case")
            reopened = True

    order = await repo.get_order(db, case["order_id"])
    held = order["status"] == "under-review"
    closes_order = status == "resolved" and held and outcome in CLOSING_OUTCOMES
    if status == "resolved" and held and not closes_order and action_type != "scheduled_redelivery":
        raise ConflictError(
            f"The order is still held under review, so it can't be resolved as {OUTCOME_LABELS[outcome].lower()}."
            " Schedule the redelivery first, or resolve it as returned to sender, credited, reshipped"
            " or no action needed.")

    stamp = to_iso(now)
    fields: dict = {}
    lines: list[Stmt] = []
    guards: list[Stmt] = []
    if status is not None:
        fields["status"] = status
        fields["waiting_on"] = waiting_on if status == "waiting" else None
        fields["outcome"] = outcome if status == "resolved" else None
        fields["resolved_at"] = stamp if status == "resolved" else None
        if case["owner_id"] is None:
            fields["owner_id"] = user.id
            lines.append(repo.add_case_action(exception_id, user.id, "assigned", f"{user.name} took the case", stamp))

    requeue = action_type == "scheduled_redelivery" and held and not closes_order
    order_writes: list[Stmt] = []
    if requeue:
        order_guards, order_writes = services.requeue_plan(order["id"], stamp)
        guards += order_guards
        note = f"{note} {services.REDELIVERY_NOTE}" if note else services.REDELIVERY_NOTE
    elif closes_order:
        order_guards, order_writes = services.close_order_plan(order["id"], stamp)
        guards += order_guards
        note = (f"{note} {services.CLOSE_ORDER_NOTE}" if note
                else f"{_status_note(status, outcome, waiting_on, False)}. {services.CLOSE_ORDER_NOTE}")
    if status == "resolved" and outcome in OUTCOME_EVENTS:
        order_writes = [*order_writes, repo.insert_event(order["id"], "system", outcome, stamp, OUTCOME_EVENTS[outcome])]
    corrected = False
    if address is not None:
        fix_guards, fix_writes, fix_text = await address_correction(db, order, address, city, stamp)
        guards += fix_guards
        order_writes = [*fix_writes, *order_writes]  # before a close, which checks nothing about the address
        if fix_text:
            corrected = True
            note = f"{fix_text} {note}" if note else fix_text

    move = (current, status) if status is not None else (None, None)
    if reopened:
        lines.append(repo.add_case_action(exception_id, user.id, "reopened",
                                          note if action_type == "note" else _status_note(status, None, None, True),
                                          stamp, *move))
        if action_type != "note":
            lines.append(repo.add_case_action(exception_id, user.id, action_type, note, stamp))
    elif action_type == "note" and status is not None:
        lines.append(repo.add_case_action(exception_id, user.id, "status_changed",
                                          note or _status_note(status, outcome, waiting_on, False), stamp, *move))
    else:
        lines.append(repo.add_case_action(exception_id, user.id, action_type, note, stamp, *move))

    writes = [repo.update_case(exception_id, stamp, **fields), *lines, *order_writes]
    await _write(db, case, user, now, writes, guards)
    if requeue:
        await services.auto_assign_quietly(db, swap=True)
    elif corrected and order["status"] == "pending":
        await services.auto_assign_quietly(db)


async def change_type(db: Database, exception_id: int, user, new_type: str, note: str | None, version: int,
                      now: datetime) -> None:
    """Reclassify the case (dispatchers and managers). Logged as `type_changed` with the
    old and new type. Not on a resolved case: its type is what the dashboard counts."""
    if user.role not in OWNER_ROLES:
        raise Forbidden("Only dispatchers and managers can change a case's type")
    case = await _case_at(db, exception_id, version, user, now)
    if case["status"] == "resolved":
        raise ConflictError("This case is resolved. A manager can reopen it first.")
    old = case["type"]
    if new_type == old:
        raise ConflictError(f"The case is already {TYPE_LABELS[old].lower()}")
    stamp = to_iso(now)
    text = f"Type changed from {old} to {new_type}" + (f": {note}" if note else "")
    await _write(db, case, user, now, [
        repo.update_case(exception_id, stamp, type=new_type),
        repo.add_case_action(exception_id, user.id, "type_changed", text, stamp),
    ])
