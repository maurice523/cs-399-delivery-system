"""Business rules: order status changes and auto-assignment.

Every action follows read -> decide (plain Python) -> write (one db.batch).
If the batch hits a database rule because something changed in between,
nothing is saved and we either re-plan or report a conflict.
"""

import secrets

from app import repo
from app.db import ConflictError, Database, now_iso

TRACKING_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
AUTO_ASSIGN_ATTEMPTS = 3


def new_tracking_number(rng=secrets.SystemRandom()) -> str:
    return "TRK-" + "".join(rng.choices(TRACKING_ALPHABET, k=6))


def plan_auto_assignments(pending: list[dict], drivers: list[dict]) -> list[tuple[int, int]]:
    """Pair pending orders (oldest first) with free drivers.

    A driver is free when they are not out on a delivery and hold fewer than
    max_orders assigned orders. Each order goes to the free driver with the
    fewest orders; ties go to the lowest driver id.
    """
    load = {
        d["id"]: d["assigned_count"]
        for d in drivers
        if d["out_count"] == 0 and d["assigned_count"] < d["max_orders"]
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


def auto_assign(db: Database) -> int:
    """Assign as many pending orders as free drivers can take. Returns how many."""
    for _ in range(AUTO_ASSIGN_ATTEMPTS):
        pairs = plan_auto_assignments(repo.pending_orders(db), repo.drivers_with_load(db))
        if not pairs:
            return 0
        now = now_iso()
        try:
            db.batch([stmt for order_id, driver_id in pairs for stmt in repo.auto_assign(order_id, driver_id, now)])
            return len(pairs)
        except ConflictError:
            continue  # someone changed orders or drivers since we read them; plan again
    raise ConflictError("auto-assign kept colliding with other changes; try again")
