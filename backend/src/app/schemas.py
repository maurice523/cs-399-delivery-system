from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

OrderStatus = Literal["pending", "assigned", "out-for-delivery", "completed", "under-review"]
# The literals below mirror app/exceptions/constants.py (the database CHECKs the same lists).
DriverReason = Literal["nobody_home", "wrong_address", "damaged", "refused", "other"]
ExceptionType = Literal["delay", "failed_attempt", "wrong_address", "damaged", "refused", "missed_pickup", "other"]
ExceptionStatus = Literal["open", "in_progress", "waiting", "resolved"]
QueueView = Literal["mine", "unassigned", "all_open", "waiting", "resolved_today"]
WaitingOn = Literal["customer", "carrier"]
Outcome = Literal["redelivered", "delivered_late", "address_corrected", "reshipped", "returned_to_sender", "credited",
                  "no_action_needed"]
WorkAction = Literal["called_customer", "contacted_carrier", "contacted_driver", "scheduled_redelivery",
                     "requested_reship", "confirmed_address", "issued_credit", "note"]
StaffRole = Literal["manager", "dispatcher", "customer_service"]
TargetStatus = Literal["in_progress", "waiting", "resolved"]  # no change ever leads back to open
TicketCategory = Literal["delay", "failed_attempt", "wrong_address", "damaged", "other"]
SentimentStatus = Literal["none", "analyzed", "failed"]  # none: not sent to the model (yet, or sentiment is off)

# How far ahead a delivery deadline may be. The pending line sorts by deadline, so
# a far-future one would sit last for ever (the storefront's custom picker has the same bound).
MAX_PROMISE_DAYS = 30


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    role: str
    id: int
    name: str
    email: str


# --- Intake (the store) --------------------------------------------------------


class IntakeOrderIn(BaseModel):
    """What the store sends. Everything else (id, tracking number, status) is ours."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    customer_name: str = Field(min_length=2, max_length=100)
    customer_phone: str = Field(min_length=7, max_length=20, pattern=r"^[0-9 +()\-]+$")
    address: str = Field(min_length=5, max_length=200)
    # A city we serve (GET /api/intake/cities), any case; stored with its canonical spelling.
    # Anything else is turned down with 422 "We don't deliver to X yet".
    city: str = Field(min_length=2, max_length=100)
    package_description: str = Field(min_length=2, max_length=200)
    weight_kg: float = Field(gt=0, le=100)
    # A known customer, which gives the order its segment. Without one, the customer with the
    # same phone number, or a new occasional customer.
    customer_id: int | None = Field(default=None, gt=0)
    # Default: 5 PM Eastern on the next business day. At most MAX_PROMISE_DAYS ahead.
    promised_by: AwareDatetime | None = None

    @field_validator("customer_phone")
    @classmethod
    def phone_has_digits(cls, value: str) -> str:
        if sum(ch.isdigit() for ch in value) < 7:
            raise ValueError("customer_phone needs at least 7 digits")
        return value

    @field_validator("promised_by")
    @classmethod
    def deadline_in_range(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return value
        now = datetime.now(timezone.utc)
        if value <= now:
            raise ValueError("promised_by must be in the future")
        if value > now + timedelta(days=MAX_PROMISE_DAYS):
            raise ValueError(f"promised_by must be within {MAX_PROMISE_DAYS} days")
        return value


class IntakeOut(BaseModel):
    id: int
    tracking_number: str
    status: OrderStatus
    promised_by: str | None = None
    city: str  # the canonical spelling of the city sent
    state: str
    route_code: str
    carrier_kind: Literal["company", "contract"]  # contract: a partner carrier delivers it, never our drivers
    carrier_name: str
    customer_id: int  # the customer sent, or the one found or made from the phone number
    segment: Literal["key_account", "business", "occasional"]


class IntakeCityOut(BaseModel):
    """A city we deliver to, for the store's city picker. The store offers only "company" cities."""

    city: str
    state: str  # e.g. "NJ"
    route_code: str
    carrier_kind: Literal["company", "contract"]


class ServedCityOut(IntakeCityOut):
    """A city we deliver to, for staff: with who carries it."""

    carrier_name: str


class IntakeCustomerOut(BaseModel):
    """A customer the store can pick, so the order gets that customer's segment."""

    id: int
    name: str
    segment: Literal["key_account", "business", "occasional"]
    phone: str | None = None


# --- Manager -------------------------------------------------------------------


class OrderOut(BaseModel):
    id: int
    tracking_number: str
    customer_name: str
    customer_phone: str
    address: str
    city: str
    package_description: str
    weight_kg: float
    status: OrderStatus
    created_at: str
    updated_at: str
    driver_id: int | None = None  # who holds it now (assigned / out-for-delivery)
    driver_name: str | None = None
    last_attempt_at: str | None = None  # the most recent delivery attempt, if any
    last_outcome: str | None = None
    last_failure_reason: str | None = None
    last_attempt_driver_id: int | None = None
    last_attempt_driver_name: str | None = None


