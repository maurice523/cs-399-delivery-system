"""CSV import (POST /api/import/events, GET /api/import/batches): who may import, the
two ways to send a file, whole-file checks, every row check, the sample files, the
idempotency rule, rows that fail or stop halfway, sentiment after the batch, and
imports racing a live signal on the same order."""

import csv
import io
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from app import repo as real_repo
from app.auth import User
from app.db import ConflictError, DatabaseConflict, to_iso
from app.exceptions import import_samples, imports
from app.exceptions import tickets as ticket_module
from tests.conftest import TEST_PASSWORD
from tests.sync import repo, run, sync_db

HEADER = ",".join(imports.COLUMNS)

# Fixed by the seed (seed_data): contract-carrier orders on their way with no case...
EASTON = "TRK-TUXK3S"  # Keystone, PA-3, key account
CAMDEN = "TRK-R6QKJB"  # Tri-State, NJ-12
BROOKLYN = "TRK-XVRTS7"  # Tri-State, NY-2
WILMINGTON = "TRK-JSS44U"  # Keystone, DE-1
# ...open cases...
CHERRY_HILL = "TRK-9739SC"  # Tri-State delay, open
DOVER = "TRK-VSDS2V"  # Keystone delay, waiting on the customer
ALLENTOWN = "TRK-DSS5DG"  # Keystone damaged, open, order completed
# ...and live demo orders, carried by our own drivers.
FLEET = "TRK-NT5BFX"
FLEET_2 = "TRK-U6DX7M"


def log_in(client, email):
    assert client.post("/api/auth/login", json={"email": email, "password": TEST_PASSWORD}).status_code == 200
    return client


@pytest.fixture
def jamal(db, make_client):
    return log_in(make_client(db), "jamal@demo.test")


def ago(minutes: float) -> str:
    return to_iso(datetime.now(timezone.utc) - timedelta(minutes=minutes))


def csv_text(*rows) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(imports.COLUMNS)
    writer.writerows(rows)
    return out.getvalue()


def event_row(tracking, event_type="in_transit", minutes=30, note="", category=""):
    return (tracking, "carrier_portal", event_type, ago(minutes), note, category)


def ticket_row(tracking, text="Where is my order?", category="delay", minutes=20, event_type="customer_contact"):
    return (tracking, "cs_ticket", event_type, ago(minutes), text, category)


def upload(client, text: str | bytes, filename="carrier.csv", raw=False):
    data = text.encode() if isinstance(text, str) else text
    if raw:
        return client.post(f"/api/import/events?filename={filename}", content=data, headers={"Content-Type": "text/csv"})
    return client.post("/api/import/events", files={"file": (filename, data, "text/csv")})


def imported(client, text, **kwargs) -> dict:
    response = upload(client, text, **kwargs)
    assert response.status_code == 201, response.text
    return response.json()


def order_of(db, tracking):
    return repo.get_order_by_tracking(db, tracking)


def open_case(db, tracking):
    return repo.open_case_for_order(db, order_of(db, tracking)["id"])


def count(db, sql, params=()):
    return sync_db(db).first(f"SELECT COUNT(*) AS n FROM ({sql})", params)["n"]


def manager_id(db):
    return sync_db(db).first("SELECT id FROM staff WHERE role = 'manager'")["id"]


def import_now(db, text, filename="direct.csv"):
    """The import without HTTP (for threads and monkeypatched failures)."""
    return run(imports.import_file(db, manager_id(db), filename, text.encode(), datetime.now(timezone.utc)))


# --- Who may import ------------------------------------------------------------------------------


@pytest.mark.parametrize("email,status", [
    ("jamal@demo.test", 201),
    ("dana@demo.test", 403),  # dispatchers work cases
    ("lena@demo.test", 403),  # customer service types tickets into the app instead
    ("driver1@demo.test", 403),
])
def test_only_the_manager_may_import(db, make_client, email, status):
    client = log_in(make_client(db), email)
    assert upload(client, csv_text(event_row(EASTON))).status_code == status
    assert client.get("/api/import/batches").status_code == (200 if status == 201 else 403)
    assert client.get("/api/import/samples/good").status_code == (200 if status == 201 else 403)
    events = count(db, "SELECT id FROM shipment_events WHERE imported_batch_id IN"
                       " (SELECT id FROM import_batches WHERE filename = 'carrier.csv')")
    assert events == (1 if status == 201 else 0)


def test_importing_needs_a_login(db, make_client):
    assert upload(make_client(db), csv_text(event_row(EASTON))).status_code == 401


# --- Sending the file ----------------------------------------------------------------------------


def test_a_form_upload_keeps_the_files_name(jamal):
    body = imported(jamal, csv_text(event_row(EASTON)), filename="C:\\exports\\keystone-dec-2.csv")
    assert body["batch"]["filename"] == "keystone-dec-2.csv"  # the folder is dropped
    assert (body["rows_imported"], body["rows_rejected"]) == (1, 0)


