from datetime import datetime, timezone
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

OrderStatus = Literal["pending", "assigned", "out-for-delivery", "completed", "under-review"]
# The literals below mirror app/exceptions/constants.py (the database CHECKs the same lists).
DriverReason = Literal["nobody_home", "wrong_address", "damaged", "refused", "other"]
ExceptionType = Literal["delay", "failed_attempt", "wrong_address", "damaged", "refused", "missed_pickup", "other"]
ExceptionStatus = Literal["open", "in_progress", "waiting", "resolved"]
QueueView = Literal["mine", "unassigned", "all_open", "waiting", "resolved_today"]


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
    city: str = Field(min_length=2, max_length=100)
    package_description: str = Field(min_length=2, max_length=200)
    weight_kg: float = Field(gt=0, le=100)
    customer_id: int | None = Field(default=None, gt=0)  # a known customer, which gives the order its segment
    promised_by: AwareDatetime | None = None  # default: 5 PM Eastern on the next business day

    @field_validator("promised_by")
    @classmethod
    def deadline_in_future(cls, value: datetime | None) -> datetime | None:
        if value is not None and value <= datetime.now(timezone.utc):
            raise ValueError("promised_by must be in the future")
        return value


class IntakeOut(BaseModel):
    id: int
    tracking_number: str
    status: OrderStatus
    promised_by: str | None = None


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
    waiting_on: Literal["customer", "carrier"] | None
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
    outcome: str | None
    version: int  # send it back with any write to this case (step 3)
    score: int  # 0-100, the sum of the factors' points
    factors: list[FactorOut]  # every factor, in a fixed order
    chips: list[FactorOut]  # the top three that score, highest first


class QueueOut(BaseModel):
    view: QueueView
    generated_at: str
    counts: dict[QueueView, int]  # rows in every view, for the tabs
    rows: list[QueueRowOut]
