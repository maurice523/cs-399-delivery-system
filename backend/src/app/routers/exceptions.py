"""The exception queue and the case workspace.

Every write on a case sends the `version` the caller loaded and returns the
whole case page (CaseOut) on success, so a frontend refreshes in one round trip.
Errors:
- 403 the role may not do this (drivers: everything here; customer service:
  anything but notes)
- 404 no such case
- 409 `code: "version_conflict"`: the case changed since it was loaded; the body
  says who and when, and the current version (VersionConflictOut). Nothing was written.
- 409 `code: "state"`: not possible in the case's current state (e.g. open -> waiting)
- 422 a malformed request (e.g. resolved without an outcome), or an owner who can't own cases
- 503 `code: "sentiment_off"`: POST .../analyze while SENTIMENT_URL isn't set
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from app.auth import User, require_roles, require_staff
from app import repo
from app.db import Database, get_db
from app.exceptions import analysis, queue, workspace
from app.services import NotFoundError
from app.exceptions.constants import OWNER_ROLES
from app.schemas import AssignCaseIn, CaseActionIn, CaseOut, CaseTypeIn, ErrorOut, QueueOut, QueueView, VersionConflictOut

router = APIRouter(prefix="/api/exceptions", tags=["exceptions"])

require_owner_role = require_roles(*OWNER_ROLES)

WRITE_ERRORS = {
    403: {"model": ErrorOut},
    404: {"model": ErrorOut},
    409: {"model": VersionConflictOut, "description": "Version conflict (or `code: \"state\"`, an ErrorOut)"},
    422: {"description": "Malformed request, or an owner who can't own cases"},
}


def now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


@router.get("", response_model=QueueOut)
async def list_exceptions(
    view: QueueView = queue.DEFAULT_VIEW, user: User = Depends(require_staff), db: Database = Depends(get_db)
):
    """The exception queue for staff (managers, dispatchers, customer service; not drivers).

    Runs the delay rule first, then scores every case now. Views: mine (open
    cases I own), unassigned, all_open, waiting, resolved_today (Eastern).
    """
    return await queue.load(db, view, user.id, now())


@router.get("/{exception_id}", response_model=CaseOut, responses={404: {"model": ErrorOut}})
async def get_exception(exception_id: int, user: User = Depends(require_staff), db: Database = Depends(get_db)):
    """The case page: the case with its order, customer, route and carrier, score and
    factors, version, timeline, recommended next action, the order's other cases,
    and what the viewer may do (permissions)."""
    return await workspace.detail(db, exception_id, user, now())


@router.post("/{exception_id}/assign", response_model=CaseOut, responses=WRITE_ERRORS)
async def assign_exception(exception_id: int, body: AssignCaseIn, user: User = Depends(require_owner_role),
                           db: Database = Depends(get_db)):
    """Managers and dispatchers: give the case an owner (a dispatcher or manager).
    An open case moves to in_progress. Dispatchers may take an unowned case or hand
    on their own; reassigning someone else's case is for a manager."""
    moment = now()
    await workspace.assign(db, exception_id, user, body.owner_id, body.version, moment)
    return await workspace.detail(db, exception_id, user, moment)


@router.post("/{exception_id}/actions", response_model=CaseOut, responses=WRITE_ERRORS)
async def log_action(exception_id: int, body: CaseActionIn, user: User = Depends(require_staff),
                     db: Database = Depends(get_db)):
    """Log a work action and, optionally, change status, in one submit.

    Customer service: `note` only, no status. Resolving needs an `outcome`,
    waiting needs `waiting_on`. Reopening (resolved -> in_progress) is manager-only.
    `scheduled_redelivery` on an order under review sends it back to auto-assign.
    `confirmed_address` may carry a corrected `address` and `city` (a served city,
    GET /api/cities) while the order is pending or under review: the order's route
    and state follow the city, in the same batch.
    """
    moment = now()
    await workspace.act(db, exception_id, user, body.action_type, body.note, body.status, body.outcome,
                        body.waiting_on, body.version, moment, address=body.address, city=body.city)
    return await workspace.detail(db, exception_id, user, moment)


@router.post("/{exception_id}/type", response_model=CaseOut, responses=WRITE_ERRORS)
async def change_type(exception_id: int, body: CaseTypeIn, user: User = Depends(require_owner_role),
                      db: Database = Depends(get_db)):
    """Managers and dispatchers: reclassify an unresolved case (logged with the old and new type)."""
    moment = now()
    await workspace.change_type(db, exception_id, user, body.type, body.note, body.version, moment)
    return await workspace.detail(db, exception_id, user, moment)


@router.post("/{exception_id}/analyze", response_model=CaseOut,
             responses={403: {"model": ErrorOut}, 404: {"model": ErrorOut},
                        503: {"model": ErrorOut, "description": "Sentiment is off (`code: \"sentiment_off\"`)"}})
async def analyze_exception(exception_id: int, user: User = Depends(require_staff), db: Database = Depends(get_db)):
    """Any staff: "Analyze again". Sends every word on the case the model hasn't scored
    (the driver's message, each ticket; failed or never sent) to the sentiment service,
    and returns the case page. No version needed and none bumped: only sentiment
    fields change. A failure is stored as failed again (still 200); nothing to
    analyze returns the case unchanged."""
    case = await repo.get_case_row(db, exception_id)
    if case is None:
        raise NotFoundError(f"case {exception_id} not found")
    await analysis.analyze_case(db, case)
    return await workspace.detail(db, exception_id, user, now())
