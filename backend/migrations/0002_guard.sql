-- A table that must always stay empty. Services add a statement like
--   INSERT INTO guard (ok) SELECT 0 WHERE NOT (<what we expect to be true>)
-- to the front of a batch. If the expectation no longer holds (someone else
-- changed the data after we read it), the CHECK fails and the whole batch
-- rolls back. This works the same on SQLite and on D1, which can't run
-- "read, check, write" inside one interactive transaction.

CREATE TABLE guard (
    ok INTEGER NOT NULL CHECK (ok = 1)
);
