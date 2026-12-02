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


def plan_auto_assignments(pending: list[dict], drivers: list[dict]) -> list[tuple[int, int]]:
    """Pair pending orders (oldest first) with free drivers.

    A driver is free when they are not on a run (Start delivery until Finish
    delivery) and hold fewer than max_orders assigned orders. Each order goes to the free driver with the
    fewest orders; ties go to the lowest driver id.
    """
    load = {
        d["id"]: d["assigned_count"]
        for d in drivers
        if not d["on_run"] and d["out_count"] == 0 and d["assigned_count"] < d["max_orders"]
    }
    capacity = {d["id"]: d["max_orders"] for d in drivers}
    pairs = []
    for order in pending:
        if not load:
            break
        driver_id = min(load, key=lambda i: (load[i], i))
        pairs.append((order["id"], driver_id))
        load[driver_id] += 1
        if load[driver_id] >= capacity[driver_id]:
            del load[driver_id]
    return pairs


async def auto_assign(db: Database) -> int:
    """Assign as many pending orders as free drivers can take. Returns how many."""
    for _ in range(AUTO_ASSIGN_ATTEMPTS):
        pairs = plan_auto_assignments(await repo.pending_orders(db), await repo.drivers_with_load(db))
        if not pairs:
            return 0
        now = now_iso()
        try:
            await db.batch([stmt for order_id, driver_id in pairs for stmt in repo.auto_assign(order_id, driver_id, now)])
            return len(pairs)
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


async def create_order(db: Database, fields: dict) -> dict:
    """Store a new pending order (the store's intake) and its order_placed event, then auto-assign.

    `fields` holds the six customer fields, plus an optional customer_id and
    promised_by (an aware datetime). Without a deadline the order is due at 5 PM
    Eastern on the next business day. Tracking number and status are ours.
    """
    now = datetime.now(timezone.utc)
    promised_by = fields.get("promised_by") or next_business_day_deadline(now)
    fields = {**fields, "promised_by": to_iso(promised_by)}
    for _ in range(TRACKING_ATTEMPTS):
        order = {**fields, "tracking_number": new_tracking_number()}
        try:
            result = (
                await db.batch(
                    [
                        repo.insert_order(order, to_iso(now)),
                        repo.insert_event_for_tracking(order["tracking_number"], "store", "order_placed", to_iso(now)),
                    ]
                )
            )[0]
            break
        except ConflictError as exc:
            if "orders.tracking_number" not in str(exc):
                raise
    else:
        raise ConflictError("could not create a unique tracking number; try again")
    await auto_assign(db)
    return await repo.get_order(db, result.last_row_id)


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
    (new order, driver finishing a run) picks it up as the oldest pending order.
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
    auto_assign after it commits.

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


async def auto_assign_quietly(db: Database) -> None:
    """Auto-assign after a write that has already been saved. If it keeps colliding,
    the order simply waits as pending for the next event to pick it up: the
    caller's change happened, so it shouldn't be reported as a failure."""
    try:
        await auto_assign(db)
    except ConflictError:
        pass


async def requeue_order(db: Database, order_id: int, staff_id: int | None = None) -> dict:
    """Manager (order board): send an under-review order back to pending, then auto-assign.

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
    await auto_assign(db)
    return await repo.get_order(db, order_id)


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


def demo_order_stmts(now: datetime | None = None) -> list[Stmt]:
    """Insert statements for the 20 live demo orders, arriving over the last three hours, oldest first."""
    now = now or datetime.now(timezone.utc)
    first_arrival = now - timedelta(hours=3)
    routes = {r["code"]: r for r in seed_data.ROUTES}
    customers = {c["id"]: c for c in seed_data.CUSTOMERS}
    stmts = []
    for demo in DEMO_ORDERS:
        created = first_arrival + timedelta(minutes=demo["minutes_after_first"])
        route = routes[demo["route"]]
        promised = created + timedelta(hours=DEMO_PROMISE_HOURS[customers[demo["customer_id"]]["segment"]])
        order = {**demo, "created_at": to_iso(created), "route_id": route["id"], "state": route["state"],
                 "promised_by": to_iso(promised)}
        stmts.append(repo.insert_order(order, order["created_at"]))
        stmts.append(repo.insert_event_for_tracking(order["tracking_number"], "store", "order_placed", order["created_at"]))
    return stmts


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
    its cases, the cases open right now, and the 20 live demo orders."""
    now = now or datetime.now(timezone.utc)
    rows = seed_history.build(now, await demo_staff_ids(db), {d["tracking_number"] for d in DEMO_ORDERS})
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