def test_a_raw_csv_body_works_too(jamal):
    body = imported(jamal, csv_text(event_row(EASTON)), filename="tri-state.csv", raw=True)
    assert body["batch"]["filename"] == "tri-state.csv" and body["rows_imported"] == 1


def test_a_raw_body_without_a_name_gets_one(jamal):
    response = jamal.post("/api/import/events", content=csv_text(event_row(EASTON)).encode(),
                          headers={"Content-Type": "text/csv"})
    assert response.status_code == 201 and response.json()["batch"]["filename"] == "upload.csv"


def test_other_content_types_are_refused(jamal):
    response = jamal.post("/api/import/events", json={"csv": "x"})
    assert response.status_code == 415


def test_a_form_without_the_file_field_is_422(jamal):
    response = jamal.post("/api/import/events", files={"upload": ("a.csv", b"x", "text/csv")})
    assert response.status_code == 422 and "field named file" in response.json()["detail"]


# --- The file as a whole -------------------------------------------------------------------------


@pytest.mark.parametrize("raw", [False, True])
def test_a_file_over_the_limit_is_413_and_saves_nothing(jamal, db, raw):
    big = csv_text(event_row(EASTON)) + "#" * (imports.MAX_BYTES + 1)
    assert upload(jamal, big, raw=raw).status_code == 413
    assert count(db, "SELECT id FROM import_batches WHERE errors IS NOT NULL") == 0


@pytest.mark.parametrize("data,detail", [
    (b"", "empty"),
    (b"\n\n", "empty"),
    (HEADER.encode() + b"\n", "no rows"),
    (b"tracking_number,source,event_type,occurred_at,note\nTRK-1,a,b,c,d\n", "missing ticket_category"),
    ((HEADER + ",note\n").encode() + b"a,b,c,d,e,f,g\n", "more than once"),
    ("tracking_number;source\nTRK-é".encode("latin-1"), "UTF-8"),
    (b"\x00\x01binary", "text"),
])
def test_a_file_that_cant_be_read_is_422_and_saves_nothing(jamal, db, data, detail):
    response = upload(jamal, data)
    assert response.status_code == 422 and detail in response.json()["detail"], response.text
    assert count(db, "SELECT id FROM import_batches WHERE errors IS NOT NULL") == 0


def test_too_many_rows_is_422(jamal, db):
    rows = [event_row(EASTON, minutes=n) for n in range(imports.MAX_ROWS + 1)]
    response = upload(jamal, csv_text(*rows))
    assert response.status_code == 422 and "more than 500 rows" in response.json()["detail"]
    assert count(db, "SELECT id FROM import_batches WHERE errors IS NOT NULL") == 0


def test_columns_in_any_order_with_extras_a_bom_and_blank_lines(jamal, db):
    text = ("\ufeffNote,Ticket_Category,carrier_ref,occurred_at,event_type,source,tracking_number\n"
            f"Left the hub,,K-1,{ago(30)},in_transit,carrier_portal,{EASTON.lower()}\n\n\n"
            f'"Two\nlines",,K-2,{ago(20)},in_transit,carrier_portal,{EASTON}\n'
            f"x,,K-3,soon,in_transit,carrier_portal,{EASTON}\n")
    body = imported(jamal, text)
    assert (body["rows_total"], body["rows_imported"]) == (3, 2)
    assert body["errors"][0]["line"] == 7  # the quoted note spans lines 5 and 6
    notes = [e["note"] for e in repo.order_events(db, order_of(db, EASTON)["id"]) if e["imported_from"] == "carrier.csv"]
    assert notes == ["Left the hub", "Two\nlines"]


# --- Every row check -----------------------------------------------------------------------------


