"""Every SQL statement the app uses, as named functions.

Reads take a Database and return plain dicts. Writes return Stmt objects
(nothing runs yet) so services can combine several into one atomic batch.
"""

from app.db import Database, Stmt
from app.exceptions.constants import IN_TRANSIT, RULE_PAST_PROMISED_BY, STAFF_ROLES

# A driver's load: orders waiting for them (assigned) and orders on the road.
DRIVER_COLUMNS = """
    d.id, d.name, d.email, d.phone, d.vehicle, d.license_plate, d.max_orders, d.on_run,
    (SELECT COUNT(*) FROM assigned_orders a JOIN orders o ON o.id = a.order_id
      WHERE a.driver_id = d.id AND a.is_active = 1 AND o.status = 'assigned') AS assigned_count,
    (SELECT COUNT(*) FROM assigned_orders a JOIN orders o ON o.id = a.order_id
      WHERE a.driver_id = d.id AND a.is_active = 1 AND o.status = 'out-for-delivery') AS out_count
"""


# --- Reads -------------------------------------------------------------------


# Orders our own drivers carry: a route run by the company fleet, or no route
# (orders from before migration 0007 whose city we don't serve; every new order
# has one, from its city). Orders on a contract carrier's route are
# carried by that carrier, so auto-assign and the order board leave them out.
FLEET_ORDER = (
    "(o.route_id IS NULL OR o.route_id IN"
    " (SELECT r.id FROM routes r JOIN carriers c ON c.id = r.carrier_id WHERE c.kind = 'company'))"
)

# The order board shows finished orders for this long, then leaves them to the history.
BOARD_COMPLETED_HOURS = 24


# A redelivery: an order that has had a failed delivery attempt (a deliveries row
# with outcome 'failed'). Once its case schedules the redelivery it is back with
# dispatch, and it goes ahead of everything else.
REDELIVERY = "EXISTS (SELECT 1 FROM deliveries fd WHERE fd.order_id = o.id AND fd.outcome = 'failed')"

# The pending line: the order auto-assign hands out pending fleet orders in.
# Redeliveries first, then the earliest deadline (no deadline counts as latest),
# then the oldest order.
PENDING_LINE = f"{REDELIVERY} DESC, o.promised_by IS NULL, o.promised_by, o.created_at, o.id"


async def pending_orders(db: Database) -> list[dict]:
    """Pending fleet orders in line (PENDING_LINE), each with `is_redelivery` (0 or 1)."""
    return await db.all(
        f"SELECT o.*, {REDELIVERY} AS is_redelivery FROM orders o"
        f" WHERE o.status = 'pending' AND {FLEET_ORDER} ORDER BY {PENDING_LINE}"
    )


async def swap_candidates(db: Database) -> list[dict]:
    """Orders a waiting redelivery may take the slot of: assigned orders that are
    not redeliveries themselves, held by drivers who haven't started their run.
    Least urgent first: the latest deadline (none counts as latest), then the newest."""
    return await db.all(
        "SELECT o.id, o.tracking_number, o.promised_by, o.created_at, a.driver_id, d.name AS driver_name"
        " FROM orders o JOIN assigned_orders a ON a.order_id = o.id AND a.is_active = 1"
        " JOIN drivers d ON d.id = a.driver_id"
        f" WHERE o.status = 'assigned' AND d.on_run = 0 AND NOT {REDELIVERY}"
        " AND NOT EXISTS (SELECT 1 FROM assigned_orders x JOIN orders xo ON xo.id = x.order_id"
        "   WHERE x.driver_id = d.id AND x.is_active = 1 AND xo.status = 'out-for-delivery')"
        " ORDER BY o.promised_by IS NULL DESC, o.promised_by DESC, o.created_at DESC, o.id DESC"
    )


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
        "SELECT dl.id AS delivery_id, dl.outcome, dl.failure_reason, dl.reason_code, dl.finished_at,"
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


async def get_customer(db: Database, customer_id: int) -> dict | None:
    return await db.first("SELECT * FROM customers WHERE id = ?", (customer_id,))


# A phone number with its punctuation taken out (the intake allows digits, spaces, + - ( )).
PHONE_DIGITS_SQL = (
    "replace(replace(replace(replace(replace(replace({col}, ' ', ''), '-', ''), '(', ''), ')', ''), '+', ''), '.', '')"
)


