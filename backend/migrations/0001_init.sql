-- Initial schema. Plain SQLite so the same file works locally (app.db.migrate)
-- and on Cloudflare D1 (`wrangler d1 migrations apply`).
--
-- Conventions: timestamps are ISO-8601 UTC TEXT ("2026-11-02T15:04:05Z"),
-- booleans are INTEGER 0/1.
--
-- The database itself guards the order lifecycle (CHECKs, partial unique
-- indexes, triggers). D1 has no interactive transactions, only atomic batches,
-- so these rules are what make a batch fail as a whole when two requests race.

CREATE TABLE managers (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    phone         TEXT,
    password_hash TEXT  -- local login only; unused with Cloudflare Access
);

CREATE TABLE drivers (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    phone         TEXT,
    vehicle       TEXT,
    license_plate TEXT,
    max_orders    INTEGER NOT NULL DEFAULT 3 CHECK (max_orders > 0),
    password_hash TEXT  -- local login only; unused with Cloudflare Access
);

CREATE TABLE orders (
    id                  INTEGER PRIMARY KEY,
    tracking_number     TEXT NOT NULL UNIQUE,
    customer_name       TEXT NOT NULL,
    customer_phone      TEXT NOT NULL,
    address             TEXT NOT NULL,
    city                TEXT NOT NULL,
    package_description TEXT NOT NULL,
    weight_kg           REAL NOT NULL CHECK (weight_kg > 0 AND weight_kg <= 100),
    status              TEXT NOT NULL DEFAULT 'pending' CHECK (status IN
                            ('pending', 'assigned', 'out-for-delivery', 'completed', 'under-review')),
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE INDEX idx_orders_status ON orders (status, created_at);

-- Assignment history. Exactly one active row while an order is assigned or
-- out for delivery; reassigning ends the old row and adds a new one.
CREATE TABLE assigned_orders (
    id          INTEGER PRIMARY KEY,
    order_id    INTEGER NOT NULL REFERENCES orders (id),
    driver_id   INTEGER NOT NULL REFERENCES drivers (id),
    assigned_at TEXT NOT NULL,
    assigned_by TEXT NOT NULL CHECK (assigned_by IN ('auto', 'manager')),
    is_active   INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE UNIQUE INDEX uq_assigned_orders_one_active ON assigned_orders (order_id) WHERE is_active = 1;
CREATE INDEX idx_assigned_orders_driver ON assigned_orders (driver_id, is_active);

-- One row per delivery attempt. Open (finished_at IS NULL) while out for delivery.
CREATE TABLE deliveries (
    id                INTEGER PRIMARY KEY,
    assigned_order_id INTEGER NOT NULL REFERENCES assigned_orders (id),
    order_id          INTEGER NOT NULL REFERENCES orders (id),
    driver_id         INTEGER NOT NULL REFERENCES drivers (id),
    started_at        TEXT NOT NULL,
    finished_at       TEXT,
    outcome           TEXT CHECK (outcome IN ('success', 'failed')),
    failure_reason    TEXT,
    CHECK ((finished_at IS NULL) = (outcome IS NULL))
);

CREATE UNIQUE INDEX uq_deliveries_one_open ON deliveries (order_id) WHERE finished_at IS NULL;
CREATE INDEX idx_deliveries_driver ON deliveries (driver_id, finished_at);

-- ---------------------------------------------------------------------------
-- Lifecycle rules
--
--   pending -> assigned -> out-for-delivery -> completed
--      ^          |                         -> under-review
--      +----------+ (unassign)                     |
--      +-------------------------------------------+ (requeue)
-- ---------------------------------------------------------------------------

CREATE TRIGGER trg_orders_valid_transition
BEFORE UPDATE OF status ON orders
WHEN NOT (
       (OLD.status = 'pending'          AND NEW.status = 'assigned')
    OR (OLD.status = 'assigned'         AND NEW.status IN ('pending', 'out-for-delivery'))
    OR (OLD.status = 'out-for-delivery' AND NEW.status IN ('completed', 'under-review'))
    OR (OLD.status = 'under-review'     AND NEW.status = 'pending')
)
BEGIN
    SELECT RAISE(ABORT, 'invalid order status transition');
END;

CREATE TRIGGER trg_orders_assigned_needs_assignment
BEFORE UPDATE OF status ON orders
WHEN NEW.status IN ('assigned', 'out-for-delivery')
 AND NOT EXISTS (SELECT 1 FROM assigned_orders WHERE order_id = NEW.id AND is_active = 1)
BEGIN
    SELECT RAISE(ABORT, 'order has no active assignment');
END;

CREATE TRIGGER trg_orders_unassigned_states_have_no_assignment
BEFORE UPDATE OF status ON orders
WHEN NEW.status IN ('pending', 'completed', 'under-review')
 AND EXISTS (SELECT 1 FROM assigned_orders WHERE order_id = NEW.id AND is_active = 1)
BEGIN
    SELECT RAISE(ABORT, 'order still has an active assignment');
END;

CREATE TRIGGER trg_orders_out_needs_open_delivery
BEFORE UPDATE OF status ON orders
WHEN NEW.status = 'out-for-delivery'
 AND NOT EXISTS (SELECT 1 FROM deliveries WHERE order_id = NEW.id AND finished_at IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'order has no open delivery');
END;

CREATE TRIGGER trg_orders_finished_needs_closed_delivery
BEFORE UPDATE OF status ON orders
WHEN NEW.status IN ('completed', 'under-review')
 AND EXISTS (SELECT 1 FROM deliveries WHERE order_id = NEW.id AND finished_at IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'order still has an open delivery');
END;

CREATE TRIGGER trg_deliveries_need_active_assignment
BEFORE INSERT ON deliveries
WHEN NOT EXISTS (
    SELECT 1 FROM assigned_orders
    WHERE id = NEW.assigned_order_id
      AND order_id = NEW.order_id
      AND driver_id = NEW.driver_id
      AND is_active = 1
)
BEGIN
    SELECT RAISE(ABORT, 'delivery does not match an active assignment');
END;

-- Stops reassigning or unassigning an order that is out for delivery.
CREATE TRIGGER trg_assignment_kept_while_delivery_open
BEFORE UPDATE OF is_active ON assigned_orders
WHEN NEW.is_active = 0
 AND EXISTS (SELECT 1 FROM deliveries WHERE assigned_order_id = NEW.id AND finished_at IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'assignment has an open delivery');
END;
