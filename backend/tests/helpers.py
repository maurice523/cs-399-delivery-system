from app.demo_orders import DEMO_ORDERS
from tests.sync import repo, services, sync_db

DEMO_TRACKING = tuple(d["tracking_number"] for d in DEMO_ORDERS)

# The seed also holds 30 days of history and the cases open right now (seed_history.py).
# Dispatch tests look only at the live orders: the 20 demo orders and anything created
# after the first of them (every order, on a database without the demo orders).
_LIVE = (
    "created_at >= COALESCE((SELECT MIN(created_at) FROM orders WHERE tracking_number IN ({})), '')"
).format(", ".join("?" * len(DEMO_TRACKING)))


def live_orders(db, status: str | None = None) -> list[dict]:
    sql, params = f"SELECT * FROM orders WHERE {_LIVE}", DEMO_TRACKING
    if status is not None:
        sql, params = sql + " AND status = ?", params + (status,)
    return sync_db(db).all(sql + " ORDER BY created_at, id", params)


def live_counts(db) -> dict[str, int]:
    rows = sync_db(db).all(f"SELECT status, COUNT(*) AS n FROM orders WHERE {_LIVE} GROUP BY status", DEMO_TRACKING)
    return {row["status"]: row["n"] for row in rows}


def order_fields(**overrides) -> dict:
    """A store order in Newark (NJ-7, a fleet route)."""
    return {
        "customer_name": "Test Customer",
        "customer_phone": "+1 555-0100",
        "address": "1 Main St",
        "city": "Newark",
        "package_description": "Books",
        "weight_kg": 1.5,
        **overrides,
    }


def driver_of(db, order_id: int) -> int:
    return repo.active_assignment(db, order_id)["driver_id"]


def order_in_state(db, state: str) -> dict:
    """A fresh order in the given status, on a database with free drivers.

    It is created on driver 1 (the lowest id wins a tie) and then moved on.
    """
    order = services.create_order(db, order_fields())
    assert order["status"] == "assigned"
    driver_id = driver_of(db, order["id"])
    if state == "assigned":
        return order
    if state == "pending":
        return services.unassign_order(db, order["id"])
    delivery = services.start_delivery(db, driver_id)[0]
    if state == "out-for-delivery":
        return repo.get_order(db, order["id"])
    if state in ("completed", "under-review"):
        return services.report_result(db, driver_id, delivery["id"], success=(state == "completed"),
                                     reason="x", reason_code=None if state == "completed" else "nobody_home")
    raise ValueError(state)
