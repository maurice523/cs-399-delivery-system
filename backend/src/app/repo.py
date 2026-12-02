"""Every SQL statement the app uses, as named functions.

Reads take a Database and return plain dicts. Writes return Stmt objects
(nothing runs yet) so services can combine several into one atomic batch.
"""

from app.db import Database, Stmt
from app.exceptions.constants import STAFF_ROLES

# A driver's load: orders waiting for them (assigned) and orders on the road.
DRIVER_COLUMNS = """
    d.id, d.name, d.email, d.phone, d.vehicle, d.license_plate, d.max_orders, d.on_run,
    (SELECT COUNT(*) FROM assigned_orders a JOIN orders o ON o.id = a.order_id
      WHERE a.driver_id = d.id AND a.is_active = 1 AND o.status = 'assigned') AS assigned_count,
    (SELECT COUNT(*) FROM assigned_orders a JOIN orders o ON o.id = a.order_id
      WHERE a.driver_id = d.id AND a.is_active = 1 AND o.status = 'out-for-delivery') AS out_count
"""


# --- Reads -------------------------------------------------------------------


# Orders our own drivers carry: no route yet (straight from the store), or a
# route run by the company fleet. Orders on a contract carrier's route are
# carried by that carrier, so auto-assign and the order board leave them out.
FLEET_ORDER = (
    "(o.route_id IS NULL OR o.route_id IN"
    " (SELECT r.id FROM routes r JOIN carriers c ON c.id = r.carrier_id WHERE c.kind = 'company'))"
)

# The order board shows finished orders for this long, then leaves them to the history.
BOARD_COMPLETED_HOURS = 24


async def pending_orders(db: Database) -> list[dict]:
    return await db.all(f"SELECT o.* FROM orders o WHERE o.status = 'pending' AND {FLEET_ORDER} ORDER BY o.created_at, o.id")


async def list_orders(db: Database, status: str | None = None) -> list[dict]:
    if status is None:
        return await db.all("SELECT * FROM orders ORDER BY created_at, id")
    return await db.all("SELECT * FROM orders WHERE status = ? ORDER BY created_at, id", (status,))


# An order with the driver holding it and its last delivery attempt.
ORDER_DETAIL_SQL = (
    "SELECT o.*,"
    " ad.id AS driver_id, ad.name AS driver_name,"
    " ld.finished_at AS last_attempt_at, ld.outcome AS last_outcome,"
    " ld.failure_reason AS last_failure_reason,"
    " ldr.id AS last_attempt_driver_id, ldr.name AS last_attempt_driver_name"
    " FROM orders o"
    " LEFT JOIN assigned_orders a ON a.order_id = o.id AND a.is_active = 1"
    " LEFT JOIN drivers ad ON ad.id = a.driver_id"
    " LEFT JOIN deliveries ld ON ld.id = (SELECT MAX(id) FROM deliveries WHERE order_id = o.id)"
    " LEFT JOIN drivers ldr ON ldr.id = ld.driver_id"
)


async def list_orders_detailed(db: Database, status: str | None = None, completed_since: str = "") -> list[dict]:
    """The order board: fleet orders, with drivers and last attempts.

    Completed orders are left out unless they were updated at or after `completed_since`.
    """
    sql = ORDER_DETAIL_SQL + f" WHERE {FLEET_ORDER} AND (o.status != 'completed' OR o.updated_at >= ?)"
    params: tuple = (completed_since,)
    if status is not None:
        sql += " AND o.status = ?"
        params += (status,)
    return await db.all(sql + " ORDER BY o.created_at, o.id", params)


async def get_order_detailed(db: Database, order_id: int) -> dict | None:
    return await db.first(ORDER_DETAIL_SQL + " WHERE o.id = ?", (order_id,))


async def driver_orders(db: Database, driver_id: int, status: str) -> list[dict]:
    """A driver's own orders in one status; out-for-delivery ones carry their delivery id."""
    return await db.all(
        "SELECT o.*, dl.id AS delivery_id, dl.started_at"
        " FROM assigned_orders a JOIN orders o ON o.id = a.order_id"
        " LEFT JOIN deliveries dl ON dl.assigned_order_id = a.id AND dl.finished_at IS NULL"
        " WHERE a.driver_id = ? AND a.is_active = 1 AND o.status = ?"
        " ORDER BY a.assigned_at, a.id",
        (driver_id, status),
    )