@pytest.mark.parametrize("row,code", [
    (("", "carrier_portal", "in_transit", "{t}", "", ""), "missing_tracking_number"),
    (("TRK-000000", "carrier_portal", "in_transit", "{t}", "", ""), "unknown_tracking_number"),
    ((EASTON, "", "in_transit", "{t}", "", ""), "unknown_source"),
    ((EASTON, "email", "in_transit", "{t}", "", ""), "unknown_source"),
    ((EASTON, "driver_app", "delivered", "{t}", "", ""), "unknown_source"),  # live sources can't be imported
    ((EASTON, "carrier_portal", "", "{t}", "", ""), "unknown_event_type"),
    ((EASTON, "carrier_portal", "teleported", "{t}", "", ""), "unknown_event_type"),
    ((EASTON, "carrier_portal", "customer_contact", "{t}", "", ""), "unknown_event_type"),  # a ticket's type
    ((EASTON, "cs_ticket", "damaged", "{t}", "Broken", "damaged"), "unknown_event_type"),  # a carrier's type
    ((EASTON, "carrier_portal", "in_transit", "", "", ""), "bad_date"),
    ((EASTON, "carrier_portal", "in_transit", "next Tuesday", "", ""), "bad_date"),
    ((EASTON, "carrier_portal", "in_transit", "2026-13-01T10:00:00Z", "", ""), "bad_date"),
    ((EASTON, "carrier_portal", "in_transit", "2026-11-30", "", ""), "bad_date"),  # no time
    ((EASTON, "carrier_portal", "in_transit", "2099-01-01T00:00:00Z", "", ""), "future_date"),
    ((EASTON, "carrier_portal", "in_transit", "2020-01-01T00:00:00Z", "", ""), "old_date"),
    ((EASTON, "carrier_portal", "in_transit", "{t}", "x" * 2001, ""), "text_too_long"),
    ((EASTON, "cs_ticket", "customer_contact", "{t}", "Where is it?", ""), "missing_category"),
    ((EASTON, "cs_ticket", "customer_contact", "{t}", "Where is it?", "refund"), "unknown_category"),
    ((EASTON, "cs_ticket", "customer_contact", "{t}", "  ", "delay"), "missing_text"),
    ((EASTON, "carrier_portal", "damaged", "{t}", "Crushed", "damaged"), "category_not_allowed"),
    ((FLEET, "carrier_portal", "delay_reported", "{t}", "Truck broke down", ""), "fleet_order"),
])
def test_each_row_check(jamal, db, row, code):
    row = tuple(cell.replace("{t}", ago(30)) for cell in row)
    events, tickets, cases = (count(db, f"SELECT id FROM {t}") for t in ("shipment_events", "tickets", "exceptions"))
    body = imported(jamal, csv_text(row))
    assert (body["rows_imported"], body["rows_rejected"]) == (0, 1)
    (problem,) = body["errors"]
    assert (problem["line"], problem["code"]) == (2, code), problem
    assert problem["message"]
    after = tuple(count(db, f"SELECT id FROM {t}") for t in ("shipment_events", "tickets", "exceptions"))
    assert after == (events, tickets, cases)


def test_a_row_with_the_wrong_number_of_fields(jamal):
    body = imported(jamal, HEADER + f"\n{EASTON},carrier_portal,in_transit,{ago(5)}\n")
    assert body["errors"][0]["code"] == "wrong_columns" and "4 fields" in body["errors"][0]["message"]


def test_the_fleet_message_names_the_route(jamal):
    body = imported(jamal, csv_text(event_row(FLEET, "pickup_missed")))
    assert "company fleet (route NJ-7)" in body["errors"][0]["message"]


def test_values_are_trimmed_and_case_insensitive(jamal, db):
    row = (f"  {EASTON.lower()} ", " Carrier_Portal ", " IN_TRANSIT ", f" {ago(10)} ", "  Hub  ", "  ")
    assert imported(jamal, csv_text(row))["rows_imported"] == 1
    event = repo.order_events(db, order_of(db, EASTON)["id"])[-1]
    assert (event["source"], event["event_type"], event["note"]) == ("carrier_portal", "in_transit", "Hub")


@pytest.mark.parametrize("given,stored", [
    ("2026-11-30T14:05:00Z", "2026-11-30T14:05:00Z"),
    ("2026-11-30T09:05:00-05:00", "2026-11-30T14:05:00Z"),
    ("2026-11-30 09:05", "2026-11-30T14:05:00Z"),  # no offset: Eastern (standard time in November)
    ("2026-07-01T09:05:00", "2026-07-01T13:05:00Z"),  # Eastern daylight time
    ("2026-11-30T14:05:00.789Z", "2026-11-30T14:05:00Z"),
])
def test_dates_are_stored_in_utc(given, stored):
    now = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
    assert imports.parse_when(given, now) == (stored, None)


def test_a_little_clock_slack_is_allowed():
    now = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
    assert imports.parse_when("2026-12-02T12:04:00Z", now)[1] is None
    assert imports.parse_when("2026-12-02T12:06:00Z", now)[1][0] == "future_date"


def test_a_bad_row_never_undoes_the_good_ones(jamal, db):
    body = imported(jamal, csv_text(event_row(EASTON, "damaged"), event_row("TRK-000000"), ticket_row(BROOKLYN)))
    assert (body["rows_imported"], body["rows_rejected"]) == (2, 1)
    assert [e["line"] for e in body["errors"]] == [3]
    assert open_case(db, EASTON)["type"] == "damaged" and open_case(db, BROOKLYN)["type"] == "delay"


# --- The good sample -----------------------------------------------------------------------------


def good_sample() -> str:
    return import_samples.render("good", datetime.now(timezone.utc))


