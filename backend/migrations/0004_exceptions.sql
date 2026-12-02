-- Exception management: staff roles, customers, carriers and routes, the event
-- stream, and exceptions (cases) with their action log.
--
-- Same rules as 0001: the database refuses invalid states on its own (CHECKs,
-- partial unique indexes, triggers), so a batch fails as a whole when two
-- requests race.
--
-- Lists of values that will grow (event types, action types) are checked in
-- Python, not here: changing a CHECK in SQLite means rebuilding the table.

-- ---------------------------------------------------------------------------
-- People: managers become staff, with a role
-- ---------------------------------------------------------------------------

ALTER TABLE managers RENAME TO staff;

-- New rows default to the least access; everyone already here was a manager.
ALTER TABLE staff ADD COLUMN role TEXT NOT NULL DEFAULT 'customer_service'
    CHECK (role IN ('manager', 'dispatcher', 'customer_service'));
UPDATE staff SET role = 'manager';

-- ---------------------------------------------------------------------------
-- Reference data
-- ---------------------------------------------------------------------------

CREATE TABLE customers (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL,
    phone   TEXT,
    segment TEXT NOT NULL CHECK (segment IN ('key_account', 'business', 'occasional'))
);

CREATE TABLE carriers (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('company', 'contract'))
);

-- The company fleet (our own drivers) is exactly one carrier.
CREATE UNIQUE INDEX uq_carriers_one_company ON carriers (kind) WHERE kind = 'company';

CREATE TABLE routes (
    id         INTEGER PRIMARY KEY,
    code       TEXT NOT NULL UNIQUE,   -- e.g. NJ-7
    state      TEXT NOT NULL,
    carrier_id INTEGER NOT NULL REFERENCES carriers (id)
);

-- ---------------------------------------------------------------------------
-- Orders: who, where and by when
--
-- All four are optional, so orders from before this migration (and from the
-- store, until it sends them) still work. An order on a contract carrier's
-- route is carried by that carrier: in our lifecycle it stays pending until it
-- is completed, and auto-assign never gives it to a fleet driver.
-- ---------------------------------------------------------------------------

ALTER TABLE orders ADD COLUMN customer_id INTEGER REFERENCES customers (id);
ALTER TABLE orders ADD COLUMN route_id INTEGER REFERENCES routes (id);
ALTER TABLE orders ADD COLUMN state TEXT;
ALTER TABLE orders ADD COLUMN promised_by TEXT;  -- the delivery deadline

CREATE INDEX idx_orders_promised_by ON orders (status, promised_by);
CREATE INDEX idx_orders_route ON orders (route_id);
CREATE INDEX idx_orders_customer ON orders (customer_id);

-- The reason a driver picks when a delivery fails (failure_reason keeps their own words).
ALTER TABLE deliveries ADD COLUMN reason_code TEXT
    CHECK (reason_code IN ('nobody_home', 'wrong_address', 'damaged', 'refused', 'other'));

-- ---------------------------------------------------------------------------
-- The event stream (FR-1): everything that happened to an order, from every source
-- ---------------------------------------------------------------------------

CREATE TABLE import_batches (
    id          INTEGER PRIMARY KEY,
    staff_id    INTEGER NOT NULL REFERENCES staff (id),
    filename    TEXT NOT NULL,
    rows_ok     INTEGER NOT NULL DEFAULT 0 CHECK (rows_ok >= 0),
    rows_failed INTEGER NOT NULL DEFAULT 0 CHECK (rows_failed >= 0),
    created_at  TEXT NOT NULL
);

CREATE TABLE shipment_events (
    id                INTEGER PRIMARY KEY,
    order_id          INTEGER NOT NULL REFERENCES orders (id),
    source            TEXT NOT NULL CHECK (source IN ('driver_app', 'store', 'carrier_portal', 'cs_ticket', 'system')),
    event_type        TEXT NOT NULL,
    occurred_at       TEXT NOT NULL,
    note              TEXT,
    imported_batch_id INTEGER REFERENCES import_batches (id),
    CHECK (imported_batch_id IS NULL OR source IN ('carrier_portal', 'cs_ticket'))
);

