from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

OrderStatus = Literal["pending", "assigned", "out-for-delivery", "completed", "under-review"]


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


class IntakeOut(BaseModel):
    id: int
    tracking_number: str
    status: OrderStatus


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
    model_config = ConfigDict(str_strip_whitespace=True)

    success: bool
    reason: str | None = Field(default=None, max_length=500)


class ResetOut(BaseModel):
    orders: int
    counts: dict[str, int]