def test_the_good_sample_opens_and_updates_the_expected_cases(jamal, db):
    before = {t: open_case(db, t) for t in (DOVER, CHERRY_HILL)}
    body = imported(jamal, good_sample(), filename="events_good.csv")
    assert {k: body[k] for k in ("rows_total", "rows_imported", "rows_rejected", "events_added", "tickets_added",
                                 "orders_completed", "cases_created", "cases_updated")} == {
        "rows_total": 9, "rows_imported": 9, "rows_rejected": 0, "events_added": 6, "tickets_added": 3,
        "orders_completed": 1, "cases_created": 4, "cases_updated": 2}
    assert body["errors"] == []
    cases = {c["tracking_number"]: c for c in body["cases"]}
    assert {t: (c["type"], c["status"], c["created"]) for t, c in cases.items()} == {
        EASTON: ("damaged", "open", True),
        CAMDEN: ("delay", "open", True),
        BROOKLYN: ("missed_pickup", "open", True),
        FLEET_2: ("wrong_address", "open", True),
        DOVER: ("delay", "waiting", False),
        CHERRY_HILL: ("delay", "open", False),
    }
    assert cases[CAMDEN]["lines"] == [4, 8]  # opened by the carrier's delay, then the customer's ticket joined it
    assert body["batch"] | {"staff": None} == {
        "id": body["batch"]["id"], "filename": "events_good.csv", "created_at": body["batch"]["created_at"],
        "staff": None, "rows_ok": 9, "rows_failed": 0, "events": 6, "tickets": 3}
    assert body["sentiment"] == {"enabled": False, "analyzed": 0, "failed": 0, "not_analyzed": 3}

    # Opened by the rules, as live signals would; the existing cases got a new version and history line.
    assert [open_case(db, t)["detected_by"] for t in (EASTON, CAMDEN, BROOKLYN, FLEET_2)] == [
        "carrier_event", "carrier_event", "carrier_event", "customer_ticket"]
    for tracking, case in before.items():
        assert open_case(db, tracking)["version"] == case["version"] + 1
    dover_line = sync_db(db).first("SELECT * FROM exception_actions WHERE exception_id = ? ORDER BY id DESC LIMIT 1",
                                   (before[DOVER]["id"],))
    assert (dover_line["action_type"], dover_line["staff_id"]) == ("event_added", None)
    assert dover_line["note"] == "Keystone Freight reported delay reported: New ETA Friday by noon (events_good.csv)"
    # The contract order the carrier delivered is closed, with no case.
    assert order_of(db, WILMINGTON)["status"] == "completed" and open_case(db, WILMINGTON) is None
    # Everything carries the batch; imported tickets have no staff.
    batch_id = body["batch"]["id"]
    assert count(db, "SELECT id FROM shipment_events WHERE imported_batch_id = ? AND source = 'carrier_portal'",
                 (batch_id,)) == 6
    assert count(db, "SELECT id FROM tickets WHERE imported_batch_id = ? AND staff_id IS NULL", (batch_id,)) == 3


def test_imported_rows_show_on_the_case_page_with_their_file(jamal, db):
    imported(jamal, good_sample(), filename="events_good.csv")
    page = jamal.get(f"/api/exceptions/{open_case(db, CAMDEN)['id']}").json()
    imported_entries = [e for e in page["timeline"] if e["imported_from"] == "events_good.csv"]
    assert [(e["source"], e["kind"]) for e in imported_entries] == [("event", "delay_reported"), ("ticket", "delay")]
    ticket = imported_entries[1]
    assert ticket["actor"] == {"kind": "import", "id": None, "name": "events_good.csv", "role": None}
    assert ticket["at"] < page["detected_at"]  # the ticket keeps the customer's time from the file
    assert page["score"] == sum(f["points"] for f in page["factors"])


def test_the_imported_damage_tops_the_queue_for_a_key_account(jamal, db, make_client):
    imported(jamal, good_sample())
    dana = log_in(make_client(db), "dana@demo.test")
    rows = dana.get("/api/exceptions?view=unassigned").json()["rows"]
    easton = next(r for r in rows if r["tracking_number"] == EASTON)
    assert easton["type"] == "damaged" and easton["customer"]["segment"] == "key_account"
    assert easton["route"] == {"code": "PA-3", "carrier": "Keystone Freight", "carrier_kind": "contract"}


# --- The broken sample ---------------------------------------------------------------------------


def test_the_broken_sample_gives_one_clear_error_per_row(jamal, db):
    body = imported(jamal, import_samples.render("broken", datetime.now(timezone.utc)), filename="events_broken.csv")
    expected = {n + 2: code for n, (_, code) in enumerate(import_samples.BROKEN) if code}
    assert {e["line"]: e["code"] for e in body["errors"]} == expected
    assert (body["rows_total"], body["rows_imported"], body["rows_rejected"]) == (14, 1, 13)
    assert body["batch"]["rows_ok"] == 1 and body["batch"]["rows_failed"] == 13
    assert all(e["message"] for e in body["errors"])
    by_line = {e["line"]: e for e in body["errors"]}
    assert by_line[2]["message"] == "No order with tracking number TRK-000000"
    assert by_line[13]["message"] == "Same as line 12"