async def driver_history(db: Database, driver_id: int, limit: int = 10) -> list[dict]:
    return await db.all(
        "SELECT dl.id AS delivery_id, dl.outcome, dl.failure_reason, dl.finished_at,"
        " o.id, o.tracking_number, o.customer_name, o.address, o.city, o.package_description"
        " FROM deliveries dl JOIN orders o ON o.id = dl.order_id"
        " WHERE dl.driver_id = ? AND dl.finished_at IS NOT NULL"
        " ORDER BY dl.finished_at DESC, dl.id DESC LIMIT ?",
        (driver_id, limit),
    )


async def count_orders_by_status(db: Database) -> dict[str, int]:
    rows = await db.all("SELECT status, COUNT(*) AS n FROM orders GROUP BY status")
    return {row["status"]: row["n"] for row in rows}


async def drivers_with_load(db: Database) -> list[dict]:
    return await db.all(f"SELECT {DRIVER_COLUMNS} FROM drivers d ORDER BY d.id")


async def manager_count(db: Database) -> int:
    return (await db.first("SELECT COUNT(*) AS n FROM staff WHERE role = 'manager'"))["n"]


async def list_staff(db: Database) -> list[dict]:
    return await db.all("SELECT id, name, email, phone, role FROM staff ORDER BY id")


async def staff_by_role(db: Database) -> dict[str, int]:
    rows = await db.all("SELECT role, COUNT(*) AS n FROM staff GROUP BY role")
    return {row["role"]: row["n"] for row in rows}


async def get_user(db: Database, role: str, user_id: int) -> dict | None:
    """The staff member or driver with this id and role, as a dict with `role`. None if unknown.

    A staff member whose role has changed since they signed in is not found, so
    their session ends.
    """
    if role in STAFF_ROLES:
        return await db.first("SELECT id, name, email, role FROM staff WHERE id = ? AND role = ?", (user_id, role))
    if role == "driver":
        row = await db.first("SELECT id, name, email FROM drivers WHERE id = ?", (user_id,))
        return {**row, "role": "driver"} if row else None
    return None


async def find_user_by_email(db: Database, email: str) -> dict | None:
    """The staff member or driver with this email, with a `role` key."""
    user = await db.first(
        "SELECT id, name, email, password_hash, role FROM staff WHERE lower(email) = lower(?)",
        (email,),
    )
    return user or await db.first(
        "SELECT id, name, email, password_hash, 'driver' AS role FROM drivers WHERE lower(email) = lower(?)",
        (email,),
    )


async def get_order(db: Database, order_id: int) -> dict | None:
    return await db.first("SELECT * FROM orders WHERE id = ?", (order_id,))


async def get_driver_with_load(db: Database, driver_id: int) -> dict | None:
    return await db.first(f"SELECT {DRIVER_COLUMNS} FROM drivers d WHERE d.id = ?", (driver_id,))


async def active_assignment(db: Database, order_id: int) -> dict | None:
    return await db.first("SELECT * FROM assigned_orders WHERE order_id = ? AND is_active = 1", (order_id,))


async def driver_assigned_orders(db: Database, driver_id: int) -> list[dict]:
    """A driver's orders still waiting to start, in the order they were given."""
    return await db.all(
        "SELECT o.id AS order_id, a.id AS assigned_order_id"
        " FROM assigned_orders a JOIN orders o ON o.id = a.order_id"
        " WHERE a.driver_id = ? AND a.is_active = 1 AND o.status = 'assigned'"
        " ORDER BY a.assigned_at, a.id",
        (driver_id,),
    )


async def get_delivery(db: Database, delivery_id: int) -> dict | None:
    return await db.first("SELECT * FROM deliveries WHERE id = ?", (delivery_id,))


async def open_deliveries(db: Database, driver_id: int) -> list[dict]:
    return await db.all(
        "SELECT * FROM deliveries WHERE driver_id = ? AND finished_at IS NULL ORDER BY id",
        (driver_id,),
    )