class DriverOut(BaseModel):
    id: int
    name: str
    email: str
    phone: str | None
    vehicle: str | None
    license_plate: str | None
    max_orders: int
    assigned_count: int
    out_count: int
    on_run: bool
    state: Literal["free", "full", "out", "returning"]


class AssignIn(BaseModel):
    driver_id: int


class AutoAssignOut(BaseModel):
    assigned: int


# --- Driver --------------------------------------------------------------------


class DriverOrderOut(BaseModel):
    id: int
    tracking_number: str
    customer_name: str
    customer_phone: str
    address: str
    city: str
    package_description: str
    weight_kg: float
    status: OrderStatus
    delivery_id: int | None = None  # set once the delivery has started
    started_at: str | None = None


class HistoryItemOut(BaseModel):
    delivery_id: int
    outcome: str
    failure_reason: str | None
    reason_code: DriverReason | None = None
    finished_at: str
    id: int
    tracking_number: str
    customer_name: str
    address: str
    city: str
    package_description: str


class DriverBoardOut(BaseModel):
    driver: DriverOut
    assigned: list[DriverOrderOut]
    out_for_delivery: list[DriverOrderOut]
    history: list[HistoryItemOut]


class ResultIn(BaseModel):
    """Delivered, or Not delivered with the reason picked from the dropdown (`reason_code`)
    and, optionally, the driver's own words (`reason`, typed or spoken)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    success: bool
    reason: str | None = Field(default=None, max_length=500)
    reason_code: DriverReason | None = None

    @model_validator(mode="after")
    def reason_code_only_when_not_delivered(self):
        if not self.success and self.reason_code is None:
            raise ValueError("reason_code is required when the delivery failed")
        if self.success and self.reason_code is not None:
            raise ValueError("reason_code is only for a failed delivery")
        return self


class ResetOut(BaseModel):
    orders: int
    counts: dict[str, int]


# --- Exception queue -----------------------------------------------------------


class FactorOut(BaseModel):
    """One part of the priority score, shown as a chip: `label +points`."""

    key: Literal["deadline", "delay", "segment", "severity", "driver_sentiment", "cs_sentiment"]
    label: str
    points: int
    max: int
    detail: str
    text: str | None = None  # sentiment factors: the words that were (or will be) analyzed
    scores: dict[str, float] | None = None  # sentiment factors: every label's score, once analyzed
    status: SentimentStatus | None = None  # sentiment factors with words: the analysis status


class StaffRef(BaseModel):
    id: int
    name: str


class CustomerRef(BaseModel):
    id: int | None  # None: an order not linked to a customer record (name from the order)
    name: str
    segment: Literal["key_account", "business", "occasional"] | None


class RouteRef(BaseModel):
    code: str
    carrier: str
    carrier_kind: Literal["company", "contract"]


class QueueRowOut(BaseModel):
    id: int
    order_id: int
    tracking_number: str
    order_status: OrderStatus
    type: ExceptionType
    status: ExceptionStatus
    waiting_on: WaitingOn | None
    waiting_since: str | None  # when it last went to waiting (waiting cases only)
    owner: StaffRef | None
    customer: CustomerRef
    route: RouteRef | None
    city: str
    state: str | None
    promised_by: str | None  # the delivery deadline
    detected_at: str
    detected_by: str  # the rule's name, or staff:<id>
    age_minutes: int  # since detection (until resolution, for resolved cases)
    resolved_at: str | None
    outcome: Outcome | None
    version: int  # send it back with any write to this case
    score: int  # 0-100, the sum of the factors' points
    factors: list[FactorOut]  # every factor, in a fixed order
    chips: list[FactorOut]  # the top three that score, highest first
    next_action: "NextActionOut"  # the recommended next action, short form


class QueueOut(BaseModel):
    view: QueueView
    generated_at: str
    counts: dict[QueueView, int]  # rows in every view, for the tabs
    rows: list[QueueRowOut]


class NextActionOut(BaseModel):
    rule: str  # which rule of the recommendations table produced it
    action: str


# --- Case workspace ---------------------------------------------------------------


class ActionPrefillOut(BaseModel):
    """The action form, filled in by a recommendation. Same fields as CaseActionIn, minus version."""

    action_type: WorkAction
    note: str | None
    status: TargetStatus | None
    outcome: Outcome | None
    waiting_on: WaitingOn | None


class AlternativeOut(BaseModel):
    action: str
    prefill: ActionPrefillOut


class RecommendationOut(BaseModel):
    """What to do next. Nothing happens until a person submits the action form."""

    rule: str  # e.g. "failed_attempt.first", "damaged.waiting_on_customer_over_4h", "delivered", "resolved"
    action: str
    why: str
    customer_update: bool  # the step includes a customer update: GET .../draft, then POST .../messages
    prefill: ActionPrefillOut | None  # None: nothing to submit (resolved, or waiting for something)
    alternatives: list[AlternativeOut]


class ActorOut(BaseModel):
    """Who did it. `staff` has an id and role; the others are labels."""

    kind: Literal["staff", "system", "driver", "carrier", "store", "customer_service", "import"]
    id: int | None
    name: str
    role: StaffRole | None = None


class TicketSentimentOut(BaseModel):
    """What the sentiment model made of one ticket. The case counts its most negative ticket."""

    status: SentimentStatus
    negativity: float | None  # 0-1, once analyzed
    label: str | None  # the top label, e.g. "negative"
    scores: dict[str, float] | None  # every label's score
    points: int  # what it gives the case's customer factor (0-10) if it is the most negative


class TimelineEntryOut(BaseModel):
    id: str  # "<source>:<row id>", unique within the timeline
    at: str
    source: Literal["event", "ticket", "action", "message"]
    kind: str  # event_type, ticket category, action_type, or "customer_update"
    title: str
    note: str | None  # event note, the customer's words, the action note, or the message body
    actor: ActorOut
    origin: Literal["driver_app", "store", "carrier_portal", "cs_ticket", "system"] | None  # events only
    from_status: ExceptionStatus | None  # actions that changed status
    to_status: ExceptionStatus | None
    imported_from: str | None  # the CSV file, for imported events and tickets
    sentiment: TicketSentimentOut | None = None  # tickets only


class DriverRef(BaseModel):
    id: int
    name: str


class CaseOrderOut(BaseModel):
    id: int
    tracking_number: str
    status: OrderStatus
    address: str
    city: str
    state: str | None
    package_description: str
    weight_kg: float
    created_at: str
    promised_by: str | None
    delivered_at: str | None  # completed orders: when the goods arrived
    driver: DriverRef | None  # who holds it now (assigned / out for delivery)


DispatchState = Literal["pending", "assigned", "out_for_delivery", "under_review", "completed", "contract_carrier"]


class DriverCountsOut(BaseModel):
    """The fleet right now: free + on_run + full = total."""

    total: int
    free: int  # can take orders now (services.is_free)
    on_run: int  # out on a run (Start delivery until Finish delivery)
    full: int  # not on a run, but holding max_orders orders


class OrderDispatchOut(BaseModel):
    """Where the case's order stands in dispatch, and a sentence saying so (services.order_dispatch)."""

    state: DispatchState  # contract_carrier: a contract carrier's order, never offered to the fleet, until completed
    driver: DriverRef | None  # assigned / out_for_delivery
    carrier: str | None  # the contract carrier's name
    position: int | None  # pending on the fleet: place in line (1 = the next order a free driver gets)
    drivers: DriverCountsOut | None  # pending on the fleet: the drivers' load now
    summary: str  # a short phrase, e.g. "waiting for a free driver (1st in line)"
    message: str  # the sentence the case page shows