def test_the_committed_sample_files_match_the_templates():
    for name, filename in import_samples.FILENAMES.items():
        rows = list(csv.reader((import_samples.SAMPLES_DIR / filename).read_text().splitlines()))
        assert tuple(rows[0]) == imports.COLUMNS
        templates = import_samples.SAMPLES[name]
        assert len(rows) - 1 == len(templates), filename
        for row, template in zip(rows[1:], templates):
            if isinstance(template[3], int):
                assert row[3].endswith("Z")
            assert row[:3] + row[4:] == [str(c) for c in template[:3] + template[4:]], (filename, row)


def test_the_committed_good_file_imports_too(jamal, db):
    """Its times are fixed, so they may sit before the orders were placed; still within a year."""
    text = (import_samples.SAMPLES_DIR / "events_good.csv").read_text()
    body = imported(jamal, text)
    assert (body["rows_imported"], body["cases_created"], body["cases_updated"]) == (9, 4, 2)


def test_the_sample_endpoint_serves_fresh_csv(jamal):
    response = jamal.get("/api/import/samples/good")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
    assert 'filename="routewise-sample-good.csv"' in response.headers["content-disposition"]
    rows = list(csv.reader(response.text.splitlines()))
    newest = max(datetime.fromisoformat(r[3].replace("Z", "+00:00")) for r in rows[1:])
    assert datetime.now(timezone.utc) - newest < timedelta(hours=1)
    assert jamal.get("/api/import/samples/other").status_code == 422


# --- Idempotency ---------------------------------------------------------------------------------


def test_uploading_the_same_file_twice_adds_nothing(jamal, db):
    text = good_sample()
    first = imported(jamal, text, filename="day.csv")
    tables = ("shipment_events", "tickets", "exceptions", "exception_actions")
    counts = {t: count(db, f"SELECT id FROM {t}") for t in tables}
    versions = sync_db(db).all("SELECT id, version FROM exceptions ORDER BY id")
    second = imported(jamal, text, filename="day-again.csv")
    assert (second["rows_imported"], second["rows_rejected"], second["cases_created"], second["cases_updated"]) == (
        0, 9, 0, 0)
    assert {e["code"] for e in second["errors"]} == {"already_imported"}
    assert second["errors"][0]["message"] == "Already imported (from day.csv)"
    assert {t: count(db, f"SELECT id FROM {t}") for t in tables} == counts
    assert sync_db(db).all("SELECT id, version FROM exceptions ORDER BY id") == versions
    assert first["batch"]["id"] != second["batch"]["id"]


def test_a_repeat_within_a_file_is_turned_down(jamal, db):
    same = event_row(EASTON, "damaged", minutes=40, note="Crushed")
    different_note = (*same[:4], "Crushed corner", "")  # the note doesn't make it a different event
    body = imported(jamal, csv_text(same, different_note, ticket_row(EASTON, "Hi"), ticket_row(EASTON, "Hi")))
    assert [(e["line"], e["code"]) for e in body["errors"]] == [(3, "duplicate_in_file"), (5, "duplicate_in_file")]
    assert body["rows_imported"] == 2


def test_the_same_words_at_another_time_are_another_ticket(jamal, db):
    body = imported(jamal, csv_text(ticket_row(EASTON, "Hello?", minutes=50), ticket_row(EASTON, "Hello?", minutes=10)))
    assert body["rows_imported"] == 2


def test_an_event_already_in_the_seeded_history_counts_as_imported(jamal, db):
    seeded = next(e for e in repo.order_events(db, order_of(db, EASTON)["id"]) if e["event_type"] == "picked_up")
    body = imported(jamal, csv_text((EASTON, "carrier_portal", "picked_up", seeded["occurred_at"], "", "")))
    assert body["errors"][0]["code"] == "already_imported"
    assert seeded["imported_from"] in body["errors"][0]["message"]


def test_two_uploads_of_the_same_file_at_once_add_it_once(db):
    text = good_sample()
    barrier = threading.Barrier(2)

    def go(_):
        barrier.wait()
        return import_now(db, text)

    with ThreadPoolExecutor(2) as pool:
        reports = list(pool.map(go, range(2)))
    assert sum(r["rows_imported"] for r in reports) == 9  # each row saved by one of them
    assert count(db, "SELECT id FROM tickets WHERE imported_batch_id IS NOT NULL") == 3
    assert count(db, "SELECT id FROM shipment_events WHERE imported_batch_id IN"
                     " (SELECT id FROM import_batches WHERE filename = 'direct.csv')") == 6
    assert all(r["rows_imported"] + r["rows_rejected"] == 9 for r in reports)


