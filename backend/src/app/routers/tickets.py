"""Customer-service tickets typed into the app.

POST /api/tickets: customer service and managers (the plan's roles table;
dispatchers work cases, they don't log tickets; drivers never). The ticket joins
the order's open case, or opens one typed by its category. It is saved first;
then the sentiment model scores it (up to 15s on a cold start) and the reply
carries the result. If the model fails the ticket is still saved, marked
"failed", and the case offers "Analyze again".
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from app import repo
from app.auth import User, require_roles
from app.db import Database, get_db, to_iso
from app.exceptions import analysis, tickets, timeline, workspace
from app.schemas import ErrorOut, TicketCreatedOut, TicketIn

router = APIRouter(prefix="/api", tags=["tickets"])

TICKET_ROLES = ("customer_service", "manager")


def now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def ticket_out(ticket: dict) -> dict:
    return {
        "id": ticket["id"],
        "order_id": ticket["order_id"],
        "exception_id": ticket["exception_id"],
        "category": ticket["category"],
        "customer_text": ticket["customer_text"],
        "created_at": ticket["created_at"],
        "staff": {"id": ticket["staff_id"], "name": ticket["staff_name"]} if ticket["staff_id"] else None,
        "sentiment": timeline.ticket_sentiment(ticket),
    }


@router.post("/tickets", response_model=TicketCreatedOut, status_code=201,
             responses={403: {"model": ErrorOut}, 404: {"model": ErrorOut, "description": "Unknown tracking number"},
                        409: {"model": ErrorOut}})
async def log_ticket(body: TicketIn, user: User = Depends(require_roles(*TICKET_ROLES)),
                     db: Database = Depends(get_db)):
    """Log a customer's complaint on an order (by tracking number). Returns the ticket
    with its sentiment, and the whole case page (CaseOut) of the case it joined or opened."""
    case_id, ticket_id, opened = await tickets.log_ticket(
        db, user, body.tracking_number, body.category, body.customer_text, to_iso(now()))
    await analysis.score_ticket(db, ticket_id)  # after the commit; never raises
    return {
        "opened_case": opened,
        "ticket": ticket_out(await repo.get_ticket(db, ticket_id)),
        "case": await workspace.detail(db, case_id, user, now()),
    }
