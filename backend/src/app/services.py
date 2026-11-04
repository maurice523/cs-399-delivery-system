"""Business rules: order status changes and auto-assignment.

Every action follows read -> decide (plain Python) -> write (one db.batch).
If the batch hits a database rule because something changed in between,
nothing is saved and we either re-plan or report a conflict.
"""

import secrets
from datetime import datetime, timedelta, timezone

from app import repo
from app.db import ConflictError, Database, Stmt, now_iso, to_iso
from app.demo_orders import DEMO_ORDERS

TRACKING_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
AUTO_ASSIGN_ATTEMPTS = 3
TRACKING_ATTEMPTS = 5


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
    """Store a new pending order (the store's intake), then auto-assign.

    `fields` holds the six customer fields; tracking number and status are ours.
    """
    for _ in range(TRACKING_ATTEMPTS):
        order = {**fields, "tracking_number": new_tracking_number()}
        try:
            result = (await db.batch([repo.insert_order(order, now_iso())]))[0]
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


async def requeue_order(db: Database, order_id: int) -> dict:
    """Manager: send an under-review order back to pending, then auto-assign."""
    order = await _order(db, order_id)
    if order["status"] != "under-review":
        raise ConflictError(f"order is {order['status']}; only under-review orders can be returned to pending")
    await db.batch(
        [
            repo.require_order_status(order_id, "under-review"),
            repo.set_order_status(order_id, "pending", now_iso()),
        ]
    )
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
    await db.batch(stmts)
    return await repo.open_deliveries(db, driver_id)


async def report_result(db: Database, driver_id: int, delivery_id: int, success: bool, reason: str | None = None) -> dict:
    """Driver: report one delivery. Success completes the order; failure sends it to review.

    Reporting the last order does not free the driver: they stay on their run
    until they press Finish delivery (finish_delivery), so no new orders arrive yet.
    """
    delivery = await repo.get_delivery(db, delivery_id)
    if delivery is None or delivery["driver_id"] != driver_id:
        raise NotFoundError(f"delivery {delivery_id} not found")  # same answer for someone else's delivery
    if delivery["finished_at"] is not None:
        raise ConflictError("this delivery was already reported")

    now = now_iso()
    reason = (reason or "").strip() or None
    await db.batch(
        [
            repo.require_open_delivery(delivery_id),
            repo.finish_delivery(delivery_id, "success" if success else "failed", None if success else reason, now),
            repo.end_assignment_by_id(delivery["assigned_order_id"]),
            repo.set_order_status(delivery["order_id"], "completed" if success else "under-review", now),
        ]
    )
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


def demo_order_stmts() -> list[Stmt]:
    """Insert statements for the 20 demo orders, arriving over the last three hours, oldest first."""
    first_arrival = datetime.now(timezone.utc) - timedelta(hours=3)
    stmts = []
    for demo in DEMO_ORDERS:
        created_at = to_iso(first_arrival + timedelta(minutes=demo["minutes_after_first"]))
        stmts.append(repo.insert_order({**demo, "created_at": created_at}, created_at))
    return stmts


async def reset_demo_orders(db: Database) -> dict:
    """Manager: throw away every order and delivery and start again with the demo orders.

    Drivers and the manager are kept, so nobody is signed out. All in one batch, then
    auto-assign, which gives 12 assigned and 8 pending with four free drivers.
    """
    await db.batch(repo.delete_all_orders() + demo_order_stmts())
    await auto_assign(db)
    return {"orders": len(DEMO_ORDERS), "counts": await repo.count_orders_by_status(db)}


async def clear_all_orders(db: Database) -> dict:
    """Manager: delete every order and delivery, leaving none, so a demo can start from zero.

    Drivers and the manager are kept. One batch; nothing to auto-assign afterwards.
    """
    await db.batch(repo.delete_all_orders())
    return {"orders": 0, "counts": await repo.count_orders_by_status(db)}
