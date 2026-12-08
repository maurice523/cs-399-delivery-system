"""Business rules: order status changes and auto-assignment, and the driver and
store signals that feed the exception cases.

Every action follows read -> decide (plain Python) -> write (one db.batch).
If the batch hits a database rule because something changed in between,
nothing is saved and we either re-plan or report a conflict.

The dispatch flow is the simulated transportation system: what drivers and the
store do is written to shipment_events, and a failed delivery opens (or
updates) the order's exception case in the same batch.
"""

import secrets
from datetime import datetime, timedelta, timezone

from app import repo, seed_data, seed_history
from app.db import ConflictError, Database, DatabaseConflict, Stmt, now_iso, to_iso
from app.demo_orders import DEMO_ORDERS
from app.exceptions import cases
from app.exceptions.constants import DRIVER_REASON_LABELS
from app.local_time import next_business_day_deadline

TRACKING_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
AUTO_ASSIGN_ATTEMPTS = 3
TRACKING_ATTEMPTS = 5
REPORT_ATTEMPTS = 3


class NotFoundError(Exception):
    """The order, driver or delivery doesn't exist (or isn't the caller's)."""


def new_tracking_number(rng=secrets.SystemRandom()) -> str:
    return "TRK-" + "".join(rng.choices(TRACKING_ALPHABET, k=6))


def is_free(driver: dict) -> bool:
    """A driver can take orders now: not on a run (Start delivery until Finish
    delivery) and holding fewer than max_orders assigned orders."""
    return not driver["on_run"] and driver["out_count"] == 0 and driver["assigned_count"] < driver["max_orders"]


def plan_auto_assignments(pending: list[dict], drivers: list[dict],
                          held: dict[int, set[int]] | None = None) -> list[tuple[int, int]]:
    """Pair pending orders, in line (repo.pending_orders: redeliveries first, then
    the earliest deadline, then the oldest), with free drivers, keeping each
    driver's orders on one route where the line allows.

    `held`: the routes each driver already holds orders on (repo.held_routes).
    Free drivers are those `is_free` accepts. Repeatedly:

    1. The most urgent order not yet placed picks the driver: a free driver who
       already holds orders on its route, else the free driver with the fewest
       orders (ties: the lowest id among them).
    2. That driver's remaining slots fill with the same route's orders, in line.
    3. Once the route has nothing left, the next order in line picks a driver
       the same way, so a driver with room takes another route's orders only
       when no driver holds that route and they have the fewest orders. Nobody
       sits half-empty while orders wait.

    Redeliveries are placed before any other order (step 2 doesn't jump an
    ordinary order on the same route ahead of a redelivery on another), so the
    line's first rule holds. An order with no route (from before every order had
    one) groups with nothing and goes, in line, to the driver with the fewest orders.
    """
    held = {driver_id: set(routes) for driver_id, routes in (held or {}).items()}
    load = {d["id"]: d["assigned_count"] for d in drivers if is_free(d)}
    capacity = {d["id"]: d["max_orders"] for d in drivers}
    pairs = []

    def give(order: dict, driver_id: int) -> None:
        pairs.append((order["id"], driver_id))
        if order.get("route_id") is not None:
            held.setdefault(driver_id, set()).add(order["route_id"])
        load[driver_id] += 1
        if load[driver_id] >= capacity[driver_id]:
            del load[driver_id]

    redeliveries = [o for o in pending if o.get("is_redelivery")]
    others = [o for o in pending if not o.get("is_redelivery")]
    for waiting in (redeliveries, others):
        while waiting and load:
            order = waiting.pop(0)
            route = order.get("route_id")
            on_route = [i for i in load if route is not None and route in held.get(i, ())]
            driver_id = min(on_route or load, key=lambda i: (load[i], i))
            give(order, driver_id)
            if route is None:
                continue
            for same in [o for o in waiting if o.get("route_id") == route]:
                if driver_id not in load:
                    break
                waiting.remove(same)
                give(same, driver_id)
    return pairs