def phone_keys(digits: str) -> tuple[str, str]:
    """The two stored spellings a US number may have, digits only: with and without the
    leading country code 1. `digits` is services.phone_digits' answer (no leading 1)."""
    return (digits, "1" + digits) if len(digits) == 10 else (digits, digits)


async def customer_by_phone(db: Database, digits: str) -> dict | None:
    """The oldest customer whose phone has these digits (see phone_keys)."""
    return await db.first(
        f"SELECT * FROM customers WHERE {PHONE_DIGITS_SQL.format(col='phone')} IN (?, ?) ORDER BY id LIMIT 1",
        phone_keys(digits),
    )


def insert_customer_unless_phone_known(name: str, phone: str, digits: str, segment: str = "occasional") -> Stmt:
    """A new customer for a store order, unless one with this phone exists by the time the
    batch runs (so two orders racing from the same new customer make one record)."""
    return Stmt(
        "INSERT INTO customers (name, phone, segment) SELECT ?, ?, ?"
        f" WHERE NOT EXISTS (SELECT 1 FROM customers WHERE {PHONE_DIGITS_SQL.format(col='phone')} IN (?, ?))",
        (name, phone, segment, *phone_keys(digits)),
    )


# --- Places ------------------------------------------------------------------------
#
# route_cities (migration 0007) lists every city we serve with its route's code.
# Joined to routes for the route id and state, and to carriers for who drives it.

_SERVED_CITY_SQL = (
    "SELECT rc.city, r.id AS route_id, r.code AS route_code, r.state,"
    " c.name AS carrier_name, c.kind AS carrier_kind"
    " FROM route_cities rc JOIN routes r ON r.code = rc.route_code JOIN carriers c ON c.id = r.carrier_id"
)


async def served_city(db: Database, city: str) -> dict | None:
    """The served city with this name (any case), with its route, state and carrier. None if we don't serve it."""
    return await db.first(_SERVED_CITY_SQL + " WHERE rc.city = ?", (city,))


async def served_cities(db: Database) -> list[dict]:
    """Every served city with its route, state and carrier, by state and then city."""
    return await db.all(_SERVED_CITY_SQL + " ORDER BY r.state, rc.city")


async def held_routes(db: Database) -> dict[int, set[int]]:
    """The routes each driver holds assigned (not yet started) orders on: driver id -> route ids."""
    rows = await db.all(
        "SELECT DISTINCT a.driver_id, o.route_id FROM assigned_orders a JOIN orders o ON o.id = a.order_id"
        " WHERE a.is_active = 1 AND o.status = 'assigned' AND o.route_id IS NOT NULL"
    )
    held: dict[int, set[int]] = {}
    for row in rows:
        held.setdefault(row["driver_id"], set()).add(row["route_id"])
    return held


async def list_customers(db: Database) -> list[dict]:
    """Every customer, key accounts first, then business, then occasional; by name within each."""
    return await db.all(
        "SELECT id, name, segment, phone FROM customers"
        " ORDER BY CASE segment WHEN 'key_account' THEN 0 WHEN 'business' THEN 1 ELSE 2 END, name, id"
    )


# --- Exceptions (cases) -------------------------------------------------------

_IN_TRANSIT_SQL = ", ".join(f"'{status}'" for status in IN_TRANSIT)

# No case on the order has been open since its deadline passed: none is open now,
# and none was resolved after the deadline. Once someone has handled the order
# since it went late, the delay rule leaves it alone.
_NOT_HANDLED_SINCE_DEADLINE = (
    "NOT EXISTS (SELECT 1 FROM exceptions e WHERE e.order_id = o.id"
    " AND (e.status != 'resolved' OR e.resolved_at >= o.promised_by))"
)


async def open_case_for_order(db: Database, order_id: int) -> dict | None:
    """The order's one open (not resolved) case, if it has one."""
    return await db.first("SELECT * FROM exceptions WHERE order_id = ? AND status != 'resolved'", (order_id,))


async def delay_candidates(db: Database, now: str) -> list[dict]:
    """Orders still on their way after their deadline that no case covers yet (see detect.past_promised_by)."""
    return await db.all(
        f"SELECT o.* FROM orders o WHERE o.status IN ({_IN_TRANSIT_SQL})"
        f" AND o.promised_by IS NOT NULL AND o.promised_by < ? AND {_NOT_HANDLED_SINCE_DEADLINE}"
        " ORDER BY o.promised_by, o.id",
        (now,),
    )


