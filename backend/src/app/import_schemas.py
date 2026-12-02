"""Response shapes of the CSV import (app/exceptions/imports.py, routers/imports.py)."""

from typing import Literal

from pydantic import BaseModel

from app.schemas import ExceptionStatus, ExceptionType, StaffRef, TicketCategory, SentimentStatus

ErrorCode = Literal[
    "wrong_columns",  # the row has more or fewer fields than the header
    "missing_tracking_number",
    "unknown_tracking_number",
    "unknown_source",  # empty, or not carrier_portal / cs_ticket
    "unknown_event_type",  # empty, or not in the source's list
    "bad_date",  # empty, not ISO 8601, or no time
    "future_date",
    "old_date",  # more than a year ago
    "text_too_long",  # note over 2000 characters
    "missing_category",  # a cs_ticket row without ticket_category
    "unknown_category",
    "missing_text",  # a cs_ticket row without the customer's words in note
    "category_not_allowed",  # ticket_category on a carrier row
    "fleet_order",  # a carrier event for an order our own drivers carry
    "duplicate_in_file",  # the same event or ticket as an earlier line
    "already_imported",  # the same event or ticket is already stored
    "conflict",  # the order's case kept changing while the row was saved (rare; upload again)
]


class RowErrorOut(BaseModel):
    line: int  # the line in the file (the header is line 1)
    tracking_number: str | None
    code: ErrorCode
    message: str


class ImportBatchOut(BaseModel):
    id: int
    filename: str
    created_at: str
    staff: StaffRef  # who uploaded it
    rows_ok: int  # rows saved
    rows_failed: int  # rows turned down
    events: int  # carrier events it added
    tickets: int  # tickets it added


class ImportedCaseOut(BaseModel):
    """A case the import opened or added to (type and status as they are after the import)."""

    exception_id: int
    order_id: int
    tracking_number: str
    type: ExceptionType
    type_label: str
    status: ExceptionStatus
    created: bool  # true: this import opened it; false: it was open already and got a new event or ticket
    lines: list[int]  # the file's lines that touched it


class ImportSentimentOut(BaseModel):
    """The imported tickets' sentiment, scored one after another after the rows were saved.
    `not_analyzed`: sentiment is off, or scoring stopped after a failure or the time budget
    (the case page's Analyze again sends them later)."""

    enabled: bool
    analyzed: int
    failed: int
    not_analyzed: int


class ImportReportOut(BaseModel):
    """POST /api/import/events. Every row is either imported or in `errors`."""

    batch: ImportBatchOut
    rows_total: int  # data rows in the file (blank lines don't count)
    rows_imported: int
    rows_rejected: int
    events_added: int  # carrier rows saved
    tickets_added: int  # ticket rows saved
    orders_completed: int  # contract orders closed by a carrier `delivered` event
    cases_created: int
    cases_updated: int  # cases open before the import that got a new event or ticket
    cases: list[ImportedCaseOut]
    errors: list[RowErrorOut]  # by line
    sentiment: ImportSentimentOut


class ImportBatchListOut(BaseModel):
    total: int
    batches: list[ImportBatchOut]  # newest first


class ImportedEventOut(BaseModel):
    id: int
    order_id: int
    tracking_number: str
    event_type: str
    label: str
    occurred_at: str
    note: str | None


class ImportedTicketOut(BaseModel):
    id: int
    order_id: int
    tracking_number: str
    exception_id: int
    category: TicketCategory
    customer_text: str
    created_at: str
    sentiment_status: SentimentStatus


class ImportBatchDetailOut(ImportBatchOut):
    """One import. `errors` is None for batches from before the rows turned down were
    kept (migration 0006), such as the seeded carrier files."""

    errors: list[RowErrorOut] | None
    imported_events: list[ImportedEventOut]
    imported_tickets: list[ImportedTicketOut]
