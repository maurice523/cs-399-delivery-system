"""CSV import (FR-1): carrier portal events and customer-service tickets from a file.

The manager uploads one file (POST /api/import/events). Its header names these
columns, in any order (extra columns are ignored):

    tracking_number,source,event_type,occurred_at,note,ticket_category

- `source` is `carrier_portal` or `cs_ticket`.
- `carrier_portal` rows: `event_type` from constants.EVENT_TYPES["carrier_portal"],
  an optional `note`, no `ticket_category`. Only for orders on a contract
  carrier's route: fleet orders' events come from the driver app.
- `cs_ticket` rows: `event_type` `customer_contact` or `customer_complaint`, the
  customer's words in `note` (1-2000 characters), and a `ticket_category`.
- No row changes an order's deadline (`promised_by`): it is the customer's
  promise. A `delay_reported` with a new ETA in its note opens or updates the
  case, and the delay shows in the case's score instead. Rows name a tracking
  number, so they inherit the order's route; no route or city columns.
- `occurred_at`: ISO 8601 with a time, e.g. 2026-11-30T14:05:00Z. Without an
  offset it is read as US Eastern (the company's clock). Not in the future (5
  minutes of clock slack), not more than a year ago.

Each row is checked on its own; good rows are imported, bad ones come back with
their line number, a code and a reason. Whole-file problems (too big, not UTF-8
text, a column missing, no rows, too many rows) refuse the file: nothing is saved.

Idempotent: a carrier event is the same event when the order, event type and
time match one already stored; a ticket is the same ticket when the order, time
and words match. Such a row is turned down (`already_imported`), so uploading
the same file twice adds nothing the second time. A repeat within one file is
turned down too (`duplicate_in_file`).

Writes, so that a bad row never undoes a good one and a crash leaves a
consistent state:
1. The batch row first (import_batches), holding the rows already turned down.
2. One guarded batch per good row, in file order: its event or ticket, its case
   writes (open a case, or attach to the order's open one: the same plans and
   guards as live signals, cases.py), and rows_ok + 1. Rows are independent: a
   guard that fails (the case changed, or the same row was just imported by
   another upload) rolls back only that row, which is read again and planned
   again, up to 3 times. So rows_ok is always exactly the rows saved, even if
   the import stops halfway; uploading the file again then adds only the rest.
3. Then the sentiment model scores the imported tickets, one call after another,
   each with its own timeout (analysis.score_ticket).

The SQL that only the import uses lives here, like analytics.py's.
"""

import csv
import io
import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app import repo, sentiment
from app.db import Database, DatabaseConflict, Stmt, to_iso
from app.exceptions import analysis, cases, detect
from app.exceptions.constants import EVENT_LABELS, EVENT_TYPES, TICKET_CATEGORIES, TYPE_LABELS
from app.exceptions.tickets import normalize_tracking
from app.local_time import EST, parse_iso, zone_at

COLUMNS = ("tracking_number", "source", "event_type", "occurred_at", "note", "ticket_category")
SOURCES = ("carrier_portal", "cs_ticket")
MAX_BYTES = 256 * 1024  # a day's carrier file is a few kilobytes
MAX_ROWS = 500  # one small batch per row: about a thousand D1 round trips at most
MAX_TEXT = 2000  # same as a ticket typed into the app (and the sentiment service's limit)
MAX_FILENAME = 120
FUTURE_SLACK = timedelta(minutes=5)  # the sender's clock may run a little ahead
MAX_AGE = timedelta(days=365)
ATTEMPTS = 3  # same as a ticket or a driver's report: re-read and re-plan when a guard fails
SENTIMENT_BUDGET_SECONDS = 60.0  # after this, the rest stay "not analyzed" (Analyze again on the case)