# A case with what the queue, the score and the recommendation need from its
# order, customer, route and owner, and from its own history:
#   delivered_at    when a completed order arrived: its last `delivered` event, or
#                   the order's last update for orders from before the event stream
#                   (no events at all). A completed order with events but no
#                   `delivered` one was closed without arriving (returned to
#                   sender, credited...): NULL.
#   waiting_since   when the case last went to waiting
#   logged_actions  every action type in its history, comma-separated
#   had_failed_delivery  1 if a driver ever reported the order Not delivered (REDELIVERY)
_CASE_COLUMNS = (
    "e.*,"
    f" {REDELIVERY} AS had_failed_delivery,"
    " o.tracking_number, o.status AS order_status, o.promised_by, o.city, o.state,"
    " o.customer_id, COALESCE(c.name, o.customer_name) AS customer_name, c.segment,"
    " COALESCE(c.phone, o.customer_phone) AS customer_phone,"
    " r.code AS route_code, ca.name AS carrier_name, ca.kind AS carrier_kind,"
    " s.name AS owner_name,"
    " CASE WHEN o.status = 'completed' THEN COALESCE("
    "   (SELECT MAX(se.occurred_at) FROM shipment_events se"
    "     WHERE se.order_id = o.id AND se.event_type = 'delivered'),"
    "   CASE WHEN NOT EXISTS (SELECT 1 FROM shipment_events ne WHERE ne.order_id = o.id) THEN o.updated_at END)"
    " END AS delivered_at,"
    " (SELECT MAX(wa.created_at) FROM exception_actions wa"
    "   WHERE wa.exception_id = e.id AND wa.to_status = 'waiting') AS waiting_since,"
    " (SELECT group_concat(DISTINCT la.action_type) FROM exception_actions la"
    "   WHERE la.exception_id = e.id) AS logged_actions"
)
_CASE_JOINS = (
    " FROM exceptions e"
    " JOIN orders o ON o.id = e.order_id"
    " LEFT JOIN customers c ON c.id = o.customer_id"
    " LEFT JOIN routes r ON r.id = o.route_id"
    " LEFT JOIN carriers ca ON ca.id = r.carrier_id"
    " LEFT JOIN staff s ON s.id = e.owner_id"
)


async def queue_cases(db: Database, resolved_since: str) -> list[dict]:
    """Every case not resolved, plus those resolved at or after `resolved_since` (see _CASE_COLUMNS)."""
    return await db.all(
        f"SELECT {_CASE_COLUMNS}{_CASE_JOINS}"
        " WHERE e.status != 'resolved' OR e.resolved_at >= ?"
        " ORDER BY e.detected_at, e.id",
        (resolved_since,),
    )


async def get_case(db: Database, exception_id: int) -> dict | None:
    """One case as the queue sees it, plus the order details the case page shows
    and the driver holding the order now (assigned or out for delivery)."""
    return await db.first(
        f"SELECT {_CASE_COLUMNS},"
        " o.address, o.package_description, o.weight_kg, o.created_at AS order_created_at,"
        " ad.id AS driver_id, ad.name AS driver_name"
        f"{_CASE_JOINS}"
        " LEFT JOIN assigned_orders a ON a.order_id = o.id AND a.is_active = 1"
        " LEFT JOIN drivers ad ON ad.id = a.driver_id"
        " WHERE e.id = ?",
        (exception_id,),
    )


async def get_case_row(db: Database, exception_id: int) -> dict | None:
    """Just the exceptions row: what a write checks against."""
    return await db.first("SELECT * FROM exceptions WHERE id = ?", (exception_id,))


# The driver behind a driver_app event: the delivery that started or finished at that moment.
_EVENT_DRIVER = (
    "(SELECT {col} FROM deliveries d JOIN drivers dr ON dr.id = d.driver_id"
    " WHERE se.source = 'driver_app' AND d.order_id = se.order_id"
    " AND (d.started_at = se.occurred_at OR d.finished_at = se.occurred_at) ORDER BY d.id DESC LIMIT 1)"
)