# --- Case rules on imported rows -----------------------------------------------------------------


def test_a_carrier_event_on_a_delay_case_names_the_cause(jamal, db):
    case = open_case(db, CHERRY_HILL)
    assert case["type"] == "delay"
    body = imported(jamal, csv_text(event_row(CHERRY_HILL, "damaged", note="Forklift hit the pallet")))
    assert body["cases_updated"] == 1
    after = open_case(db, CHERRY_HILL)
    assert (after["id"], after["type"], after["version"]) == (case["id"], "damaged", case["version"] + 1)
    lines = sync_db(db).all("SELECT action_type, note FROM exception_actions WHERE exception_id = ? ORDER BY id DESC"
                            " LIMIT 2", (case["id"],))
    assert [l["action_type"] for l in lines] == ["type_changed", "event_added"]


def test_events_that_arent_exceptions_touch_no_case(jamal, db):
    case = open_case(db, DOVER)
    body = imported(jamal, csv_text(event_row(DOVER, "in_transit"), event_row(EASTON, "picked_up", minutes=5)))
    assert (body["rows_imported"], body["cases_created"], body["cases_updated"], body["cases"]) == (2, 0, 0, [])
    assert open_case(db, DOVER)["version"] == case["version"] and open_case(db, EASTON) is None


def test_a_delivery_closes_the_order_and_is_logged_on_its_case(jamal, db):
    case = open_case(db, CHERRY_HILL)  # pending, promised two hours ago
    body = imported(jamal, csv_text(event_row(CHERRY_HILL, "delivered", minutes=10)))
    assert (body["orders_completed"], body["cases_updated"]) == (1, 1)
    assert order_of(db, CHERRY_HILL)["status"] == "completed"
    line = sync_db(db).first("SELECT * FROM exception_actions WHERE exception_id = ? ORDER BY id DESC LIMIT 1",
                             (case["id"],))
    assert line["action_type"] == "event_added" and line["note"].startswith("Delivered at ") and "min late" in line["note"]
    page = jamal.get(f"/api/exceptions/{case['id']}").json()
    assert page["recommendation"]["rule"] == "delivered"  # resolve as delivered late


def test_a_delivery_on_a_completed_order_changes_nothing_else(jamal, db):
    body = imported(jamal, csv_text(event_row(ALLENTOWN, "delivered", minutes=10)))
    assert body["orders_completed"] == 0 and order_of(db, ALLENTOWN)["status"] == "completed"


def test_a_ticket_after_the_case_was_resolved_opens_a_new_one(jamal, db, make_client):
    imported(jamal, csv_text(event_row(BROOKLYN, "pickup_missed")))
    case = open_case(db, BROOKLYN)
    response = jamal.post(f"/api/exceptions/{case['id']}/actions",
                          json={"action_type": "note", "note": "Picked up after all", "status": "resolved",
                                "outcome": "no_action_needed", "version": case["version"]})
    assert response.status_code == 200, response.text
    body = imported(jamal, csv_text(ticket_row(BROOKLYN, "Still nothing here")))
    assert body["cases_created"] == 1 and open_case(db, BROOKLYN)["id"] != case["id"]


def test_the_contract_order_may_skip_to_completed_but_a_fleet_order_may_not(db):
    sync_db(db).run("UPDATE orders SET status = 'completed' WHERE id = ?", (order_of(db, EASTON)["id"],))
    pending_fleet = sync_db(db).first(
        f"SELECT o.id FROM orders o WHERE o.status = 'pending' AND {real_repo.FLEET_ORDER} LIMIT 1")
    with pytest.raises(ConflictError, match="invalid order status transition"):
        sync_db(db).run("UPDATE orders SET status = 'completed' WHERE id = ?", (pending_fleet["id"],))


# --- Failures while writing ----------------------------------------------------------------------


def test_a_row_whose_case_keeps_changing_is_turned_down_alone(db, monkeypatch):
    """Forced: every batch for Easton's row fails its guard. That row is reported as a
    conflict after 3 tries and counted as failed; the other rows are saved."""
    real_batch, tries = type(db).batch, []

    async def flaky_batch(self, stmts):
        if any("INSERT INTO shipment_events" in s.sql and EASTON_ID in s.params for s in stmts):
            tries.append(1)
            raise DatabaseConflict("guard")
        return await real_batch(self, stmts)

    EASTON_ID = order_of(db, EASTON)["id"]
    monkeypatch.setattr(type(db), "batch", flaky_batch)
    report = import_now(db, csv_text(event_row(BROOKLYN, "pickup_missed"), event_row(EASTON, "damaged"),
                                     ticket_row(CAMDEN)))
    assert len(tries) == imports.ATTEMPTS
    assert [(e["line"], e["code"]) for e in report["errors"]] == [(3, "conflict")]
    assert report["rows_imported"] == 2
    batch = sync_db(db).first("SELECT * FROM import_batches WHERE id = ?", (report["batch"]["id"],))
    assert (batch["rows_ok"], batch["rows_failed"]) == (2, 1)
    assert '"conflict"' in batch["errors"]


