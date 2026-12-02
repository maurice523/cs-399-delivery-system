"""Request and response shapes of the customer-update API (routers/messages.py).
See app/exceptions/messages.py for the templates."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.exceptions.messages import MAX_LENGTH
from app.schemas import CaseOut, ExceptionStatus, ExceptionType, Outcome, StaffRef, WaitingOn


class DraftFieldsOut(BaseModel):
    """Everything the draft was built from: case data only. None where this template doesn't use it."""

    customer_name: str | None
    customer_kind: Literal["person", "business"] | None  # picks the salutation
    salutation: str  # "Hi Joanna," / "Hello Garden State Hardware team," / "Hello,"
    tracking_number: str
    type: ExceptionType
    status: ExceptionStatus
    waiting_on: WaitingOn | None
    outcome: Outcome | None
    next_step: str | None  # the sentence about what happens next (open and in-progress cases)
    eta: str | None  # the order's deadline, when the next step promises it (goods on their way, deadline ahead)
    owner_first_name: str | None  # in the sign-off; None: nobody owns the case yet


class DraftOut(BaseModel):
    """GET /api/exceptions/{id}/draft: a customer update to edit, then send with `version`."""

    exception_id: int
    version: int  # the case version the draft was built from; POST .../messages sends it back
    template_key: str  # e.g. "damaged.in_progress", "delay.waiting.customer", "refused.resolved.returned_to_sender"
    body: str
    fields: DraftFieldsOut
    max_length: int  # the longest body POST .../messages accepts
    generated_at: str


class MessageIn(BaseModel):
    """The update as the person edited it, and the version its draft was built from."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    body: str = Field(min_length=1, max_length=MAX_LENGTH)
    version: int = Field(ge=1)


class MessageOut(BaseModel):
    id: int
    exception_id: int
    body: str
    created_at: str
    staff: StaffRef  # who sent it


class MessageSentOut(BaseModel):
    """POST /api/exceptions/{id}/messages: the saved message and the case page after it
    (its timeline has the message; its version is one higher)."""

    message: MessageOut
    case: CaseOut