def plan_swaps(waiting: list[dict], candidates: list[dict],
               held: dict[int, set[int]] | None = None) -> list[tuple[dict, dict]]:
    """Redeliveries no free driver could take, paired (in line) with the order whose
    slot each one takes. `candidates` come from repo.swap_candidates, least urgent
    first, and each is used once. A redelivery takes the least urgent candidate held
    by a driver who already holds orders on its route (`held`, repo.held_routes),
    else the least urgent candidate overall. Candidates are never redeliveries, so
    no redelivery is bumped for another, and a swap leaves the driver's count as it was."""
    held = held or {}
    left = list(candidates)
    pairs = []
    for order in waiting:
        if not left:
            break
        route = order.get("route_id")
        bumped = next((c for c in left if route is not None and route in held.get(c["driver_id"], ())), left[0])
        left.remove(bumped)
        pairs.append((order, bumped))
    return pairs


def swap_notes(order: dict, bumped: dict) -> tuple[str, str]:
    """The `system` events a swap writes: (on the redelivery, on the bumped order)."""
    driver = bumped["driver_name"]
    return (f"Assigned to {driver}; {bumped['tracking_number']} went back to pending to make room.",
            f"Moved back to pending so {driver} could take redelivery {order['tracking_number']}.")


async def auto_assign(db: Database, swap: bool = False) -> int:
    """Assign as many pending orders as free drivers can take, grouped by route
    (plan_auto_assignments). Returns how many.

    With `swap` (after a redelivery is sent back to dispatch), a redelivery that
    no free driver can take also takes the slot of the least urgent order held by
    a driver who hasn't started their run; that order goes back to pending. Plain
    auto-assign (new order, Finish delivery, the board's button) doesn't swap:
    redeliveries are first in line, so the next free slot is theirs anyway.
    """
    for _ in range(AUTO_ASSIGN_ATTEMPTS):
        pending = await repo.pending_orders(db)
        held = await repo.held_routes(db)
        pairs = plan_auto_assignments(pending, await repo.drivers_with_load(db), held)
        swaps = []
        if swap:
            paired = {order_id for order_id, _ in pairs}
            waiting = [o for o in pending if o["is_redelivery"] and o["id"] not in paired]
            if waiting:
                swaps = plan_swaps(waiting, await repo.swap_candidates(db), held)
        if not pairs and not swaps:
            return 0
        now = now_iso()
        guards, writes = [], []
        for order, bumped in swaps:
            swap_guards, swap_writes = repo.swap_for_redelivery(order["id"], bumped["id"], bumped["driver_id"], now,
                                                                *swap_notes(order, bumped))
            guards += swap_guards
            writes += swap_writes
        try:
            await db.batch(guards + [stmt for order_id, driver_id in pairs
                                     for stmt in repo.auto_assign(order_id, driver_id, now)] + writes)
            return len(pairs) + len(swaps)
        except ConflictError:
            continue  # someone changed orders or drivers since we read them; plan again
    raise ConflictError("auto-assign kept colliding with other changes; try again")


# --- Lifecycle actions ---------------------------------------------------------
#
# Each one reads, checks the rules in Python for a friendly error message, then
# writes one batch that starts with guards. If the data changed between our read
# and our write, a guard (or a database trigger) rolls everything back and the
# caller gets ConflictError. Errors: NotFoundError -> 404, ConflictError -> 409.


async def _order(db: Database, order_id: int) -> dict:
    order = await repo.get_order(db, order_id)
    if order is None:
        raise NotFoundError(f"order {order_id} not found")
    return order


async def _driver(db: Database, driver_id: int) -> dict:
    driver = await repo.get_driver_with_load(db, driver_id)
    if driver is None:
        raise NotFoundError(f"driver {driver_id} not found")
    return driver


class UnservedCity(Exception):
    """The city isn't one we deliver to (not in route_cities). The intake answers 422."""

    def __init__(self, city: str):
        super().__init__(f"We don't deliver to {city} yet")
        self.city = city