async def order_events(db: Database, order_id: int) -> list[dict]:
    """Everything that happened to the order, from every source, with the driver
    (driver_app events) and the file (imported events) it came from."""
    return await db.all(
        "SELECT se.*, b.filename AS imported_from,"
        f" {_EVENT_DRIVER.format(col='dr.id')} AS driver_id,"
        f" {_EVENT_DRIVER.format(col='dr.name')} AS driver_name"
        " FROM shipment_events se LEFT JOIN import_batches b ON b.id = se.imported_batch_id"
        " WHERE se.order_id = ? ORDER BY se.occurred_at, se.id",
        (order_id,),
    )


async def get_order_by_tracking(db: Database, tracking_number: str) -> dict | None:
    return await db.first("SELECT * FROM orders WHERE tracking_number = ?", (tracking_number,))


async def get_ticket(db: Database, ticket_id: int) -> dict | None:
    """A ticket with who logged it (or the file it came from)."""
    return await db.first(
        "SELECT t.*, s.name AS staff_name, s.role AS staff_role, b.filename AS imported_from"
        " FROM tickets t LEFT JOIN staff s ON s.id = t.staff_id"
        " LEFT JOIN import_batches b ON b.id = t.imported_batch_id WHERE t.id = ?",
        (ticket_id,),
    )


async def tickets_to_analyze(db: Database, exception_id: int) -> list[dict]:
    """The case's tickets the model hasn't scored yet (failed, or never sent)."""
    return await db.all(
        "SELECT id, customer_text FROM tickets WHERE exception_id = ? AND sentiment_status != 'analyzed'"
        " ORDER BY created_at, id",
        (exception_id,),
    )


async def ticket_sentiment_counts(db: Database, exception_id: int) -> dict[str, int]:
    rows = await db.all(
        "SELECT sentiment_status AS status, COUNT(*) AS n FROM tickets WHERE exception_id = ? GROUP BY sentiment_status",
        (exception_id,),
    )
    return {row["status"]: row["n"] for row in rows}


async def case_tickets(db: Database, exception_id: int) -> list[dict]:
    return await db.all(
        "SELECT t.*, s.name AS staff_name, s.role AS staff_role, b.filename AS imported_from"
        " FROM tickets t LEFT JOIN staff s ON s.id = t.staff_id"
        " LEFT JOIN import_batches b ON b.id = t.imported_batch_id"
        " WHERE t.exception_id = ? ORDER BY t.created_at, t.id",
        (exception_id,),
    )


async def case_actions(db: Database, exception_id: int) -> list[dict]:
    """The case history, with who wrote each line (staff_id NULL: the system)."""
    return await db.all(
        "SELECT a.*, s.name AS staff_name, s.role AS staff_role"
        " FROM exception_actions a LEFT JOIN staff s ON s.id = a.staff_id"
        " WHERE a.exception_id = ? ORDER BY a.created_at, a.id",
        (exception_id,),
    )


async def case_messages(db: Database, exception_id: int) -> list[dict]:
    return await db.all(
        "SELECT m.*, s.name AS staff_name, s.role AS staff_role"
        " FROM customer_messages m JOIN staff s ON s.id = m.staff_id"
        " WHERE m.exception_id = ? ORDER BY m.created_at, m.id",
        (exception_id,),
    )


async def last_case_action(db: Database, exception_id: int) -> dict | None:
    """The newest line of the case history: who changed the case last."""
    return await db.first(
        "SELECT a.*, s.name AS staff_name, s.role AS staff_role"
        " FROM exception_actions a LEFT JOIN staff s ON s.id = a.staff_id"
        " WHERE a.exception_id = ? ORDER BY a.id DESC LIMIT 1",
        (exception_id,),
    )


async def order_cases(db: Database, order_id: int) -> list[dict]:
    """Every case the order has had, oldest first."""
    return await db.all(
        "SELECT id, type, status, outcome, detected_at, resolved_at FROM exceptions"
        " WHERE order_id = ? ORDER BY detected_at, id",
        (order_id,),
    )


async def get_staff(db: Database, staff_id: int) -> dict | None:
    return await db.first("SELECT id, name, email, role FROM staff WHERE id = ?", (staff_id,))