class CustomerDetailOut(CustomerRef):
    phone: str | None


class OtherCaseOut(BaseModel):
    """Another case on the same order (earlier ones, usually resolved)."""

    id: int
    type: ExceptionType
    status: ExceptionStatus
    outcome: Outcome | None
    detected_at: str
    resolved_at: str | None


class CasePermissionsOut(BaseModel):
    """What the viewer may do on this case now. The backend enforces the same rules."""

    can_assign: bool  # POST .../assign
    can_take: bool  # can_assign, and the viewer isn't the owner already
    can_change_type: bool  # POST .../type
    can_reopen: bool  # a manager on a resolved case
    statuses: list[TargetStatus]  # status changes the viewer may submit with an action
    action_types: list[WorkAction]
    outcomes: list[Outcome]  # valid outcomes for resolving now (only the closing ones while the order is under review)
    can_analyze: bool  # POST .../analyze: sentiment is on and some words aren't analyzed (failed, or never sent)
    can_send_update: bool  # GET .../draft and POST .../messages (customer updates)
    # confirmed_address may carry a corrected address and city: dispatchers and managers, on an
    # unresolved case whose order is pending or held under review (not with a driver, not finished)
    can_correct_address: bool


class CaseSentimentOut(BaseModel):
    """Where the sentiment analysis of the case's words stands."""

    enabled: bool  # false: SENTIMENT_URL isn't set, nothing is analyzed
    driver: SentimentStatus | None  # None: no driver message
    customer: SentimentStatus | None  # the ticket that counts; None: no ticket
    tickets: dict[SentimentStatus, int]  # the case's tickets by analysis status