def clean_city(city: str) -> str:
    """Trimmed, with runs of spaces made one: "  New   Brunswick " -> "New Brunswick"."""
    return " ".join(city.split())


def phone_digits(phone: str) -> str:
    """The phone's digits, without a US country code: "+1 (609) 555-0100" -> "6095550100"."""
    digits = "".join(ch for ch in phone if ch.isdigit())
    return digits[1:] if len(digits) == 11 and digits.startswith("1") else digits


async def place_for(db: Database, city: str) -> dict:
    """The served city (repo.served_city: canonical spelling, route, state, carrier) for a
    city as someone typed it, matched case-insensitively. UnservedCity if we don't serve it."""
    place = await repo.served_city(db, clean_city(city))
    if place is None:
        raise UnservedCity(clean_city(city))
    return place


async def create_order(db: Database, fields: dict) -> dict:
    """Store a new pending order (the store's intake) and its order_placed event, then auto-assign.

    `fields` holds the six customer fields, plus an optional customer_id and
    promised_by (an aware datetime). Tracking number and status are ours, and so are:

    - the place: the city must be one we serve (UnservedCity otherwise); the
      order is stored with its canonical spelling, and gets the city's route
      and the route's state. A contract carrier's city stays with that carrier.
    - the deadline: without one, the order is due at 5 PM Eastern on the next
      business day, so no store order goes without.
    - the customer: without a customer_id, the customer with the same phone
      (digits only), or else a new `occasional` customer, made in the same batch.

    Returns the order with its route_code, carrier_name, carrier_kind and segment.
    """
    place = await place_for(db, fields["city"])
    now = datetime.now(timezone.utc)
    promised_by = fields.get("promised_by") or next_business_day_deadline(now)
    fields = {**fields, "promised_by": to_iso(promised_by), "city": place["city"],
              "route_id": place["route_id"], "state": place["state"]}
    customer_stmts, digits = [], None
    if fields.get("customer_id") is None:
        digits = phone_digits(fields["customer_phone"])
        customer_stmts = [repo.insert_customer_unless_phone_known(fields["customer_name"], fields["customer_phone"],
                                                                  digits)]
    for _ in range(TRACKING_ATTEMPTS):
        order = {**fields, "tracking_number": new_tracking_number()}
        try:
            result = (
                await db.batch(
                    customer_stmts
                    + [
                        repo.insert_order(order, to_iso(now), digits),
                        repo.insert_event_for_tracking(order["tracking_number"], "store", "order_placed", to_iso(now)),
                    ]
                )
            )[len(customer_stmts)]
            break
        except ConflictError as exc:
            if "orders.tracking_number" not in str(exc):
                raise
    else:
        raise ConflictError("could not create a unique tracking number; try again")
    await auto_assign(db)
    created = await repo.get_order(db, result.last_row_id)
    customer = await repo.get_customer(db, created["customer_id"]) if created["customer_id"] else None
    return {**created, "route_code": place["route_code"], "carrier_name": place["carrier_name"],
            "carrier_kind": place["carrier_kind"], "segment": customer["segment"] if customer else None}


async def assign_order(db: Database, order_id: int, driver_id: int) -> dict:
    """Manager: give a pending order to a driver, or move an assigned order to another one."""
    order = await _order(db, order_id)
    driver = await _driver(db, driver_id)
    if order["status"] not in ("pending", "assigned"):
        raise ConflictError(f"order is {order['status']}; only pending or assigned orders can be assigned")
    current = await repo.active_assignment(db, order_id) if order["status"] == "assigned" else None
    if current and current["driver_id"] == driver_id:
        raise ConflictError("order is already assigned to that driver")
    if driver["out_count"] > 0:
        raise ConflictError("driver is out on a delivery")
    if driver["on_run"]:
        raise ConflictError("driver is on a delivery and has not finished it yet")
    if driver["assigned_count"] >= driver["max_orders"]:
        raise ConflictError(f"driver already has {driver['max_orders']} orders")

    now = now_iso()
    stmts = [repo.require_order_status(order_id, order["status"]), repo.require_driver_free(driver_id)]
    if current:
        stmts += [repo.require_assigned_to(order_id, current["driver_id"]), repo.end_assignment(order_id)]
    stmts.append(repo.add_assignment(order_id, driver_id, "manager", now))
    stmts.append(repo.touch_order(order_id, now) if current else repo.set_order_status(order_id, "assigned", now))
    await db.batch(stmts)

    if current:
        await auto_assign(db)  # the previous driver has a free slot now
    return await repo.get_order(db, order_id)