# --- Writes ------------------------------------------------------------------


def insert_staff(name: str, email: str, phone: str, role: str, password_hash: str | None) -> Stmt:
    return Stmt(
        "INSERT INTO staff (name, email, phone, role, password_hash) VALUES (?, ?, ?, ?, ?)",
        (name, email, phone, role, password_hash),
    )


def insert_manager(name: str, email: str, phone: str, password_hash: str | None) -> Stmt:
    return insert_staff(name, email, phone, "manager", password_hash)


def ensure_staff(name: str, email: str, phone: str, role: str) -> Stmt:
    """Add a staff member unless the email is taken. They get the first manager's
    password hash, so the demo accounts keep sharing one password."""
    return Stmt(
        "INSERT OR IGNORE INTO staff (name, email, phone, role, password_hash)"
        " SELECT ?, ?, ?, ?, (SELECT password_hash FROM staff WHERE role = 'manager' ORDER BY id LIMIT 1)",
        (name, email, phone, role),
    )


def insert_driver(
    name: str,
    email: str,
    phone: str,
    vehicle: str,
    license_plate: str,
    max_orders: int,
    password_hash: str | None,
) -> Stmt:
    return Stmt(
        "INSERT INTO drivers (name, email, phone, vehicle, license_plate, max_orders, password_hash)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (name, email, phone, vehicle, license_plate, max_orders, password_hash),
    )


def insert_order(order: dict, now: str) -> Stmt:
    """`order` holds the customer fields plus tracking_number; status starts pending."""
    return Stmt(
        "INSERT INTO orders (tracking_number, customer_name, customer_phone, address, city,"
        " package_description, weight_kg, status, created_at, updated_at,"
        " customer_id, route_id, state, promised_by)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?)",
        (
            order["tracking_number"],
            order["customer_name"],
            order["customer_phone"],
            order["address"],
            order["city"],
            order["package_description"],
            order["weight_kg"],
            order.get("created_at", now),
            order.get("created_at", now),
            order.get("customer_id"),
            order.get("route_id"),
            order.get("state"),
            order.get("promised_by"),
        ),
    )


def auto_assign(order_id: int, driver_id: int, now: str) -> list[Stmt]:
    """Give a pending order to a driver, only if the driver is still free.

    The INSERT adds nothing when the driver is full or out on a delivery; the
    status UPDATE then trips trg_orders_assigned_needs_assignment and the whole
    batch rolls back, so a stale plan can never over-fill a driver.
    """
    return [
        Stmt(
            "INSERT INTO assigned_orders (order_id, driver_id, assigned_at, assigned_by, is_active)"
            f" SELECT ?, id, ?, 'auto', 1 FROM (SELECT {DRIVER_COLUMNS} FROM drivers d WHERE d.id = ?)"
            " WHERE on_run = 0 AND out_count = 0 AND assigned_count < max_orders",
            (order_id, now, driver_id),
        ),
        Stmt(
            "UPDATE orders SET status = 'assigned', updated_at = ? WHERE id = ?",
            (now, order_id),
        ),
    ]


# Guards: put these first in a batch. If the condition is false when the batch
# runs, the whole batch rolls back and raises ConflictError.


def require(condition_sql: str, params: tuple = ()) -> Stmt:
    return Stmt(f"INSERT INTO guard (ok) SELECT 0 WHERE NOT ({condition_sql})", params)


def require_exception_version(exception_id: int, version: int) -> Stmt:
    """Optimistic locking: the case is still at the version the user loaded.

    Every write to a case puts this first and sets `version = version + 1`, so of
    two people saving the same version, the second one's batch rolls back.
    """
    return require("EXISTS (SELECT 1 FROM exceptions WHERE id = ? AND version = ?)", (exception_id, version))


def require_order_status(order_id: int, status: str) -> Stmt:
    return require("EXISTS (SELECT 1 FROM orders WHERE id = ? AND status = ?)", (order_id, status))


def require_assigned_to(order_id: int, driver_id: int) -> Stmt:
    return require(
        "EXISTS (SELECT 1 FROM assigned_orders WHERE order_id = ? AND driver_id = ? AND is_active = 1)",
        (order_id, driver_id),
    )


