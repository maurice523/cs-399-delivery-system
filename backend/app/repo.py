"""Every SQL statement the app uses, as named functions.

Reads take a Database and return plain dicts. Writes return Stmt objects
(nothing runs yet) so services can combine several into one atomic batch.
"""

from app.db import Database, Stmt

# A driver's load: orders waiting for them (assigned) and orders on the road.
DRIVER_COLUMNS = """
    d.id, d.name, d.email, d.phone, d.vehicle, d.license_plate, d.max_orders,
    (SELECT COUNT(*) FROM assigned_orders a JOIN orders o ON o.id = a.order_id
      WHERE a.driver_id = d.id AND a.is_active = 1 AND o.status = 'assigned') AS assigned_count,
    (SELECT COUNT(*) FROM assigned_orders a JOIN orders o ON o.id = a.order_id
      WHERE a.driver_id = d.id AND a.is_active = 1 AND o.status = 'out-for-delivery') AS out_count
"""


# --- Reads -------------------------------------------------------------------


def pending_orders(db: Database) -> list[dict]:
    return db.all("SELECT * FROM orders WHERE status = 'pending' ORDER BY created_at, id")


def list_orders(db: Database, status: str | None = None) -> list[dict]:
    if status is None:
        return db.all("SELECT * FROM orders ORDER BY created_at, id")
    return db.all("SELECT * FROM orders WHERE status = ? ORDER BY created_at, id", (status,))


def count_orders_by_status(db: Database) -> dict[str, int]:
    rows = db.all("SELECT status, COUNT(*) AS n FROM orders GROUP BY status")
    return {row["status"]: row["n"] for row in rows}


def drivers_with_load(db: Database) -> list[dict]:
    return db.all(f"SELECT {DRIVER_COLUMNS} FROM drivers d ORDER BY d.id")


def manager_count(db: Database) -> int:
    return db.first("SELECT COUNT(*) AS n FROM managers")["n"]


def find_user_by_email(db: Database, email: str) -> dict | None:
    """The manager or driver with this email, with a `role` key added."""
    user = db.first(
        "SELECT id, name, email, password_hash, 'manager' AS role FROM managers WHERE email = ?",
        (email,),
    )
    return user or db.first(
        "SELECT id, name, email, password_hash, 'driver' AS role FROM drivers WHERE email = ?",
        (email,),
    )


# --- Writes ------------------------------------------------------------------


def insert_manager(name: str, email: str, phone: str, password_hash: str | None) -> Stmt:
    return Stmt(
        "INSERT INTO managers (name, email, phone, password_hash) VALUES (?, ?, ?, ?)",
        (name, email, phone, password_hash),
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
        " package_description, weight_kg, status, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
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
            " WHERE out_count = 0 AND assigned_count < max_orders",
            (order_id, now, driver_id),
        ),
        Stmt(
            "UPDATE orders SET status = 'assigned', updated_at = ? WHERE id = ?",
            (now, order_id),
        ),
    ]


def delete_everything() -> list[Stmt]:
    """Children first so foreign keys stay valid."""
    return [
        Stmt(f"DELETE FROM {table}")
        for table in ("deliveries", "assigned_orders", "orders", "drivers", "managers")
    ]