async def staff_with_load(db: Database) -> list[dict]:
    """Every staff member and how many open cases they own."""
    return await db.all(
        "SELECT s.id, s.name, s.email, s.role,"
        " (SELECT COUNT(*) FROM exceptions e WHERE e.owner_id = s.id AND e.status != 'resolved') AS open_cases"
        " FROM staff s ORDER BY s.name, s.id"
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


def insert_order(order: dict, now: str, customer_phone_digits: str | None = None) -> Stmt:
    """`order` holds the customer fields plus tracking_number; status starts pending.

    `customer_phone_digits`: link the order to the customer with this phone, looked up
    when the batch runs (after insert_customer_unless_phone_known in the same batch),
    instead of order["customer_id"].
    """
    customer_sql, customer_params = "?", (order.get("customer_id"),)
    if customer_phone_digits is not None:
        customer_sql = (f"(SELECT id FROM customers WHERE {PHONE_DIGITS_SQL.format(col='phone')} IN (?, ?)"
                        " ORDER BY id LIMIT 1)")
        customer_params = phone_keys(customer_phone_digits)
    return Stmt(
        "INSERT INTO orders (tracking_number, customer_name, customer_phone, address, city,"
        " package_description, weight_kg, status, created_at, updated_at,"
        " customer_id, route_id, state, promised_by)"
        f" VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, {customer_sql}, ?, ?, ?)",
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
            *customer_params,
            order.get("route_id"),
            order.get("state"),
            order.get("promised_by"),
        ),
    )