async def unassign_order(db: Database, order_id: int) -> dict:
    """Manager: take an assigned order back to pending.

    This does not run auto-assign: the manager is holding the order. It stays
    pending until Jamal assigns it, presses "Auto-assign", or a later event
    (new order, driver finishing a run) picks it up in its turn (repo.PENDING_LINE).
    """
    order = await _order(db, order_id)
    if order["status"] != "assigned":
        raise ConflictError(f"order is {order['status']}; only assigned orders can be unassigned")
    now = now_iso()
    await db.batch(
        [
            repo.require_order_status(order_id, "assigned"),
            repo.end_assignment(order_id),
            repo.set_order_status(order_id, "pending", now),
        ]
    )
    return await repo.get_order(db, order_id)


REDELIVERY_NOTE = "Order sent back to dispatch for a redelivery."


def requeue_plan(order_id: int, now: str) -> tuple[list[Stmt], list[Stmt]]:
    """The dispatch half of a redelivery: the order goes from under review back to
    pending. Returns (guards, writes) for the caller's one batch; the caller runs
    auto_assign(swap=True) after it commits.

    Two callers, each logging exactly one scheduled_redelivery line on the case
    in the same batch: the manager's order-board Requeue (requeue_order) and the
    case workspace's scheduled_redelivery action (exceptions/workspace.py).
    """
    return [repo.require_order_status(order_id, "under-review")], [repo.set_order_status(order_id, "pending", now)]


CLOSE_ORDER_NOTE = "Order closed in dispatch."


def close_order_plan(order_id: int, now: str) -> tuple[list[Stmt], list[Stmt]]:
    """The dispatch half of resolving a held order's case without a redelivery
    (returned to sender, credited, reshipped, no action needed): the order goes
    from under review to completed, which means "closed" in dispatch (migration
    0005 allows the move). Returns (guards, writes) for the case write's batch."""
    return [repo.require_order_status(order_id, "under-review")], [repo.set_order_status(order_id, "completed", now)]


async def auto_assign_quietly(db: Database, swap: bool = False) -> None:
    """Auto-assign after a write that has already been saved. If it keeps colliding,
    the order simply waits as pending for the next event to pick it up: the
    caller's change happened, so it shouldn't be reported as a failure."""
    try:
        await auto_assign(db, swap=swap)
    except ConflictError:
        pass


async def requeue_order(db: Database, order_id: int, staff_id: int | None = None) -> dict:
    """Manager (order board): send an under-review order back to pending, then auto-assign
    with swaps, so the redelivery gets a driver now if one hasn't started their run.

    A failed delivery is held under review while its case decides what happens
    next. Requeueing is that decision, so it is logged on the order's open case
    as one scheduled_redelivery line (by `staff_id`), with one version bump, in
    the same batch. The case stays open until someone resolves it.
    """
    order = await _order(db, order_id)
    if order["status"] != "under-review":
        raise ConflictError(f"order is {order['status']}; only under-review orders can be returned to pending")
    case = await repo.open_case_for_order(db, order_id)
    now = now_iso()
    guards, writes = requeue_plan(order_id, now)
    if case:
        guards.append(repo.require_exception_version(case["id"], case["version"]))
        writes += [
            repo.update_case(case["id"], now),
            repo.add_case_action(case["id"], staff_id, "scheduled_redelivery", REDELIVERY_NOTE, now),
        ]
    await db.batch(guards + writes)
    await auto_assign(db, swap=True)
    return await repo.get_order(db, order_id)