class CaseOut(QueueRowOut):
    """GET /api/exceptions/{id}, and the reply to every write on the case."""

    customer: CustomerDetailOut
    updated_at: str
    order: CaseOrderOut
    order_dispatch: OrderDispatchOut
    recommendation: RecommendationOut
    timeline: list[TimelineEntryOut]  # oldest first
    other_cases: list[OtherCaseOut]
    permissions: CasePermissionsOut
    sentiment: CaseSentimentOut
    generated_at: str


def _blank_to_none(value: str | None) -> str | None:
    return value or None


Note = Annotated[str | None, AfterValidator(_blank_to_none)]  # stripped; blank means no note


class AssignCaseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owner_id: int = Field(gt=0)  # a dispatcher or manager (GET /api/staff: can_own)
    version: int = Field(ge=1)  # the version you loaded


class CaseActionIn(BaseModel):
    """One submit of the action form: a work action, optionally with a status change."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action_type: WorkAction
    note: Note = Field(default=None, max_length=1000)
    status: TargetStatus | None = None
    outcome: Outcome | None = None  # required with status "resolved", refused otherwise
    waiting_on: WaitingOn | None = None  # required with status "waiting", refused otherwise
    # A corrected delivery address, with "confirmed_address" only, both together. The city must
    # be one we serve (GET /api/cities); the order's route and state follow it. Only on an order
    # that is pending or held under review (permissions.can_correct_address).
    address: str | None = Field(default=None, min_length=5, max_length=200)
    city: str | None = Field(default=None, min_length=2, max_length=100)
    version: int = Field(ge=1)

    @model_validator(mode="after")
    def fields_match_the_status(self):
        if (self.status == "resolved") != (self.outcome is not None):
            raise ValueError("outcome is required to resolve a case, and only then")
        if (self.status == "waiting") != (self.waiting_on is not None):
            raise ValueError("waiting_on is required to set a case waiting, and only then")
        if self.action_type == "note" and self.status is None and self.note is None:
            raise ValueError("a note needs some text")
        if (self.address is None) != (self.city is None):
            raise ValueError("a corrected address needs both address and city")
        if self.address is not None and self.action_type != "confirmed_address":
            raise ValueError("an address correction goes with confirmed_address")
        return self


class CaseTypeIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    type: ExceptionType
    note: Note = Field(default=None, max_length=500)  # why, added to the history line
    version: int = Field(ge=1)


class ConflictInfoOut(BaseModel):
    exception_id: int
    your_version: int
    current_version: int  # reload, or retry with this after reviewing
    updated_at: str
    seconds_ago: int
    updated_by: ActorOut  # from the newest history line; kind "system" for automatic updates
    last_action: dict | None  # {action_type, note} of that line


class VersionConflictOut(BaseModel):
    """409 on a case write when the case changed since you loaded it. Nothing was written."""

    detail: str  # e.g. "Dana updated this case 12s ago. Reload to see it."
    code: Literal["version_conflict"]
    conflict: ConflictInfoOut


class ErrorOut(BaseModel):
    """Every other error. 409s also carry `code`: "state" (the case or order is in the wrong
    state for this) or "changed" (a database rule refused a write made from a stale read)."""

    detail: str
    code: str | None = None


class TicketIn(BaseModel):
    """A customer-service ticket: the order, what kind of problem, and the customer's words."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    tracking_number: str = Field(min_length=1, max_length=40)  # case-insensitive, e.g. TRK-ABC123
    category: TicketCategory  # the case type it opens (or a delay case it attaches to takes)
    customer_text: str = Field(min_length=1, max_length=2000)  # what the customer said, for the sentiment model


class TicketOut(BaseModel):
    id: int
    order_id: int
    exception_id: int
    category: TicketCategory
    customer_text: str
    created_at: str
    staff: StaffRef | None  # who logged it (None: imported from CSV)
    sentiment: TicketSentimentOut


class TicketCreatedOut(BaseModel):
    """POST /api/tickets: the ticket and the case it belongs to, after the model has scored it
    (or failed to; then `ticket.sentiment.status` is "failed" and the case offers a retry)."""

    opened_case: bool  # true: the ticket opened a new case; false: it joined the order's open case
    ticket: TicketOut
    case: CaseOut


class StaffOut(BaseModel):
    id: int
    name: str
    email: str
    role: StaffRole
    can_own: bool  # dispatchers and managers: valid owner_id for POST .../assign
    open_cases: int  # open cases they own now


QueueRowOut.model_rebuild()
CaseOut.model_rebuild()
TicketCreatedOut.model_rebuild()
