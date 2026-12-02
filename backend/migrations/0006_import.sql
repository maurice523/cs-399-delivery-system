-- Step 5 of exception management: the CSV import (carrier portal events and
-- customer-service tickets).

-- ---------------------------------------------------------------------------
-- Orders: pending -> completed, for contract carriers only
--
-- An order on a contract carrier's route is carried by that carrier: in our
-- lifecycle it stays pending (no fleet driver is assigned) until it arrives.
-- Its arrival comes in as an imported carrier `delivered` event, which closes
-- the order. Fleet orders still have to go through a driver (assigned, out for
-- delivery). SQLite can't alter a trigger, so it is dropped and created again.
-- ---------------------------------------------------------------------------

DROP TRIGGER trg_orders_valid_transition;

CREATE TRIGGER trg_orders_valid_transition
BEFORE UPDATE OF status ON orders
WHEN NOT (
       (OLD.status = 'pending'          AND NEW.status = 'assigned')
    OR (OLD.status = 'pending'          AND NEW.status = 'completed' AND EXISTS (
            SELECT 1 FROM routes r JOIN carriers c ON c.id = r.carrier_id
            WHERE r.id = NEW.route_id AND c.kind = 'contract'))
    OR (OLD.status = 'assigned'         AND NEW.status IN ('pending', 'out-for-delivery'))
    OR (OLD.status = 'out-for-delivery' AND NEW.status IN ('completed', 'under-review'))
    OR (OLD.status = 'under-review'     AND NEW.status IN ('pending', 'completed'))
)
BEGIN
    SELECT RAISE(ABORT, 'invalid order status transition');
END;

-- ---------------------------------------------------------------------------
-- Import batches: the rows that were turned down, and why
--
-- A JSON array of {line, tracking_number, code, message}, so the import
-- history can show a past file's errors, not only how many there were.
-- NULL for batches from before this migration (and the seeded ones).
-- ---------------------------------------------------------------------------

ALTER TABLE import_batches ADD COLUMN errors TEXT CHECK (errors IS NULL OR json_valid(errors));