# --- Where an order stands in dispatch ----------------------------------------------
#
# The case page explains what dispatch is doing with the case's order, so a
# redelivery that waits in the pending pool (every driver full or on a run)
# doesn't look stuck. Nothing here changes the assignment rules: it reads the
# same pending line and the same "free" rule auto-assign uses.

DISPATCH_STATES = {
    "pending": "pending",
    "assigned": "assigned",
    "out-for-delivery": "out_for_delivery",
    "under-review": "under_review",
    "completed": "completed",
}


def ordinal(n: int) -> str:
    """1st, 2nd, 3rd, 4th, 11th, 12th, 13th, 21st..."""
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def driver_counts(drivers: list[dict]) -> dict:
    """How many drivers there are, and how many are free, out on a run, or full
    (not on a run but holding max_orders orders)."""
    free = sum(1 for d in drivers if is_free(d))
    on_run = sum(1 for d in drivers if d["on_run"] or d["out_count"] > 0)
    return {"total": len(drivers), "free": free, "on_run": on_run, "full": len(drivers) - free - on_run}


def _drivers_word(n: int) -> str:
    return f"{n} driver" if n == 1 else f"{n} drivers"


def _busy_reason(counts: dict) -> str:
    """Why no driver is free, e.g. "all 4 drivers are full"."""
    total, on_run, full = counts["total"], counts["on_run"], counts["full"]
    if total == 1:
        return "the only driver is out on a run" if on_run else "the only driver is full"
    if full == 0:
        return f"all {total} drivers are out on a run"
    if on_run == 0:
        return f"all {total} drivers are full"
    return (f"{_drivers_word(on_run)} {'is' if on_run == 1 else 'are'} out on a run"
            f" and {full} {'is' if full == 1 else 'are'} full")


def dispatch_text(state: str, driver_name: str | None = None, carrier: str | None = None,
                  position: int | None = None, counts: dict | None = None,
                  delivered: bool = False, redelivery: bool = False,
                  made_room: str | None = None) -> tuple[str, str]:
    """(summary, message): a short phrase ("waiting for a free driver (1st in line)")
    for the note shown after scheduling a redelivery, and the sentence the case page shows.

    `made_room`: the tracking number of the order that went back to pending so this
    redelivery could take its driver's slot."""
    who = driver_name or "a driver"
    if state == "contract_carrier":
        name = carrier or "the contract carrier"
        return f"with the carrier ({name})", f"With the carrier ({name}); the fleet doesn't deliver it."
    if state == "assigned":
        if made_room:
            room = f"{made_room} went back to pending to make room"
            return f"assigned to {who}; {room}", f"Assigned to {who}; not out yet. {room} for this redelivery."
        return f"assigned to {who}", f"Assigned to {who}; not out yet."
    if state == "out_for_delivery":
        return f"out for delivery with {who}", f"Out for delivery with {who}."
    if state == "under_review":
        return ("held under review",
                "Held under review after a failed delivery. Schedule a redelivery to send it back to dispatch.")
    if state == "completed":
        if not delivered:
            return "closed", "Closed in dispatch without a delivery."
        return "delivered", f"Delivered by {carrier}." if carrier else "Delivered."
    # pending, on the fleet
    line = f" ({ordinal(position)} in line)" if position else ""
    counts = counts or {"total": 0, "free": 0, "on_run": 0, "full": 0}
    if counts["total"] == 0:
        return f"waiting for a driver{line}", f"Waiting in dispatch{line}: there are no drivers yet."
    if counts["free"]:
        free = counts["free"]
        return (f"waiting in dispatch{line}",
                f"Waiting in dispatch{line}. {free} of {_drivers_word(counts['total'])}"
                f" {'is' if free == 1 else 'are'} free, so the next auto-assign gives it out;"
                " a manager can also assign it now.")
    first = "Redeliveries go first: it" if redelivery else "It"
    return (f"waiting for a free driver{line}",
            f"Waiting for a free driver: {_busy_reason(counts)}. {first} goes to the next driver who finishes"
            f" a run{line}.")


