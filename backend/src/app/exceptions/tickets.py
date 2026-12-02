"""Customer-service tickets typed into the app (POST /api/tickets).

A ticket always belongs to a case: the order's open one, or a new one typed by
the ticket's category (cases.customer_ticket). The write is one guarded batch;
the sentiment model runs only after it commits (analysis.score_ticket), so a
ticket is saved even when the model is slow or down.
"""

from app import repo
from app.db import Database, DatabaseConflict
from app.exceptions import cases
from app.services import NotFoundError

ATTEMPTS = 3  # same as a driver's report: re-read and re-plan when a guard fails


def normalize_tracking(tracking_number: str) -> str:
    return tracking_number.strip().upper()


async def log_ticket(db: Database, user, tracking_number: str, category: str, text: str,
                     now: str) -> tuple[int, int, bool]:
    """Store the ticket. Returns (case id, ticket id, whether a new case was opened).

    Unknown tracking number: NotFoundError (404). If the order's case changed
    between our read and our batch (someone opened one, or edited the open
    one), the guard rolls the batch back and we read again: two tickets logged
    at the same moment on an order with no case give one case with both tickets.
    """
    order = await repo.get_order_by_tracking(db, normalize_tracking(tracking_number))
    if order is None:
        raise NotFoundError(f"No order with tracking number {normalize_tracking(tracking_number)}")
    for attempt in range(ATTEMPTS):
        case = await repo.open_case_for_order(db, order["id"])
        guards, writes = cases.customer_ticket(order["id"], case, category, text, user.id, now)
        stmts = guards + writes
        try:
            results = await db.batch(stmts)
        except DatabaseConflict:
            if attempt == ATTEMPTS - 1:
                raise
            continue
        ticket_id = next(r.last_row_id for s, r in zip(stmts, results) if s.sql.startswith("INSERT INTO tickets"))
        case_id = case["id"] if case else (await repo.get_ticket(db, ticket_id))["exception_id"]
        return case_id, ticket_id, case is None
    raise AssertionError("unreachable")
