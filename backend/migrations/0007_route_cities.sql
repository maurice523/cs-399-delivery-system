-- Route grouping and input rules: the cities we serve, each on one route.
--
-- Every order the store sends must name a served city (the intake turns down
-- the rest), and gets its route and state from this table. Auto-assign groups
-- a driver's orders by route, and the dashboard's route and carrier rows then
-- count store orders too.
--
-- Reference data lives here, not in the seed, so it exists on D1 as soon as the
-- migration runs and survives "Clear all orders" and "Reset seed data" (neither
-- touches it). The rows match seed_data.ROUTES (tests/test_route_cities.py
-- checks it), so the history generator and the intake can't drift apart.
--
-- route_code, not a route id with a foreign key: routes are seed data (they are
-- inserted after the migrations, and the full reseed deletes and re-adds them),
-- so the cities can't point at rows that may not exist yet.

CREATE TABLE route_cities (
    city       TEXT NOT NULL PRIMARY KEY COLLATE NOCASE,  -- the canonical spelling, matched case-insensitively
    route_code TEXT NOT NULL                              -- routes.code
);

CREATE INDEX idx_route_cities_route ON route_cities (route_code);

INSERT INTO route_cities (city, route_code) VALUES
    ('Elizabeth', 'NJ-7'),
    ('Newark', 'NJ-7'),
    ('Jersey City', 'NJ-7'),
    ('Edison', 'NJ-3'),
    ('New Brunswick', 'NJ-3'),
    ('Trenton', 'NJ-3'),
    ('Philadelphia', 'PA-1'),
    ('Norristown', 'PA-1'),
    ('King of Prussia', 'PA-1'),
    ('Yonkers', 'NY-5'),
    ('New Rochelle', 'NY-5'),
    ('Mount Vernon', 'NY-5'),
    ('Allentown', 'PA-3'),
    ('Bethlehem', 'PA-3'),
    ('Easton', 'PA-3'),
    ('Wilmington', 'DE-1'),
    ('Dover', 'DE-1'),
    ('Middletown', 'DE-1'),
    ('Camden', 'NJ-12'),
    ('Cherry Hill', 'NJ-12'),
    ('Voorhees', 'NJ-12'),
    ('Staten Island', 'NY-2'),
    ('Brooklyn', 'NY-2');

-- ---------------------------------------------------------------------------
-- "Has this order had a failed delivery?" (repo.REDELIVERY) is asked per order
-- by the pending line, and per case by the queue and the case page (polled every
-- few seconds). The only index on deliveries by order covers open deliveries,
-- so each question read the whole table. This makes it a lookup.
-- ---------------------------------------------------------------------------

CREATE INDEX idx_deliveries_order ON deliveries (order_id, outcome);

-- ---------------------------------------------------------------------------
-- Backfill: orders without a route (the store's, until now) whose city we serve
-- get its route, state and canonical spelling. Nothing to do on a fresh
-- database. An order a fleet driver has already held stays with the fleet even
-- if its city is a contract carrier's: moving it to the carrier mid-delivery
-- would take it off the order board while a driver still has it.
-- ---------------------------------------------------------------------------

UPDATE orders
SET route_id = (SELECT r.id FROM route_cities rc JOIN routes r ON r.code = rc.route_code
                WHERE rc.city = trim(orders.city)),
    state    = (SELECT r.state FROM route_cities rc JOIN routes r ON r.code = rc.route_code
                WHERE rc.city = trim(orders.city)),
    city     = (SELECT rc.city FROM route_cities rc WHERE rc.city = trim(orders.city))
WHERE route_id IS NULL
  AND EXISTS (
      SELECT 1 FROM route_cities rc
      JOIN routes r ON r.code = rc.route_code
      JOIN carriers c ON c.id = r.carrier_id
      WHERE rc.city = trim(orders.city)
        AND (c.kind = 'company'
             OR NOT EXISTS (SELECT 1 FROM assigned_orders a WHERE a.order_id = orders.id)));