def made_room_for(last_event: dict | None, driver_name: str | None) -> str | None:
    """The tracking number of the order that gave up its slot, when the order's newest
    event is the swap that gave it to `driver_name` (see swap_notes)."""
    if not last_event or last_event["event_type"] != "redelivery_prioritized" or not driver_name:
        return None
    prefix = f"Assigned to {driver_name}; "
    note = last_event.get("note") or ""
    if not note.startswith(prefix):
        return None  # given to someone else since (a manager moved it)
    return note[len(prefix):].split(" ", 1)[0] or None


async def order_dispatch(db: Database, order_id: int, status: str, carrier_kind: str | None,
                         carrier_name: str | None, driver: dict | None, delivered_at: str | None,
                         last_event: dict | None = None) -> dict:
    """Where the order stands in dispatch, with a sentence for the case page.

    A pending fleet order also gets its place in the pending line (1 = the next
    order a free driver gets: repo.pending_orders, the line auto-assign uses) and
    the drivers' load: two reads. Every other state uses what the caller already
    has, including the order's newest event (`last_event`), which tells whether a
    redelivery took another order's slot. Contract-carrier orders are never offered
    to the fleet (repo.FLEET_ORDER).
    """
    contract = carrier_kind == "contract"
    state = "contract_carrier" if contract and status != "completed" else DISPATCH_STATES[status]
    position = counts = None
    redelivery = False
    if state == "pending":
        line = await repo.pending_orders(db)
        mine = next((i for i, o in enumerate(line) if o["id"] == order_id), None)
        if mine is not None:
            position, redelivery = mine + 1, bool(line[mine]["is_redelivery"])
        counts = driver_counts(await repo.drivers_with_load(db))
    shown_driver = driver if state in ("assigned", "out_for_delivery") else None
    driver_name = shown_driver["name"] if shown_driver else None
    summary, message = dispatch_text(
        state,
        driver_name=driver_name,
        carrier=carrier_name if contract else None,
        position=position,
        counts=counts,
        delivered=bool(delivered_at),
        redelivery=redelivery,
        made_room=made_room_for(last_event, driver_name) if state == "assigned" else None,
    )
    return {
        "state": state,
        "driver": shown_driver,
        "carrier": carrier_name if contract else None,
        "position": position,
        "drivers": counts,
        "summary": summary,
        "message": message,
    }


async def start_delivery(db: Database, driver_id: int) -> list[dict]:
    """Driver: take every assigned order out for delivery. Returns the open deliveries."""
    driver = await _driver(db, driver_id)
    if driver["out_count"] > 0 or driver["on_run"]:
        raise ConflictError("driver is already out on a delivery")
    waiting = await repo.driver_assigned_orders(db, driver_id)
    if not waiting:
        raise ConflictError("driver has no assigned orders to deliver")

    now = now_iso()
    stmts = [repo.require_driver_not_on_run(driver_id), repo.set_driver_on_run(driver_id, True)]
    for row in waiting:
        stmts.append(repo.start_delivery(row["assigned_order_id"], row["order_id"], driver_id, now))
        stmts.append(repo.set_order_status(row["order_id"], "out-for-delivery", now))
        stmts.append(repo.insert_event(row["order_id"], "driver_app", "out_for_delivery", now))
    await db.batch(stmts)
    return await repo.open_deliveries(db, driver_id)


