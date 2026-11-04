-- A driver is "on a run" from Start delivery until they press Finish delivery.
-- Orders stop flowing to a driver on a run, even after every order is reported.

ALTER TABLE drivers ADD COLUMN on_run INTEGER NOT NULL DEFAULT 0 CHECK (on_run IN (0, 1));

-- Databases that already have orders out: those drivers are mid-run.
UPDATE drivers SET on_run = 1
 WHERE id IN (SELECT a.driver_id FROM assigned_orders a JOIN orders o ON o.id = a.order_id
               WHERE a.is_active = 1 AND o.status = 'out-for-delivery');

-- A run can't end while the driver still has orders out.
CREATE TRIGGER trg_drivers_run_needs_no_open_orders
BEFORE UPDATE OF on_run ON drivers
WHEN NEW.on_run = 0 AND EXISTS (
    SELECT 1 FROM assigned_orders a JOIN orders o ON o.id = a.order_id
     WHERE a.driver_id = NEW.id AND a.is_active = 1 AND o.status = 'out-for-delivery'
)
BEGIN
    SELECT RAISE(ABORT, 'driver still has orders out');
END;