def test_a_stale_read_retries_and_joins_the_case(db, monkeypatch):
    """Forced: the first read misses the case another signal just opened; the guard rolls
    the row back, the second read finds the case, and the row joins it."""
    import_now(db, csv_text(event_row(EASTON, "damaged")))
    real, reads = real_repo.open_case_for_order, []

    async def first_read_misses(database, order_id):
        reads.append(order_id)
        return None if len(reads) == 1 else await real(database, order_id)

    monkeypatch.setattr(real_repo, "open_case_for_order", first_read_misses)
    report = import_now(db, csv_text(ticket_row(EASTON, "Box arrived crushed?", "damaged")))
    assert (report["rows_imported"], report["cases_created"], report["cases_updated"]) == (1, 0, 1)
    assert count(db, "SELECT id FROM exceptions WHERE order_id = ?", (order_of(db, EASTON)["id"],)) == 1


def test_an_import_that_stops_halfway_leaves_a_consistent_batch(db, monkeypatch):
    """The import dies after two rows: the batch says 2 rows saved, and they are. Uploading
    the file again saves only the rest."""
    real_write, written = imports.write_row, []

    async def dies_on_the_third_row(database, batch, row, now):
        if len(written) == 2:
            raise RuntimeError("Worker killed")
        written.append(row.line)
        return await real_write(database, batch, row, now)

    text = good_sample()
    monkeypatch.setattr(imports, "write_row", dies_on_the_third_row)
    with pytest.raises(RuntimeError):
        import_now(db, text)
    batch = sync_db(db).first("SELECT * FROM import_batches ORDER BY id DESC LIMIT 1")
    saved = count(db, "SELECT id FROM shipment_events WHERE imported_batch_id = ?", (batch["id"],))
    assert (batch["rows_ok"], batch["rows_failed"], saved) == (2, 0, 2)

    monkeypatch.setattr(imports, "write_row", real_write)
    again = import_now(db, text)
    assert (again["rows_imported"], again["rows_rejected"]) == (7, 2)
    assert {e["code"] for e in again["errors"]} == {"already_imported"}


# --- Sentiment after the batch -------------------------------------------------------------------


def test_imported_tickets_are_scored_after_the_batch(fake_sentiment, jamal, db):
    fake_sentiment.negativity["Fourth call today. If the parts aren't here by 3 we're cancelling the account."] = 0.93
    body = imported(jamal, good_sample())
    assert body["sentiment"] == {"enabled": True, "analyzed": 3, "failed": 0, "not_analyzed": 0}
    assert len(fake_sentiment.calls) == 3
    case = open_case(db, CHERRY_HILL)
    assert (case["cs_sentiment"], case["cs_sentiment_status"]) == (0.93, "analyzed")
    statuses = sync_db(db).all("SELECT sentiment_status FROM tickets WHERE imported_batch_id = ?", (body["batch"]["id"],))
    assert {s["sentiment_status"] for s in statuses} == {"analyzed"}


@pytest.mark.parametrize("behaviour", ["timeout", "error", "malformed"])
def test_a_sentiment_failure_stops_the_calls_but_keeps_every_row(fake_sentiment, jamal, db, behaviour):
    fake_sentiment.behaviour = behaviour
    body = imported(jamal, good_sample())
    assert body["rows_imported"] == 9
    assert body["sentiment"] == {"enabled": True, "analyzed": 0, "failed": 1, "not_analyzed": 2}
    assert len(fake_sentiment.calls) == 1
    statuses = sorted(s["sentiment_status"] for s in sync_db(db).all(
        "SELECT sentiment_status FROM tickets WHERE imported_batch_id = ?", (body["batch"]["id"],)))
    assert statuses == ["failed", "none", "none"]
    # The ones left out are picked up by Analyze again on their case.
    fake_sentiment.behaviour = None
    case = open_case(db, CHERRY_HILL)
    retried = jamal.post(f"/api/exceptions/{case['id']}/analyze").json()
    assert retried["sentiment"]["tickets"]["none"] == 0


def test_the_time_budget_stops_the_calls(fake_sentiment, db, monkeypatch):
    monkeypatch.setattr(imports, "SENTIMENT_BUDGET_SECONDS", -1)
    report = import_now(db, good_sample())
    assert report["sentiment"] == {"enabled": True, "analyzed": 1, "failed": 0, "not_analyzed": 2}