async def report_result(
    db: Database,
    driver_id: int,
    delivery_id: int,
    success: bool,
    reason: str | None = None,
    reason_code: str | None = None,
) -> dict:
    """Driver: report one delivery.

    Delivered: the order is completed, and an open case on it logs the delivery
    (with how late it was) for a dispatcher to resolve.

    Not delivered: `reason_code` (one of DRIVER_REASONS) is required and
    `reason` is the driver's own words. The order goes under review (held for its
    case), and the order's case is opened, or the open one updated, in the same
    batch as the delivery result and the shipment event. If that case changed
    under us (someone else just opened or edited it), we read again and retry.

    Reporting the last order does not free the driver: they stay on their run
    until they press Finish delivery (finish_delivery), so no new orders arrive yet.
    """
    if not success and reason_code not in DRIVER_REASON_LABELS:
        raise ValueError("Not delivered needs a reason_code")
    reason = (reason or "").strip() or None
    if success:
        reason, reason_code = None, None

    for attempt in range(REPORT_ATTEMPTS):
        delivery = await repo.get_delivery(db, delivery_id)
        if delivery is None or delivery["driver_id"] != driver_id:
            raise NotFoundError(f"delivery {delivery_id} not found")  # same answer for someone else's delivery
        if delivery["finished_at"] is not None:
            raise ConflictError("this delivery was already reported")
        order = await _order(db, delivery["order_id"])
        case = await repo.open_case_for_order(db, order["id"])

        moment = datetime.now(timezone.utc).replace(microsecond=0)
        now = to_iso(moment)
        if success:
            case_guards, case_writes = cases.delivered(order, case, moment)
            event = repo.insert_event(order["id"], "driver_app", "delivered", now)
        else:
            case_guards, case_writes = cases.failed_delivery(order["id"], case, reason_code, reason, now)
            event = repo.insert_event(order["id"], "driver_app", "not_delivered", now,
                                      reason or DRIVER_REASON_LABELS[reason_code])
        try:
            await db.batch(
                [repo.require_open_delivery(delivery_id), *case_guards]
                + [
                    repo.finish_delivery(delivery_id, "success" if success else "failed", reason, now, reason_code),
                    repo.end_assignment_by_id(delivery["assigned_order_id"]),
                    repo.set_order_status(order["id"], "completed" if success else "under-review", now),
                    event,
                    *case_writes,
                ]
            )
            break
        except DatabaseConflict:
            if attempt == REPORT_ATTEMPTS - 1:
                raise
    return await repo.get_order(db, delivery["order_id"])


async def finish_delivery(db: Database, driver_id: int) -> None:
    """Driver: end the run. They are free now, so auto-assign tops them back up."""
    driver = await _driver(db, driver_id)
    if not driver["on_run"]:
        raise ConflictError("no delivery to finish")
    if driver["out_count"] > 0:
        raise ConflictError("report every order first")
    await db.batch(
        [
            repo.require_driver_on_run(driver_id),
            repo.require_driver_no_open_orders(driver_id),
            repo.set_driver_on_run(driver_id, False),
        ]
    )
    await auto_assign(db)


# --- Demo data ------------------------------------------------------------------

# How long after it arrives each live demo order is due, by customer segment.
DEMO_PROMISE_HOURS = {"key_account": 4, "business": 6, "occasional": 26}


def demo_orders(now: datetime) -> list[dict]:
    """The 20 live demo orders as rows, arriving over the last three hours, oldest first."""
    first_arrival = now - timedelta(hours=3)
    routes = {r["code"]: r for r in seed_data.ROUTES}
    customers = {c["id"]: c for c in seed_data.CUSTOMERS}
    orders = []
    for demo in DEMO_ORDERS:
        created = first_arrival + timedelta(minutes=demo["minutes_after_first"])
        route = routes[demo["route"]]
        promised = created + timedelta(hours=DEMO_PROMISE_HOURS[customers[demo["customer_id"]]["segment"]])
        orders.append({**demo, "created_at": to_iso(created), "route_id": route["id"], "state": route["state"],
                       "promised_by": to_iso(promised)})
    return orders


def demo_order_stmts(now: datetime | None = None) -> list[Stmt]:
    """Insert statements for the 20 live demo orders, arriving over the last three hours, oldest first."""
    stmts = []
    for order in demo_orders(now or datetime.now(timezone.utc)):
        stmts.append(repo.insert_order(order, order["created_at"]))
        stmts.append(repo.insert_event_for_tracking(order["tracking_number"], "store", "order_placed", order["created_at"]))
    return stmts


