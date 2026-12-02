from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from app.auth import User, require_staff
from app.db import Database, get_db
from app.exceptions import queue
from app.schemas import QueueOut, QueueView

router = APIRouter(prefix="/api/exceptions", tags=["exceptions"])


@router.get("", response_model=QueueOut)
async def list_exceptions(
    view: QueueView = queue.DEFAULT_VIEW, user: User = Depends(require_staff), db: Database = Depends(get_db)
):
    """The exception queue for staff (managers, dispatchers, customer service; not drivers).

    Runs the delay rule first, then scores every case now. Views: mine (open
    cases I own), unassigned, all_open, waiting, resolved_today (Eastern).
    """
    now = datetime.now(timezone.utc).replace(microsecond=0)
    return await queue.load(db, view, user.id, now)