# --- Racing a live signal ------------------------------------------------------------------------


def lena(db) -> User:
    return User(**sync_db(db).first("SELECT id, name, email, role FROM staff WHERE email = 'lena@demo.test'"))


@pytest.mark.parametrize("attempt", range(3))
def test_two_imports_and_a_live_ticket_at_once_give_one_case(db, attempt):
    order = order_of(db, EASTON)
    person = lena(db)
    barrier = threading.Barrier(3)
    files = [csv_text(event_row(EASTON, "damaged", note="Crushed")),
             csv_text(ticket_row(EASTON, "My box came in pieces", "damaged"))]

    def go(n):
        barrier.wait()
        if n < 2:
            return import_now(db, files[n], filename=f"file-{n}.csv")
        return run(ticket_module.log_ticket(db, person, EASTON, "delay", "Where is it?", to_iso(datetime.now(timezone.utc))))

    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(go, range(3)))
    cases = sync_db(db).all("SELECT * FROM exceptions WHERE order_id = ?", (order["id"],))
    assert len(cases) == 1 and cases[0]["status"] == "open"
    assert all(r["rows_imported"] == 1 for r in results[:2])
    opened = [r["cases_created"] for r in results[:2]] + [int(results[2][2])]
    assert sum(opened) == 1  # exactly one of the three signals opened the case
    assert count(db, "SELECT id FROM tickets WHERE exception_id = ?", (cases[0]["id"],)) == 2
    assert cases[0]["type"] == "damaged"  # whichever came first, the damage names the cause
    # One history line per signal on top of "opened", and the version counts the attaching ones.
    lines = sync_db(db).all("SELECT action_type FROM exception_actions WHERE exception_id = ?", (cases[0]["id"],))
    assert sum(1 for l in lines if l["action_type"] == "opened") == 1
    assert cases[0]["version"] == 3


# --- The import history --------------------------------------------------------------------------


def test_the_history_lists_imports_newest_first(jamal, db):
    imported(jamal, good_sample(), filename="first.csv")
    imported(jamal, import_samples.render("broken", datetime.now(timezone.utc)), filename="second.csv")
    body = jamal.get("/api/import/batches?limit=3").json()
    assert body["total"] == count(db, "SELECT id FROM import_batches")
    assert [b["filename"] for b in body["batches"][:2]] == ["second.csv", "first.csv"]
    assert body["batches"][0]["staff"]["name"] == "Jamal"
    assert (body["batches"][1]["rows_ok"], body["batches"][1]["events"], body["batches"][1]["tickets"]) == (9, 6, 3)
    assert len(body["batches"]) == 3  # the seeded carrier files follow
    assert jamal.get("/api/import/batches?limit=0").status_code == 422


def test_one_batch_shows_its_errors_events_and_tickets(jamal, db):
    report = imported(jamal, import_samples.render("broken", datetime.now(timezone.utc)), filename="broken.csv")
    body = jamal.get(f"/api/import/batches/{report['batch']['id']}").json()
    assert body["errors"] == report["errors"]
    assert [(e["tracking_number"], e["event_type"], e["label"]) for e in body["imported_events"]] == [
        (CAMDEN, "in_transit", "In transit")]
    assert body["imported_tickets"] == []
    good = imported(jamal, good_sample())
    detail = jamal.get(f"/api/import/batches/{good['batch']['id']}").json()
    assert detail["errors"] == [] and len(detail["imported_tickets"]) == 3
    assert {t["sentiment_status"] for t in detail["imported_tickets"]} == {"none"}


def test_a_seeded_batch_has_no_kept_errors_and_an_unknown_one_is_404(jamal, db):
    seeded = sync_db(db).first("SELECT id FROM import_batches ORDER BY id LIMIT 1")
    body = jamal.get(f"/api/import/batches/{seeded['id']}").json()
    assert body["errors"] is None and body["imported_events"]
    assert jamal.get("/api/import/batches/999999").status_code == 404


# --- The seed's fixed tracking numbers -----------------------------------------------------------


def test_the_samples_tracking_numbers_are_in_the_seed(db):
    orders = {t: order_of(db, t) for t in (EASTON, CAMDEN, BROOKLYN, WILMINGTON, CHERRY_HILL, DOVER, ALLENTOWN)}
    assert all(orders.values())
    for tracking in (EASTON, CAMDEN, BROOKLYN, WILMINGTON):
        assert orders[tracking]["status"] == "pending" and open_case(db, tracking) is None
        assert orders[tracking]["promised_by"] > ago(-20 * 60)  # far enough ahead for the delay rule
    assert open_case(db, CHERRY_HILL)["type"] == "delay" and open_case(db, DOVER)["status"] == "waiting"
    assert count(db, "SELECT id FROM exceptions WHERE order_id = ?", (order_of(db, FLEET_2)["id"],)) == 0