CREATE INDEX idx_shipment_events_order ON shipment_events (order_id, occurred_at);

-- ---------------------------------------------------------------------------
-- Exceptions (cases)
--
--   open ──▶ in_progress ──▶ waiting ──▶ in_progress
--     │           │             │
--     └───────────┴─────────────┴──▶ resolved ──▶ in_progress (reopened)
--
-- Every write to a case checks the version it read and adds 1 to it
-- (repo.require_exception_version), so two people can't overwrite each other.
-- ---------------------------------------------------------------------------

CREATE TABLE exceptions (
    id          INTEGER PRIMARY KEY,
    order_id    INTEGER NOT NULL REFERENCES orders (id),
    type        TEXT NOT NULL CHECK (type IN
                    ('delay', 'failed_attempt', 'wrong_address', 'damaged', 'refused', 'missed_pickup', 'other')),
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_progress', 'waiting', 'resolved')),
    waiting_on  TEXT CHECK (waiting_on IN ('customer', 'carrier')),
    owner_id    INTEGER REFERENCES staff (id),
    detected_at TEXT NOT NULL,
    detected_by TEXT NOT NULL,  -- the rule's name, or staff:<id>
    resolved_at TEXT,
    outcome     TEXT CHECK (outcome IN ('redelivered', 'delivered_late', 'address_corrected', 'reshipped',
                                        'returned_to_sender', 'credited', 'no_action_needed')),

    -- Sentiment of the driver's message (up to 10 priority points).
    driver_text             TEXT,
    driver_sentiment        REAL CHECK (driver_sentiment BETWEEN 0 AND 1),  -- negativity
    driver_sentiment_label  TEXT,                                           -- the top label
    driver_sentiment_scores TEXT CHECK (json_valid(driver_sentiment_scores)),  -- every label's score
    driver_sentiment_status TEXT NOT NULL DEFAULT 'none' CHECK (driver_sentiment_status IN ('none', 'analyzed', 'failed')),

    -- Sentiment of the customer's words in a ticket (the most negative ticket counts).
    cs_text             TEXT,
    cs_sentiment        REAL CHECK (cs_sentiment BETWEEN 0 AND 1),
    cs_sentiment_label  TEXT,
    cs_sentiment_scores TEXT CHECK (json_valid(cs_sentiment_scores)),
    cs_sentiment_status TEXT NOT NULL DEFAULT 'none' CHECK (cs_sentiment_status IN ('none', 'analyzed', 'failed')),

    version    INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    updated_at TEXT NOT NULL,

    CHECK ((status = 'waiting') = (waiting_on IS NOT NULL)),
    CHECK ((status = 'resolved') = (outcome IS NOT NULL)),
    CHECK ((status = 'resolved') = (resolved_at IS NOT NULL)),
    CHECK (status IN ('open', 'resolved') OR owner_id IS NOT NULL),  -- work in progress has an owner
    CHECK ((driver_sentiment_status = 'analyzed') =
           (driver_sentiment IS NOT NULL AND driver_sentiment_label IS NOT NULL AND driver_sentiment_scores IS NOT NULL)),
    CHECK (driver_sentiment_status = 'none' OR driver_text IS NOT NULL),
    CHECK ((cs_sentiment_status = 'analyzed') =
           (cs_sentiment IS NOT NULL AND cs_sentiment_label IS NOT NULL AND cs_sentiment_scores IS NOT NULL)),
    CHECK (cs_sentiment_status = 'none' OR cs_text IS NOT NULL)
);

-- One open case per order: a new signal attaches to it instead of opening another.
CREATE UNIQUE INDEX uq_exceptions_one_open_per_order ON exceptions (order_id) WHERE status != 'resolved';
CREATE INDEX idx_exceptions_status ON exceptions (status, detected_at);
CREATE INDEX idx_exceptions_owner ON exceptions (owner_id, status);

