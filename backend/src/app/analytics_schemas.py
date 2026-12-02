"""Response shapes of the analytics API (routers/analytics.py). See app/analytics.py for
what every number means."""

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas import ExceptionType, Outcome, QueueRowOut

Segment = Literal["key_account", "business", "occasional"]
Daypart = Literal["night", "morning", "afternoon", "evening"]
# The query parameters of GET /api/analytics/cases that list the cases behind a number.
Filter = dict[str, str | int | float]


class CarrierRef(BaseModel):
    id: int
    name: str
    kind: Literal["company", "contract"]


class RouteInfo(BaseModel):
    code: str
    state: str


class Measure(BaseModel):
    """A count of cases, the deliveries it is measured against, and the rate they give."""

    exceptions: int
    deliveries: int  # orders placed in the range, in the same group
    rate_per_100: float | None  # None when there were no deliveries
    small_sample: bool  # fewer than 20 deliveries: read the rate with care


class RangeOut(BaseModel):
    days: int
    from_: str = Field(alias="from")  # midnight Eastern, `days - 1` days ago (ISO, UTC)
    to: str  # now
    from_date: str  # first Eastern day in the range (YYYY-MM-DD)
    to_date: str  # today (Eastern)
    time_zone: Literal["US Eastern"]
    today_from: str  # midnight Eastern today: where "today" starts


class TotalsOut(Measure):
    filter: Filter


class Tile(BaseModel):
    value: int | None
    filter: Filter


class MedianTile(Tile):
    sample: int  # resolved cases behind the median


class HeadlineOut(BaseModel):
    open: Tile  # every unresolved case, now (ignores the range)
    opened_today: Tile  # detected since midnight Eastern
    resolved_today: Tile  # resolved since midnight Eastern (same as the queue's Resolved today)
    median_resolve_minutes: MedianTile  # detection to resolution, cases detected in the range and resolved
    open_over_8h: Tile  # unresolved and detected 8h or more ago


class AgingBucket(BaseModel):
    key: Literal["under_2h", "2h_to_8h", "8h_to_24h", "over_24h"]
    label: str
    min_hours: int
    max_hours: int | None  # exclusive; None = no upper end
    count: int
    filter: Filter


class AgingOut(BaseModel):
    total: int
    buckets: list[AgingBucket]


class TypeBar(Measure):
    type: ExceptionType
    label: str
    filter: Filter


class GroupRow(Measure):
    """One bar: a carrier, route, city or customer segment, with its cases by type."""

    key: str  # stable within its list; "none" for "no route" / "no customer on file"
    label: str
    filter: Filter
    by_type: list[TypeBar]  # types with at least one case, most cases first
    carrier: CarrierRef | None = None  # by_carrier and by_route
    route: RouteInfo | None = None  # by_route
    city: str | None = None  # by_city
    state: str | None = None  # by_city
    segment: Segment | None = None  # by_segment


class CarrierBar(Measure):
    carrier: CarrierRef
    label: str
    filter: Filter


class TypeRow(Measure):
    type: ExceptionType
    label: str
    filter: Filter
    by_carrier: list[CarrierBar]  # every carrier, rate against that carrier's deliveries


class CausesOut(BaseModel):
    """Each list is sorted by rate_per_100, high to low; small samples after the others."""

    by_type: list[TypeRow]
    by_carrier: list[GroupRow]
    by_route: list[GroupRow]
    by_city: list[GroupRow]
    by_segment: list[GroupRow]


class WeekdayOut(BaseModel):
    weekday: int  # 0 = Monday
    label: str


class DaypartOut(BaseModel):
    key: Daypart
    label: str
    from_hour: int
    to_hour: int


class TimingCell(Measure):
    """Cases of one type and carrier detected on one weekday and time of day. `deliveries`
    are the carrier's orders placed on that weekday (all times of day)."""

    type: ExceptionType
    type_label: str
    carrier: CarrierRef | None
    weekday: int
    weekday_label: str
    daypart: Daypart
    daypart_label: str
    filter: Filter


class TimingOut(BaseModel):
    weekdays: list[WeekdayOut]
    dayparts: list[DaypartOut]
    cells: list[TimingCell]  # non-empty cells only, most cases first


class OutcomeBar(BaseModel):
    outcome: Outcome
    label: str
    count: int
    share: float  # % of the resolved cases
    filter: Filter


class OutcomeCount(BaseModel):
    outcome: Outcome
    label: str
    count: int


class TypeOutcomes(BaseModel):
    type: ExceptionType
    label: str
    exceptions: int  # detected in the range
    resolved: int  # ... and resolved since
    median_resolve_minutes: int | None
    outcomes: list[OutcomeCount]
    filter: Filter


class OutcomesOut(BaseModel):
    resolved: int  # cases detected in the range that are resolved now
    unresolved: int
    by_outcome: list[OutcomeBar]  # most common first
    by_type: list[TypeOutcomes]  # slowest median first


class PeakDaypart(BaseModel):
    key: Daypart
    label: str
    count: int
    filter: Filter


class Highlight(Measure):
    """A type of exception far more common in one place (or on one weekday) than elsewhere."""

    kind: Literal["group", "weekday"]
    dimension: Literal["carrier", "route", "city", "segment", "carrier_weekday"]
    key: str
    label: str
    type: ExceptionType
    type_label: str
    rest: Measure  # everything else: the other groups, or the carrier's other weekdays
    ratio: float | None  # rate here / rate in the rest; None = none at all in the rest
    summary: str  # one line for the dashboard
    filter: Filter
    carrier: CarrierRef | None = None  # kind "weekday"
    weekday: int | None = None
    weekday_label: str | None = None
    peak_daypart: PeakDaypart | None = None


class SummaryOut(BaseModel):
    generated_at: str
    range: RangeOut
    totals: TotalsOut  # cases detected and deliveries placed in the range
    headline: HeadlineOut
    aging: AgingOut
    causes: CausesOut
    timing: TimingOut
    outcomes: OutcomesOut
    highlights: list[Highlight]  # at most 5, most striking first


class CaseListOut(BaseModel):
    generated_at: str
    filter: Filter  # the filters applied
    count: int  # cases that match
    truncated: bool  # more than 500 matched; rows has the newest 500
    rows: list[QueueRowOut]  # newest detection first