class FileRejected(Exception):
    """The file as a whole can't be imported (422, or 413 when too big). Nothing was saved."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


@dataclass
class Row:
    """A row that passed every check: ready to write."""

    line: int
    tracking_number: str
    source: str
    event_type: str
    occurred_at: str  # ISO, UTC
    note: str | None
    category: str | None
    order: dict


def error(line: int, tracking_number: str | None, code: str, message: str) -> dict:
    return {"line": line, "tracking_number": tracking_number or None, "code": code, "message": message}


def clean_filename(name: str | None) -> str:
    """The uploaded file's name without any folder, for the import history."""
    name = (name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    return name[:MAX_FILENAME] or "upload.csv"


# --- Reading the file ------------------------------------------------------------------------------


def read_records(data: bytes) -> tuple[int, list[tuple[int, dict | None, int]]]:
    """The file's data rows as (line, {column: value} or None if the row has the
    wrong number of fields, how many fields it has), after the header, skipping
    blank lines. Returns (number of header fields, rows). Raises FileRejected."""
    if len(data) > MAX_BYTES:
        raise FileRejected(f"The file is too big: at most {MAX_BYTES // 1024} KB", 413)
    try:
        text = data.decode("utf-8-sig")  # Excel adds a byte-order mark
    except UnicodeDecodeError:
        raise FileRejected("The file isn't UTF-8 text. Save it as CSV (UTF-8) and try again.") from None
    if "\x00" in text:
        raise FileRejected("The file isn't a text file. Save it as CSV (UTF-8) and try again.")

    reader = csv.reader(io.StringIO(text, newline=""))
    header: list[str] | None = None
    rows: list[tuple[int, dict | None, int]] = []
    previous_end = 0
    try:
        for record in reader:
            line, previous_end = previous_end + 1, reader.line_num  # a quoted field can span lines
            if not any(cell.strip() for cell in record):
                continue
            if header is None:
                header = [cell.strip().lower() for cell in record]
                continue
            if len(record) != len(header):
                rows.append((line, None, len(record)))
            else:
                rows.append((line, dict(zip(header, record)), len(record)))
            if len(rows) > MAX_ROWS:
                raise FileRejected(f"The file has more than {MAX_ROWS} rows. Split it into smaller files.")
    except csv.Error as exc:
        raise FileRejected(f"Line {reader.line_num}: the CSV can't be read ({exc})") from None

    if header is None:
        raise FileRejected("The file is empty")
    missing = [c for c in COLUMNS if c not in header]
    if missing:
        raise FileRejected(f"The header is missing {', '.join(missing)}. Expected: {','.join(COLUMNS)}")
    repeated = sorted({c for c in header if c and header.count(c) > 1})
    if repeated:
        raise FileRejected(f"The header names {', '.join(repeated)} more than once")
    if not rows:
        raise FileRejected("The file has a header but no rows")
    return len(header), rows


def parse_when(value: str, now: datetime) -> tuple[str | None, tuple[str, str] | None]:
    """occurred_at -> (ISO UTC time, None), or (None, (code, message))."""
    value = value.strip()
    example = "use ISO 8601 with a time, e.g. 2026-11-30T14:05:00Z"
    if not value:
        return None, ("bad_date", f"occurred_at is empty: {example}")
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError:
        return None, ("bad_date", f"occurred_at {value!r} isn't a date and time: {example}")
    if "T" not in value.upper() and " " not in value:
        return None, ("bad_date", f"occurred_at {value!r} has no time: {example}")
    if moment.tzinfo is None:  # a wall-clock time: the company's (US Eastern)
        moment = moment.replace(tzinfo=zone_at(moment.replace(tzinfo=EST)))
    moment = moment.astimezone(timezone.utc).replace(microsecond=0)
    if moment > now + FUTURE_SLACK:
        return None, ("future_date", f"occurred_at {to_iso(moment)} is in the future")
    if moment < now - MAX_AGE:
        return None, ("old_date", f"occurred_at {to_iso(moment)} is more than a year ago")
    return to_iso(moment), None


def check_row(line: int, cells: dict, orders: dict[str, dict], now: datetime) -> tuple[Row | None, dict | None]:
    """One row's own checks, in column order; the first problem is the one reported.
    `orders` maps tracking numbers (upper case) to their order. Duplicates are checked later."""
    tracking = normalize_tracking(cells["tracking_number"])
    if not tracking:
        return None, error(line, None, "missing_tracking_number", "tracking_number is empty")
    order = orders.get(tracking)
    if order is None:
        return None, error(line, tracking, "unknown_tracking_number", f"No order with tracking number {tracking}")

    source = cells["source"].strip().lower()
    if source not in SOURCES:
        shown = f"Unknown source {cells['source'].strip()!r}" if source else "source is empty"
        return None, error(line, tracking, "unknown_source", f"{shown}: use {' or '.join(SOURCES)}")

    event_type = cells["event_type"].strip().lower()
    if event_type not in EVENT_TYPES[source]:
        shown = f"Unknown event type {cells['event_type'].strip()!r}" if event_type else "event_type is empty"
        return None, error(line, tracking, "unknown_event_type",
                           f"{shown} for {source}: use one of {', '.join(EVENT_TYPES[source])}")

    occurred_at, problem = parse_when(cells["occurred_at"], now)
    if problem:
        return None, error(line, tracking, *problem)

    note = cells["note"].strip() or None
    category = cells["ticket_category"].strip().lower() or None
    if note and len(note) > MAX_TEXT:
        return None, error(line, tracking, "text_too_long", f"note is longer than {MAX_TEXT} characters")
    if source == "cs_ticket":
        if category is None:
            return None, error(line, tracking, "missing_category",
                               f"A cs_ticket row needs a ticket_category: {', '.join(TICKET_CATEGORIES)}")
        if category not in TICKET_CATEGORIES:
            return None, error(line, tracking, "unknown_category",
                               f"Unknown ticket_category {category!r}: use one of {', '.join(TICKET_CATEGORIES)}")
        if note is None:
            return None, error(line, tracking, "missing_text", "A cs_ticket row needs the customer's words in note")
    else:
        if category is not None:
            return None, error(line, tracking, "category_not_allowed",
                               "ticket_category is only for cs_ticket rows; leave it empty for carrier events")
        if order["carrier_kind"] != "contract":
            route = f" (route {order['route_code']})" if order["route_code"] else ""
            return None, error(line, tracking, "fleet_order",
                               f"{tracking} is carried by the company fleet{route}: its events come from the driver"
                               " app, not a carrier file")
    return Row(line, tracking, source, event_type, occurred_at, note, category, order), None


def row_key(row: Row) -> tuple:
    """What makes two rows the same event or ticket (the idempotency rule)."""
    if row.source == "cs_ticket":
        return ("ticket", row.order["id"], row.occurred_at, row.note)
    return ("event", row.order["id"], row.event_type, row.occurred_at)


# --- Reads -----------------------------------------------------------------------------------------


async def orders_by_tracking(db: Database, tracking_numbers: set[str]) -> dict[str, dict]:
    """The orders behind these tracking numbers, with their route's carrier. One
    statement whatever the count (json_each: D1 allows only 100 bound parameters)."""
    rows = await db.all(
        "SELECT o.id, o.tracking_number, o.status, o.promised_by, r.code AS route_code,"
        " c.name AS carrier_name, c.kind AS carrier_kind"
        " FROM orders o LEFT JOIN routes r ON r.id = o.route_id LEFT JOIN carriers c ON c.id = r.carrier_id"
        " WHERE o.tracking_number IN (SELECT value FROM json_each(?))",
        (json.dumps(sorted(tracking_numbers)),),
    )
    return {row["tracking_number"].upper(): row for row in rows}


async def stored_keys(db: Database, order_ids: set[int]) -> dict[tuple, dict]:
    """row_key -> where it came from, for the carrier events and tickets already stored on these orders."""
    ids = json.dumps(sorted(order_ids))
    events = await db.all(
        "SELECT se.order_id, se.event_type, se.occurred_at, b.filename FROM shipment_events se"
        " LEFT JOIN import_batches b ON b.id = se.imported_batch_id"
        " WHERE se.source = 'carrier_portal' AND se.order_id IN (SELECT value FROM json_each(?))",
        (ids,),
    )
    tickets = await db.all(
        "SELECT t.order_id, t.created_at, t.customer_text, b.filename FROM tickets t"
        " LEFT JOIN import_batches b ON b.id = t.imported_batch_id"
        " WHERE t.order_id IN (SELECT value FROM json_each(?))",
        (ids,),
    )
    keys = {("event", e["order_id"], e["event_type"], e["occurred_at"]): e for e in events}
    keys.update({("ticket", t["order_id"], t["created_at"], t["customer_text"]): t for t in tickets})
    return keys


async def is_stored(db: Database, row: Row) -> bool:
    return bool(await db.first(f"SELECT 1 AS found WHERE {_STORED_SQL[row.source]}", _stored_params(row)))


_STORED_SQL = {
    "carrier_portal": "EXISTS (SELECT 1 FROM shipment_events WHERE order_id = ? AND source = 'carrier_portal'"
                      " AND event_type = ? AND occurred_at = ?)",
    "cs_ticket": "EXISTS (SELECT 1 FROM tickets WHERE order_id = ? AND created_at = ? AND customer_text = ?)",
}


def _stored_params(row: Row) -> tuple:
    return row_key(row)[1:]


def already_imported(line: int, tracking: str, stored: dict) -> dict:
    where = f"from {stored['filename']}" if stored.get("filename") else "in the order's history"
    return error(line, tracking, "already_imported", f"Already imported ({where})")


# --- Writes ----------------------------------------------------------------------------------------


def insert_batch(staff_id: int, filename: str, rows_failed: int, errors: list[dict], now: str) -> Stmt:
    return Stmt(
        "INSERT INTO import_batches (staff_id, filename, rows_ok, rows_failed, created_at, errors)"
        " VALUES (?, ?, 0, ?, ?, ?)",
        (staff_id, filename, rows_failed, now, json.dumps(errors)),
    )


def count_ok(batch_id: int) -> Stmt:
    return Stmt("UPDATE import_batches SET rows_ok = rows_ok + 1 WHERE id = ?", (batch_id,))


def record_failure(batch_id: int, errors: list[dict]) -> Stmt:
    return Stmt("UPDATE import_batches SET rows_failed = rows_failed + 1, errors = ? WHERE id = ?",
                (json.dumps(errors), batch_id))


def insert_imported_event(row: Row, batch_id: int) -> Stmt:
    return Stmt(
        "INSERT INTO shipment_events (order_id, source, event_type, occurred_at, note, imported_batch_id)"
        " VALUES (?, 'carrier_portal', ?, ?, ?, ?)",
        (row.order["id"], row.event_type, row.occurred_at, row.note, batch_id),
    )


@dataclass
class Batch:
    id: int
    filename: str


async def plan_carrier_event(db: Database, batch: Batch, row: Row, now: str) -> tuple[list[Stmt], list[Stmt], dict]:
    """A carrier event: the event, and what it does to the order's case (detect.carrier_event),
    as for a live signal. A `delivered` event closes a contract order still pending, and is
    logged on its open case with how late it was (cases.delivered)."""
    order_id = row.order["id"]
    carrier = row.order["carrier_name"] or "The carrier"
    label = EVENT_LABELS.get(row.event_type, row.event_type)
    guards = [repo.require(f"NOT {_STORED_SQL['carrier_portal']}", _stored_params(row))]
    writes = [insert_imported_event(row, batch.id)]
    effect = {"case": None, "opened": False, "order_completed": False}

    detection = detect.carrier_event(row.event_type)
    if detection is None and row.event_type != "delivered":
        return guards, writes, effect
    case = await repo.open_case_for_order(db, order_id)

    if detection is not None:
        case_type, rule = detection
        said = f"{carrier} reported {label.lower()}" + (f": {row.note}" if row.note else "")
        if case is None:
            guards.append(repo.require_no_open_case(order_id))
            writes += repo.open_case(order_id, case_type, rule, f"Opened by rule {rule}: {said} ({batch.filename})", now)
            effect.update(opened=True)
        else:
            new_type = detect.attached_type(case["type"], case_type)
            guards.append(repo.require_exception_version(case["id"], case["version"]))
            writes += [
                repo.update_case(case["id"], now, **({"type": new_type} if new_type != case["type"] else {})),
                repo.add_case_action(case["id"], None, "event_added", f"{said} ({batch.filename})", now),
            ]
            if new_type != case["type"]:
                writes.append(repo.add_case_action(
                    case["id"], None, "type_changed", f"Type changed from {case['type']} to {new_type} by rule {rule}",
                    now))
            effect.update(case=case["id"])
        return guards, writes, effect

    # delivered
    order = await repo.get_order(db, order_id)
    if order["status"] == "pending":  # a contract carrier's order: pending until it arrives
        guards.append(repo.require_order_status(order_id, "pending"))
        writes.append(repo.set_order_status(order_id, "completed", now))
        effect.update(order_completed=True)
    case_guards, case_writes = cases.delivered(order, case, parse_iso(row.occurred_at), now)
    guards += case_guards
    writes += case_writes
    if case is not None:
        effect.update(case=case["id"])
    return guards, writes, effect


async def plan_ticket(db: Database, batch: Batch, row: Row, now: str) -> tuple[list[Stmt], list[Stmt], dict]:
    """A customer-service ticket: joins the order's open case or opens one (cases.customer_ticket),
    with no staff id (the system's history lines) and the file's time as the ticket's time."""
    order_id = row.order["id"]
    case = await repo.open_case_for_order(db, order_id)
    guards, writes = cases.customer_ticket(order_id, case, row.category, row.note, None, now,
                                           imported_batch_id=batch.id, ticket_at=row.occurred_at)
    guards = [repo.require(f"NOT {_STORED_SQL['cs_ticket']}", _stored_params(row)), *guards]
    return guards, writes, {"case": case["id"] if case else None, "opened": case is None, "order_completed": False}


async def write_row(db: Database, batch: Batch, row: Row, now: str) -> tuple[dict | None, dict | None]:
    """Save one row in its own batch. Returns (what it did, None) or (None, the row's error)."""
    plan = plan_ticket if row.source == "cs_ticket" else plan_carrier_event
    for attempt in range(ATTEMPTS):
        guards, writes, effect = await plan(db, batch, row, now)
        stmts = [*guards, *writes, count_ok(batch.id)]
        try:
            results = await db.batch(stmts)
        except DatabaseConflict:
            # Either another upload just saved this same row, or the order's case changed.
            if await is_stored(db, row):
                return None, error(row.line, row.tracking_number, "already_imported",
                                   "Already imported (by an upload running at the same time)")
            if attempt == ATTEMPTS - 1:
                return None, error(row.line, row.tracking_number, "conflict",
                                   "The order's case kept changing while this row was saved; upload the file again")
            continue
        if row.source == "cs_ticket":
            effect["ticket"] = next(r.last_row_id for s, r in zip(stmts, results)
                                    if s.sql.startswith("INSERT INTO tickets"))
            effect["case"] = (await repo.get_ticket(db, effect["ticket"]))["exception_id"]
        elif effect["opened"]:
            case = await repo.open_case_for_order(db, row.order["id"])  # just opened; its id wasn't known
            effect["case"] = case["id"] if case else None
        return effect, None
    raise AssertionError("unreachable")


# --- The whole import ------------------------------------------------------------------------------


async def import_file(db: Database, staff_id: int, filename: str, data: bytes, moment: datetime) -> dict:
    """Check every row, save the good ones, score the tickets. Returns the import report
    (see import_schemas.ImportReportOut). Raises FileRejected for a file that can't be read."""
    now = to_iso(moment)
    filename = clean_filename(filename)
    width, records = read_records(data)

    orders = await orders_by_tracking(
        db, {normalize_tracking(cells["tracking_number"]) for _, cells, _ in records if cells})
    errors: list[dict] = []
    good: list[Row] = []
    for line, cells, fields in records:
        if cells is None:
            errors.append(error(line, None, "wrong_columns",
                                f"The row has {fields} fields; the header has {width}. Check the commas and quotes."))
            continue
        row, problem = check_row(line, cells, orders, moment)
        if problem:
            errors.append(problem)
        else:
            good.append(row)

    stored = await stored_keys(db, {row.order["id"] for row in good}) if good else {}
    seen: dict[tuple, int] = {}
    ready: list[Row] = []
    for row in good:
        key = row_key(row)
        if key in seen:
            errors.append(error(row.line, row.tracking_number, "duplicate_in_file", f"Same as line {seen[key]}"))
        elif key in stored:
            errors.append(already_imported(row.line, row.tracking_number, stored[key]))
        else:
            seen[key] = row.line
            ready.append(row)
    errors.sort(key=lambda e: e["line"])

    result = await db.batch([insert_batch(staff_id, filename, len(errors), errors, now)])
    batch = Batch(result[0].last_row_id, filename)

    done: list[tuple[Row, dict]] = []
    for row in ready:
        effect, problem = await write_row(db, batch, row, now)
        if problem:
            errors.append(problem)
            errors.sort(key=lambda e: e["line"])
            await db.batch([record_failure(batch.id, errors)])
        else:
            done.append((row, effect))

    ticket_ids = [effect["ticket"] for row, effect in done if row.source == "cs_ticket"]
    scored = await score_tickets(db, ticket_ids)
    return await report(db, batch.id, len(records), done, errors, scored)


async def score_tickets(db: Database, ticket_ids: list[int]) -> dict:
    """Score the imported tickets one after another, each call with its own timeout.

    The first failure stops the rest (the service is likely down or cold, and each
    further call could wait the full timeout), as does the overall budget. Those left
    stay "none": the case page's Analyze again sends them later.
    """
    summary = {"enabled": sentiment.enabled(), "analyzed": 0, "failed": 0, "not_analyzed": 0}
    if not summary["enabled"]:
        summary["not_analyzed"] = len(ticket_ids)
        return summary
    deadline = time.monotonic() + SENTIMENT_BUDGET_SECONDS
    stopped = False
    for ticket_id in ticket_ids:
        if stopped:
            summary["not_analyzed"] += 1
            continue
        status = await analysis.score_ticket(db, ticket_id)
        if status == "analyzed":
            summary["analyzed"] += 1
        elif status == "failed":
            summary["failed"] += 1
            stopped = True
        else:
            summary["not_analyzed"] += 1
        stopped = stopped or time.monotonic() > deadline
    return summary


async def report(db: Database, batch_id: int, rows_total: int, done: list[tuple[Row, dict]], errors: list[dict],
                 scored: dict) -> dict:
    """The import report: counts, the cases opened or updated (with the lines that touched each), the errors."""
    touched: dict[int, dict] = {}
    for row, effect in done:
        if effect["case"] is None:
            continue
        entry = touched.setdefault(effect["case"], {"created": False, "lines": []})
        entry["created"] = entry["created"] or effect["opened"]
        entry["lines"].append(row.line)
    case_rows = await db.all(
        "SELECT e.id, e.order_id, e.type, e.status, o.tracking_number FROM exceptions e"
        " JOIN orders o ON o.id = e.order_id WHERE e.id IN (SELECT value FROM json_each(?)) ORDER BY e.id",
        (json.dumps(sorted(touched)),),
    ) if touched else []
    case_list = [
        {"exception_id": c["id"], "order_id": c["order_id"], "tracking_number": c["tracking_number"],
         "type": c["type"], "type_label": TYPE_LABELS[c["type"]], "status": c["status"],
         "created": touched[c["id"]]["created"], "lines": touched[c["id"]]["lines"]}
        for c in case_rows
    ]
    return {
        "batch": await get_batch(db, batch_id),
        "rows_total": rows_total,
        "rows_imported": len(done),
        "rows_rejected": len(errors),
        "events_added": sum(1 for row, _ in done if row.source == "carrier_portal"),
        "tickets_added": sum(1 for row, _ in done if row.source == "cs_ticket"),
        "orders_completed": sum(1 for _, effect in done if effect["order_completed"]),
        "cases_created": sum(1 for c in case_list if c["created"]),
        "cases_updated": sum(1 for c in case_list if not c["created"]),
        "cases": case_list,
        "errors": errors,
        "sentiment": scored,
    }


# --- The import history ----------------------------------------------------------------------------

_BATCH_SQL = (
    "SELECT b.*, s.name AS staff_name,"
    " (SELECT COUNT(*) FROM shipment_events se WHERE se.imported_batch_id = b.id) AS events,"
    " (SELECT COUNT(*) FROM tickets t WHERE t.imported_batch_id = b.id) AS tickets"
    " FROM import_batches b LEFT JOIN staff s ON s.id = b.staff_id"
)


def batch_out(row: dict) -> dict:
    return {
        "id": row["id"],
        "filename": row["filename"],
        "created_at": row["created_at"],
        "staff": {"id": row["staff_id"], "name": row["staff_name"]},
        "rows_ok": row["rows_ok"],
        "rows_failed": row["rows_failed"],
        "events": row["events"],
        "tickets": row["tickets"],
    }


async def list_batches(db: Database, limit: int) -> dict:
    """The import history, newest first."""
    rows = await db.all(f"{_BATCH_SQL} ORDER BY b.created_at DESC, b.id DESC LIMIT ?", (limit,))
    total = (await db.first("SELECT COUNT(*) AS n FROM import_batches"))["n"]
    return {"total": total, "batches": [batch_out(row) for row in rows]}


async def get_batch(db: Database, batch_id: int) -> dict | None:
    row = await db.first(f"{_BATCH_SQL} WHERE b.id = ?", (batch_id,))
    return batch_out(row) if row else None


async def batch_detail(db: Database, batch_id: int) -> dict | None:
    """One import: its counts, the rows it turned down (None for batches from before
    errors were kept, such as the seeded ones), and the events and tickets it added."""
    row = await db.first(f"{_BATCH_SQL} WHERE b.id = ?", (batch_id,))
    if row is None:
        return None
    events = await db.all(
        "SELECT se.id, se.order_id, o.tracking_number, se.event_type, se.occurred_at, se.note"
        " FROM shipment_events se JOIN orders o ON o.id = se.order_id"
        " WHERE se.imported_batch_id = ? ORDER BY se.id",
        (batch_id,),
    )
    tickets = await db.all(
        "SELECT t.id, t.order_id, o.tracking_number, t.exception_id, t.category, t.customer_text, t.created_at,"
        " t.sentiment_status FROM tickets t JOIN orders o ON o.id = t.order_id"
        " WHERE t.imported_batch_id = ? ORDER BY t.id",
        (batch_id,),
    )
    return {
        **batch_out(row),
        "errors": json.loads(row["errors"]) if row["errors"] is not None else None,
        "imported_events": [{**e, "label": EVENT_LABELS.get(e["event_type"], e["event_type"])} for e in events],
        "imported_tickets": tickets,
    }
