"""Customer updates (FR-5): a template draft for the case as it is now, and logging
an edited update as sent. Nothing actually goes out.

Any staff role (managers, dispatchers, customer service); drivers get 403.
Errors as on the other case writes:
- 404 no such case
- 409 `code: "version_conflict"`: the case changed since the draft was built
  (VersionConflictOut). Nothing was written; get a new draft.
- 422 an empty body, or one over the length limit (DraftOut.max_length)
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from app.auth import User, require_staff
from app.db import Database, get_db
from app.exceptions import messages, workspace
from app.message_schemas import DraftOut, MessageIn, MessageSentOut
from app.schemas import ErrorOut, VersionConflictOut

router = APIRouter(prefix="/api/exceptions", tags=["exceptions"])


def now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


@router.get("/{exception_id}/draft", response_model=DraftOut,
            responses={403: {"model": ErrorOut}, 404: {"model": ErrorOut}})
async def get_draft(exception_id: int, user: User = Depends(require_staff), db: Database = Depends(get_db)):
    """A customer update drafted from the case's template (type × status, the outcome
    once resolved), filled in only from case data: the customer's name, the tracking
    number, the next step or ETA, and the owner's first name. Returns the version it
    was built from; send it back with the edited text."""
    return await messages.draft(db, exception_id, now())


@router.post("/{exception_id}/messages", response_model=MessageSentOut, status_code=201,
             responses={403: {"model": ErrorOut}, 404: {"model": ErrorOut},
                        409: {"model": VersionConflictOut, "description": "The case changed since the draft"},
                        422: {"description": "Empty body, or over the length limit"}})
async def send_message(exception_id: int, body: MessageIn, user: User = Depends(require_staff),
                       db: Database = Depends(get_db)):
    """Log an edited update as sent to the customer (simulated: nothing goes out).
    Saves it, adds a `message_sent` line to the history and bumps the version, in one
    batch guarded on `version`. Returns the message and the case page."""
    moment = now()
    message = await messages.send(db, exception_id, user, body.body, body.version, moment)
    return {"message": message, "case": await workspace.detail(db, exception_id, user, moment)}