def correct_address(order_id: int, address: str, city: str, route_id: int, state: str, now: str) -> Stmt:
    """A corrected delivery address: the street, the city, and the route and state that come
    with it. Put require_order_status first: only a pending or held order may move."""
    return Stmt(
        "UPDATE orders SET address = ?, city = ?, route_id = ?, state = ?, updated_at = ? WHERE id = ?",
        (address, city, route_id, state, now, order_id),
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


def swap_for_redelivery(order_id: int, bumped_id: int, driver_id: int, now: str,
                        order_note: str, bumped_note: str) -> tuple[list[Stmt], list[Stmt]]:
    """A waiting redelivery takes the slot of `bumped_id`, an order `driver_id` holds
    but hasn't started: (guards, writes). The bumped order goes back to pending and
    each order gets a `system` event saying why. The driver's count doesn't change,
    so max_orders still holds."""
    guards = [
        require_order_status(order_id, "pending"),
        require_order_status(bumped_id, "assigned"),
        require_assigned_to(bumped_id, driver_id),
        require_driver_not_on_run(driver_id),
        require_driver_no_open_orders(driver_id),
    ]
    writes = [
        end_assignment(bumped_id),
        set_order_status(bumped_id, "pending", now),
        insert_event(bumped_id, "system", "bumped_for_redelivery", now, bumped_note),
        add_assignment(order_id, driver_id, "auto", now),
        set_order_status(order_id, "assigned", now),
        insert_event(order_id, "system", "redelivery_prioritized", now, order_note),
    ]
    return guards, writes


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


def finish_delivery(
    delivery_id: int, outcome: str, failure_reason: str | None, now: str, reason_code: str | None = None
) -> Stmt:
    return Stmt(
        "UPDATE deliveries SET finished_at = ?, outcome = ?, failure_reason = ?, reason_code = ? WHERE id = ?",
        (now, outcome, failure_reason, reason_code, delivery_id),
    )


# --- Event stream and case writes ------------------------------------------------


def insert_event(order_id: int, source: str, event_type: str, at: str, note: str | None = None) -> Stmt:
    return Stmt(
        "INSERT INTO shipment_events (order_id, source, event_type, occurred_at, note) VALUES (?, ?, ?, ?, ?)",
        (order_id, source, event_type, at, note),
    )


def insert_event_for_tracking(tracking_number: str, source: str, event_type: str, at: str, note: str | None = None) -> Stmt:
    """An event for an order inserted earlier in the same batch, so its id isn't known yet."""
    return Stmt(
        "INSERT INTO shipment_events (order_id, source, event_type, occurred_at, note)"
        " SELECT id, ?, ?, ?, ? FROM orders WHERE tracking_number = ?",
        (source, event_type, at, note, tracking_number),
    )


def require_no_open_case(order_id: int) -> Stmt:
    """The order still has no open case (we read none). The unique index is the second net."""
    return require("NOT EXISTS (SELECT 1 FROM exceptions WHERE order_id = ? AND status != 'resolved')", (order_id,))


def open_case(order_id: int, case_type: str, detected_by: str, note: str, now: str,
              driver_text: str | None = None) -> list[Stmt]:
    """A new open case and the "opened" line of its history. Put require_no_open_case first.

    The history row finds the case through the order (one open case per order),
    because its id isn't known until the batch runs.
    """
    return [
        Stmt(
            "INSERT INTO exceptions (order_id, type, status, detected_at, detected_by, driver_text,"
            " driver_sentiment_status, version, updated_at) VALUES (?, ?, 'open', ?, ?, ?, 'none', 1, ?)",
            (order_id, case_type, now, detected_by, driver_text, now),
        ),
        Stmt(
            "INSERT INTO exception_actions (exception_id, staff_id, action_type, note, from_status, to_status, created_at)"
            " SELECT id, NULL, 'opened', ?, NULL, 'open', ? FROM exceptions WHERE order_id = ? AND status != 'resolved'",
            (note, now, order_id),
        ),
    ]


def open_delay_case(order_id: int, note: str, now: str) -> list[Stmt]:
    """Open a delay case only if the order still qualifies when the batch runs.

    Conditional inserts instead of a guard: two queue reads racing each other
    simply add nothing the second time, so reading the queue never fails.
    """
    return [
        Stmt(
            "INSERT INTO exceptions (order_id, type, status, detected_at, detected_by, version, updated_at)"
            f" SELECT o.id, 'delay', 'open', ?, '{RULE_PAST_PROMISED_BY}', 1, ? FROM orders o"
            f" WHERE o.id = ? AND o.status IN ({_IN_TRANSIT_SQL}) AND o.promised_by IS NOT NULL AND o.promised_by < ?"
            f" AND {_NOT_HANDLED_SINCE_DEADLINE}",
            (now, now, order_id, now),
        ),
        Stmt(
            "INSERT INTO exception_actions (exception_id, staff_id, action_type, note, from_status, to_status, created_at)"
            " SELECT e.id, NULL, 'opened', ?, NULL, 'open', ? FROM exceptions e"
            f" WHERE e.order_id = ? AND e.status != 'resolved' AND e.detected_by = '{RULE_PAST_PROMISED_BY}'"
            " AND NOT EXISTS (SELECT 1 FROM exception_actions a WHERE a.exception_id = e.id AND a.action_type = 'opened')",
            (note, now, order_id),
        ),
    ]


def add_case_action(exception_id: int, staff_id: int | None, action_type: str, note: str | None, now: str,
                    from_status: str | None = None, to_status: str | None = None) -> Stmt:
    """One line of a case's history. staff_id None: the system wrote it."""
    return Stmt(
        "INSERT INTO exception_actions (exception_id, staff_id, action_type, note, from_status, to_status, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (exception_id, staff_id, action_type, note, from_status, to_status, now),
    )


# Columns a signal attaching to an open case may change.
CASE_SIGNAL_COLUMNS = (
    "type",
    "driver_text",
    "driver_sentiment",
    "driver_sentiment_label",
    "driver_sentiment_scores",
    "driver_sentiment_status",
)


# Columns a person working the case may change (the case workspace).
CASE_WORK_COLUMNS = ("type", "owner_id", "status", "waiting_on", "outcome", "resolved_at")


def update_case(exception_id: int, now: str, **fields) -> Stmt:
    """Change a case and add 1 to its version. Put require_exception_version first.

    The database still has the last word: the status trigger, the owner trigger
    and the CHECKs refuse a bad combination, which rolls the batch back.
    """
    unknown = set(fields) - set(CASE_SIGNAL_COLUMNS) - set(CASE_WORK_COLUMNS)
    if unknown:
        raise ValueError(f"not a case column this can change: {sorted(unknown)}")
    sets = "".join(f"{column} = ?, " for column in fields)
    return Stmt(
        f"UPDATE exceptions SET {sets}version = version + 1, updated_at = ? WHERE id = ?",
        (*fields.values(), now, exception_id),
    )


# --- Tickets and sentiment ---------------------------------------------------------
#
# Sentiment writes fill in what the model said about words already stored. They
# skip the version guard and leave version and updated_at alone: nobody edits
# these columns by hand, so they can't overwrite anyone's work, and bumping the
# version would hand a 409 to whoever loaded the case while the model was
# thinking (up to 15s), for a change that has no history line to explain it.
# Their guards are WHERE clauses instead: a stale result changes no rows.


def insert_ticket(order_id: int, staff_id: int | None, category: str, customer_text: str, now: str,
                  exception_id: int | None = None, imported_batch_id: int | None = None) -> Stmt:
    """A ticket typed in by staff (staff_id), or imported from a CSV file (imported_batch_id).
    exception_id None: the order's open case, opened earlier in the same batch (its id isn't known yet)."""
    case_sql = "?" if exception_id is not None else "(SELECT id FROM exceptions WHERE order_id = ? AND status != 'resolved')"
    return Stmt(
        "INSERT INTO tickets (order_id, exception_id, staff_id, imported_batch_id, category, customer_text, created_at)"
        f" VALUES (?, {case_sql}, ?, ?, ?, ?, ?)",
        (order_id, exception_id if exception_id is not None else order_id, staff_id, imported_batch_id, category,
         customer_text, now),
    )


# The ticket that counts for a case's customer factor: the most negative one the
# model has scored; else (none scored yet) a failed one, so the case shows the
# failure and offers a retry; else the newest. Newest first among equals.
_COUNTING_TICKET = (
    "(SELECT t.{col} FROM tickets t WHERE t.exception_id = exceptions.id"
    " ORDER BY CASE t.sentiment_status WHEN 'analyzed' THEN 0 WHEN 'failed' THEN 1 ELSE 2 END,"
    " t.sentiment DESC, t.created_at DESC, t.id DESC LIMIT 1)"
)
_CS_SUMMARY_SETS = (
    f"cs_text = {_COUNTING_TICKET.format(col='customer_text')},"
    f" cs_sentiment = {_COUNTING_TICKET.format(col='sentiment')},"
    f" cs_sentiment_label = {_COUNTING_TICKET.format(col='sentiment_label')},"
    f" cs_sentiment_scores = {_COUNTING_TICKET.format(col='sentiment_scores')},"
    f" cs_sentiment_status = COALESCE({_COUNTING_TICKET.format(col='sentiment_status')}, 'none')"
)


def refresh_cs_sentiment(exception_id: int) -> Stmt:
    """Copy the ticket that counts into the case's cs_* columns.

    Worked out inside the database, in the same batch as the ticket change, so
    two tickets scored at the same moment can't leave the case holding the
    less negative one, whichever finishes last.
    """
    return Stmt(f"UPDATE exceptions SET {_CS_SUMMARY_SETS} WHERE id = ?", (exception_id,))


def refresh_cs_sentiment_for_open_case(order_id: int) -> Stmt:
    """refresh_cs_sentiment for the order's open case, opened earlier in the same batch."""
    return Stmt(f"UPDATE exceptions SET {_CS_SUMMARY_SETS} WHERE order_id = ? AND status != 'resolved'", (order_id,))


def set_ticket_sentiment(ticket_id: int, negativity: float, label: str, scores_json: str) -> Stmt:
    return Stmt(
        "UPDATE tickets SET sentiment = ?, sentiment_label = ?, sentiment_scores = ?, sentiment_status = 'analyzed'"
        " WHERE id = ?",
        (negativity, label, scores_json, ticket_id),
    )


def ticket_sentiment_failed(ticket_id: int) -> Stmt:
    """Mark a ticket's analysis failed, unless another call scored it meanwhile."""
    return Stmt(
        "UPDATE tickets SET sentiment = NULL, sentiment_label = NULL, sentiment_scores = NULL,"
        " sentiment_status = 'failed' WHERE id = ? AND sentiment_status != 'analyzed'",
        (ticket_id,),
    )


def set_driver_sentiment(exception_id: int, text: str, negativity: float, label: str, scores_json: str) -> Stmt:
    """Store the analysis of the driver's words, only if the case still holds `text`.

    A newer report replaces driver_text (and resets the status); the result for
    the older words then matches no row, so it can't overwrite the newer text's.
    """
    return Stmt(
        "UPDATE exceptions SET driver_sentiment = ?, driver_sentiment_label = ?, driver_sentiment_scores = ?,"
        " driver_sentiment_status = 'analyzed' WHERE id = ? AND driver_text = ?",
        (negativity, label, scores_json, exception_id, text),
    )


def driver_sentiment_failed(exception_id: int, text: str) -> Stmt:
    """Mark the analysis of `text` failed, if the case still holds it and no other call scored it."""
    return Stmt(
        "UPDATE exceptions SET driver_sentiment = NULL, driver_sentiment_label = NULL, driver_sentiment_scores = NULL,"
        " driver_sentiment_status = 'failed'"
        " WHERE id = ? AND driver_text = ? AND driver_sentiment_status != 'analyzed'",
        (exception_id, text),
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
