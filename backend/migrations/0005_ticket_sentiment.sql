-- Step 4 of exception management: per-ticket sentiment, and closing an order
-- held under review when its case is resolved without a redelivery.

-- ---------------------------------------------------------------------------
-- Orders: under-review -> completed
--
-- A failed delivery holds the order under review while its case decides what
-- happens next. A redelivery sends it back to pending (allowed since 0001).
-- Resolving the case any other way (returned to sender, credited, reshipped,
-- no action needed) closes the order: `completed` means "closed in dispatch",
-- as the seeded history already uses it. SQLite can't alter a trigger, so it
-- is dropped and created again with the one extra move.
-- ---------------------------------------------------------------------------

DROP TRIGGER trg_orders_valid_transition;

CREATE TRIGGER trg_orders_valid_transition
BEFORE UPDATE OF status ON orders
WHEN NOT (
       (OLD.status = 'pending'          AND NEW.status = 'assigned')
    OR (OLD.status = 'assigned'         AND NEW.status IN ('pending', 'out-for-delivery'))
    OR (OLD.status = 'out-for-delivery' AND NEW.status IN ('completed', 'under-review'))
    OR (OLD.status = 'under-review'     AND NEW.status IN ('pending', 'completed'))
)
BEGIN
    SELECT RAISE(ABORT, 'invalid order status transition');
END;

-- ---------------------------------------------------------------------------
-- Tickets: each one's own sentiment
--
-- A case can collect several tickets, and the most negative one counts for its
-- priority. The case's cs_* columns hold that ticket's words and scores; these
-- columns keep every ticket's own result, so a later ticket that scores lower
-- (or whose analysis fails) can't wipe out an earlier, angrier one, and a
-- retry knows which tickets still need the model.
-- ---------------------------------------------------------------------------

ALTER TABLE tickets ADD COLUMN sentiment REAL CHECK (sentiment BETWEEN 0 AND 1);  -- negativity
ALTER TABLE tickets ADD COLUMN sentiment_label TEXT;                              -- the top label
ALTER TABLE tickets ADD COLUMN sentiment_scores TEXT CHECK (json_valid(sentiment_scores));
ALTER TABLE tickets ADD COLUMN sentiment_status TEXT NOT NULL DEFAULT 'none'
    CHECK (sentiment_status IN ('none', 'analyzed', 'failed')
       AND (sentiment_status = 'analyzed') =
           (sentiment IS NOT NULL AND sentiment_label IS NOT NULL AND sentiment_scores IS NOT NULL));

-- Tickets already stored: the one whose words the case holds gets the case's scores.
UPDATE tickets SET
    sentiment = (SELECT e.cs_sentiment FROM exceptions e WHERE e.id = tickets.exception_id),
    sentiment_label = (SELECT e.cs_sentiment_label FROM exceptions e WHERE e.id = tickets.exception_id),
    sentiment_scores = (SELECT e.cs_sentiment_scores FROM exceptions e WHERE e.id = tickets.exception_id),
    sentiment_status = 'analyzed'
WHERE EXISTS (SELECT 1 FROM exceptions e WHERE e.id = tickets.exception_id
              AND e.cs_sentiment_status = 'analyzed' AND e.cs_text = tickets.customer_text);