def require_driver_free(driver_id: int) -> Stmt:
    return require(
        f"EXISTS (SELECT 1 FROM (SELECT {DRIVER_COLUMNS} FROM drivers d WHERE d.id = ?)"
        " WHERE on_run = 0 AND out_count = 0 AND assigned_count < max_orders)",
        (driver_id,),
    )


def require_driver_not_on_run(driver_id: int) -> Stmt:
    return require("EXISTS (SELECT 1 FROM drivers WHERE id = ? AND on_run = 0)", (driver_id,))


def require_driver_on_run(driver_id: int) -> Stmt:
    return require("EXISTS (SELECT 1 FROM drivers WHERE id = ? AND on_run = 1)", (driver_id,))


def require_driver_no_open_orders(driver_id: int) -> Stmt:
    return require(
        "NOT EXISTS (SELECT 1 FROM assigned_orders a JOIN orders o ON o.id = a.order_id"
        " WHERE a.driver_id = ? AND a.is_active = 1 AND o.status = 'out-for-delivery')",
        (driver_id,),
    )


def set_driver_on_run(driver_id: int, on_run: bool) -> Stmt:
    return Stmt("UPDATE drivers SET on_run = ? WHERE id = ?", (1 if on_run else 0, driver_id))


def require_open_delivery(delivery_id: int) -> Stmt:
    return require(
        "EXISTS (SELECT 1 FROM deliveries WHERE id = ? AND finished_at IS NULL)", (delivery_id,)
    )


def set_order_status(order_id: int, status: str, now: str) -> Stmt:
    """The database triggers decide whether this move is allowed."""
    return Stmt("UPDATE orders SET status = ?, updated_at = ? WHERE id = ?", (status, now, order_id))


def touch_order(order_id: int, now: str) -> Stmt:
    return Stmt("UPDATE orders SET updated_at = ? WHERE id = ?", (now, order_id))


def add_assignment(order_id: int, driver_id: int, assigned_by: str, now: str) -> Stmt:
    return Stmt(
        "INSERT INTO assigned_orders (order_id, driver_id, assigned_at, assigned_by, is_active)"
        " VALUES (?, ?, ?, ?, 1)",
        (order_id, driver_id, now, assigned_by),
    )


def end_assignment(order_id: int) -> Stmt:
    return Stmt("UPDATE assigned_orders SET is_active = 0 WHERE order_id = ? AND is_active = 1", (order_id,))


def end_assignment_by_id(assigned_order_id: int) -> Stmt:
    return Stmt("UPDATE assigned_orders SET is_active = 0 WHERE id = ?", (assigned_order_id,))


def start_delivery(assigned_order_id: int, order_id: int, driver_id: int, now: str) -> Stmt:
    return Stmt(
        "INSERT INTO deliveries (assigned_order_id, order_id, driver_id, started_at) VALUES (?, ?, ?, ?)",
        (assigned_order_id, order_id, driver_id, now),
    )


def finish_delivery(delivery_id: int, outcome: str, failure_reason: str | None, now: str) -> Stmt:
    return Stmt(
        "UPDATE deliveries SET finished_at = ?, outcome = ?, failure_reason = ? WHERE id = ?",
        (now, outcome, failure_reason, delivery_id),
    )


# Everything that hangs off an order, children first so foreign keys stay valid.
ORDER_TABLES = (
    "customer_messages",
    "exception_actions",
    "tickets",
    "exceptions",
    "shipment_events",
    "import_batches",
    "deliveries",
    "assigned_orders",
    "orders",
)


def delete_all_orders() -> list[Stmt]:
    """Every order, case and event. People, customers, carriers and routes stay."""
    return [Stmt(f"DELETE FROM {table}") for table in ORDER_TABLES] + [Stmt("UPDATE drivers SET on_run = 0")]


def delete_everything() -> list[Stmt]:
    return [
        Stmt(f"DELETE FROM {table}")
        for table in ORDER_TABLES + ("routes", "carriers", "customers", "drivers", "staff")
    ]
