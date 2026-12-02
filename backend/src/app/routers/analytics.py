"""The manager's dashboard (FR-6): aggregated numbers, and the cases behind each one.

Managers only, like the dashboard page. Both endpoints are read-only; the
definitions (range, rates, Eastern days) are in app/analytics.py.
"""

from datetime import datetime, timezone
from enum import IntEnum
from typing import Literal

from fastapi import APIRouter, Depends, Query

from app import analytics
from app.analytics_schemas import CaseListOut, Daypart, SummaryOut
from app.auth import require_manager
from app.db import Database, get_db
from app.schemas import ExceptionType, Outcome

router = APIRouter(prefix="/api/analytics", tags=["analytics"], dependencies=[Depends(require_manager)])


class Days(IntEnum):
    """The dashboard's range picker (analytics.DAYS_CHOICES). An enum, because a query
    string arrives as text and Literal[7, 30] would refuse "7"."""

    WEEK = 7
    MONTH = 30


def now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


@router.get("/summary", response_model=SummaryOut)
async def summary(days: Days = Days.MONTH, db: Database = Depends(get_db)):
    """Everything the dashboard shows, for the last 7 or 30 days (Eastern, today included).

    - `totals`: cases detected and deliveries placed in the range, and their rate.
    - `headline`: open, opened today, resolved today, median time to resolve, open over 8h.
    - `aging`: open cases by time since detection (under 2h, 2-8h, 8-24h, over 24h).
    - `causes`: cases by type, carrier, route, city and customer segment, each with
      a rate per 100 deliveries and the counts behind it, sorted by rate.
    - `timing`: cases by type, carrier, weekday and time of day.
    - `outcomes`: how cases were resolved, and the median time to resolve by type.
    - `highlights`: the types far more common somewhere than elsewhere, most striking first.

    Every tile, bar and cell has `filter`: pass it to GET /api/analytics/cases to list its cases.
    """
    return await analytics.summary(db, int(days), now())


@router.get("/cases", response_model=CaseListOut)
async def cases(
    days: int | None = Query(None, ge=1, le=analytics.MAX_LIST_DAYS,
                             description="Detected in the last N Eastern days, today included (1 = today)"),
    resolved_days: int | None = Query(None, ge=1, le=analytics.MAX_LIST_DAYS,
                                      description="Resolved in the last N Eastern days (1 = today)"),
    status: Literal["open", "in_progress", "waiting", "resolved", "unresolved"] | None = None,
    type_: ExceptionType | None = Query(None, alias="type"),
    outcome: Outcome | None = None,
    carrier_id: int | None = Query(None, gt=0, description="Orders with no route count as the company fleet's"),
    route: str | None = Query(None, min_length=1, description="Route code, or `none` for orders with no route"),
    city: str | None = Query(None, min_length=1),
    state: str | None = Query(None, min_length=1, description="State, or `none` for orders without one"),
    segment: Literal["key_account", "business", "occasional", "none"] | None = None,
    weekday: int | None = Query(None, ge=0, le=6, description="Eastern weekday of detection, 0 = Monday"),
    daypart: Daypart | None = Query(None, description="Eastern time of day of detection"),
    min_age_hours: float | None = Query(None, ge=0, description="Detected at least this many hours ago"),
    max_age_hours: float | None = Query(None, gt=0, description="Detected less than this many hours ago"),
    db: Database = Depends(get_db),
):
    """The cases behind a dashboard number (its `filter`), as queue rows, newest detection
    first, at most 500 (`count` is the full number). Filters combine with AND."""
    filters = {
        "days": days, "resolved_days": resolved_days, "status": status, "type": type_, "outcome": outcome,
        "carrier_id": carrier_id, "route": route, "city": city, "state": state, "segment": segment,
        "weekday": weekday, "daypart": daypart, "min_age_hours": min_age_hours, "max_age_hours": max_age_hours,
    }
    return await analytics.case_list(db, filters, now())