CREATE TRIGGER trg_exceptions_valid_transition
BEFORE UPDATE OF status ON exceptions
WHEN OLD.status != NEW.status AND NOT (
       (OLD.status = 'open'        AND NEW.status IN ('in_progress', 'resolved'))
    OR (OLD.status = 'in_progress' AND NEW.status IN ('waiting', 'resolved'))
    OR (OLD.status = 'waiting'     AND NEW.status IN ('in_progress', 'resolved'))
    OR (OLD.status = 'resolved'    AND NEW.status = 'in_progress')
)
BEGIN
    SELECT RAISE(ABORT, 'invalid exception status transition');
END;

-- Cases are owned by dispatchers or managers, never by customer service.
CREATE TRIGGER trg_exceptions_owner_can_own_insert
BEFORE INSERT ON exceptions
WHEN NEW.owner_id IS NOT NULL
 AND NOT EXISTS (SELECT 1 FROM staff WHERE id = NEW.owner_id AND role IN ('manager', 'dispatcher'))
BEGIN
    SELECT RAISE(ABORT, 'case owner must be a dispatcher or manager');
END;

CREATE TRIGGER trg_exceptions_owner_can_own_update
BEFORE UPDATE OF owner_id ON exceptions
WHEN NEW.owner_id IS NOT NULL
 AND NOT EXISTS (SELECT 1 FROM staff WHERE id = NEW.owner_id AND role IN ('manager', 'dispatcher'))
BEGIN
    SELECT RAISE(ABORT, 'case owner must be a dispatcher or manager');
END;

-- The case history. Append-only: rows are added, never changed.
CREATE TABLE exception_actions (
    id           INTEGER PRIMARY KEY,
    exception_id INTEGER NOT NULL REFERENCES exceptions (id),
    staff_id     INTEGER REFERENCES staff (id),  -- NULL: the system did it
    action_type  TEXT NOT NULL,
    note         TEXT,
    from_status  TEXT,
    to_status    TEXT,
    created_at   TEXT NOT NULL,
    CHECK (from_status IS NULL OR to_status IS NOT NULL)
);

CREATE INDEX idx_exception_actions_case ON exception_actions (exception_id, created_at);

CREATE TRIGGER trg_exception_actions_append_only
BEFORE UPDATE ON exception_actions
BEGIN
    SELECT RAISE(ABORT, 'the case history is append-only');
END;

CREATE TRIGGER trg_shipment_events_append_only
BEFORE UPDATE ON shipment_events
BEGIN
    SELECT RAISE(ABORT, 'shipment events are append-only');
END;

-- Customer updates "sent" from a case (FR-5). Nothing really goes out.
CREATE TABLE customer_messages (
    id           INTEGER PRIMARY KEY,
    exception_id INTEGER NOT NULL REFERENCES exceptions (id),
    staff_id     INTEGER NOT NULL REFERENCES staff (id),
    body         TEXT NOT NULL CHECK (length(trim(body)) > 0),
    created_at   TEXT NOT NULL
);

CREATE INDEX idx_customer_messages_case ON customer_messages (exception_id, created_at);

-- Customer-service tickets: logged in the app by a person, or imported from CSV.
-- A ticket always belongs to a case: the order's open one, or a new one.
CREATE TABLE tickets (
    id                INTEGER PRIMARY KEY,
    order_id          INTEGER NOT NULL REFERENCES orders (id),
    exception_id      INTEGER NOT NULL REFERENCES exceptions (id),
    staff_id          INTEGER REFERENCES staff (id),
    imported_batch_id INTEGER REFERENCES import_batches (id),
    category          TEXT NOT NULL CHECK (category IN ('delay', 'failed_attempt', 'wrong_address', 'damaged', 'other')),
    customer_text     TEXT NOT NULL CHECK (length(trim(customer_text)) > 0),
    created_at        TEXT NOT NULL,
    CHECK ((staff_id IS NULL) != (imported_batch_id IS NULL))  -- typed in, or imported
);

CREATE INDEX idx_tickets_case ON tickets (exception_id, created_at);
CREATE INDEX idx_tickets_order ON tickets (order_id);