def demo_route_drivers(now: datetime, drivers: list[dict]) -> dict[int, int]:
    """Which driver runs each fleet route in the demo: route id -> driver id.

    The seeded failed deliveries (seed_history) go to the driver who runs the order's
    route, so a redelivery scheduled on the demo data swaps back onto that route. The
    run is the one auto-assign makes for the live demo orders right after the seed:
    every driver free and empty, the demo orders the only pending fleet orders, in
    line (repo.PENDING_LINE). A fleet route that plan gives nobody goes to the driver
    with the lowest id. No drivers: no routes, and the seed has no failed deliveries.
    """
    if not drivers:
        return {}
    orders = demo_orders(now)
    line = sorted(range(len(orders)), key=lambda i: (orders[i]["promised_by"], orders[i]["created_at"], i))
    pending = [{"id": i, "route_id": orders[i]["route_id"], "is_redelivery": 0} for i in line]
    empty = [{"id": d["id"], "on_run": 0, "out_count": 0, "assigned_count": 0, "max_orders": d["max_orders"]}
             for d in drivers]
    runs: dict[int, int] = {}
    for index, driver_id in plan_auto_assignments(pending, empty):
        runs.setdefault(orders[index]["route_id"], driver_id)
    first = min(d["id"] for d in drivers)
    return {route["id"]: runs.get(route["id"], first) for route in seed_data.ROUTES
            if route["code"] in seed_data.FLEET_ROUTE_CODES}


async def demo_staff_ids(db: Database) -> dict[str, int]:
    """Database ids for the people in seed_data.STAFF: the first manager, and the rest by email."""
    staff = await repo.list_staff(db)
    by_email = {row["email"].lower(): row["id"] for row in staff}
    manager = next(row["id"] for row in staff if row["role"] == "manager")
    return {
        member["key"]: manager if member["role"] == "manager" else by_email[member["email"].lower()]
        for member in seed_data.STAFF
    }


async def seed_data_stmts(db: Database, now: datetime | None = None) -> list[Stmt]:
    """Everything the demo starts with except people, for a database with no orders:
    customers, carriers and routes (kept if already there), 30 days of history with
    its cases, the cases open right now (with the drivers' delivery attempts behind
    them), and the 20 live demo orders."""
    now = now or datetime.now(timezone.utc)
    route_drivers = demo_route_drivers(now, await repo.drivers_with_load(db))
    rows = seed_history.build(now, await demo_staff_ids(db), {d["tracking_number"] for d in DEMO_ORDERS},
                              route_drivers)
    return (
        seed_history.insert_stmts(seed_history.reference_rows(), or_ignore=True)
        + seed_history.insert_stmts(rows)
        + demo_order_stmts(now)
    )


async def reset_demo_orders(db: Database) -> dict:
    """Manager: throw away every order, case and event and start again with the demo data.

    People are kept, so nobody is signed out; demo staff that are missing are added
    with the manager's password. One batch for the data, then auto-assign, which gives
    the live demo orders 12 assigned and 8 pending with four free drivers.
    """
    await db.batch(
        [repo.ensure_staff(m["name"], m["email"], m["phone"], m["role"]) for m in seed_data.STAFF if m["role"] != "manager"]
    )
    await db.batch(repo.delete_all_orders() + await seed_data_stmts(db))
    await auto_assign(db)
    counts = await repo.count_orders_by_status(db)
    return {"orders": sum(counts.values()), "counts": counts}


async def clear_all_orders(db: Database) -> dict:
    """Manager: delete every order, case and event, leaving none, so a demo can start from zero.

    People, customers, carriers and routes are kept. One batch; nothing to auto-assign afterwards.
    """
    await db.batch(repo.delete_all_orders())
    return {"orders": 0, "counts": await repo.count_orders_by_status(db)}
