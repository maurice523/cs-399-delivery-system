"""The database guards cases on its own (migration 0004), whatever the Python code does."""

import shutil

import pytest

from app import db as db_module
from app.db import ConflictError, Database, Stmt, now_iso
from tests.helpers import live_orders
from tests.sync import repo, sync_db


def staff_id(db, email):
    return sync_db(db).first("SELECT id FROM staff WHERE email = ?", (email,))["id"]


def new_case(db, order_id, **values) -> int:
    row = {"order_id": order_id, "type": "delay", "detected_at": now_iso(), "detected_by": "test",
           "updated_at": now_iso(), **values}
    cols = ", ".join(row)
    marks = ", ".join("?" * len(row))
    return sync_db(db).run(f"INSERT INTO exceptions ({cols}) VALUES ({marks})", tuple(row.values())).last_row_id


def case(db, case_id):
    return sync_db(db).first("SELECT * FROM exceptions WHERE id = ?", (case_id,))


def update(db, case_id, **values):
    sets = ", ".join(f"{k} = ?" for k in values)
    sync_db(db).run(f"UPDATE exceptions SET {sets} WHERE id = ?", (*values.values(), case_id))


@pytest.fixture
def order_id(db):
    """A live demo order with no case yet."""
    return live_orders(db, "pending")[0]["id"]


@pytest.fixture
def dana(db):
    return staff_id(db, "dana@demo.test")


# --- One open case per order ----------------------------------------------------------


def test_an_order_has_at_most_one_open_case(db, order_id):
    new_case(db, order_id)
    with pytest.raises(ConflictError, match="UNIQUE"):
        new_case(db, order_id, type="damaged")


def test_a_resolved_case_does_not_block_a_new_one(db, order_id):
    new_case(db, order_id, status="resolved", outcome="delivered_late", resolved_at=now_iso())
    new_case(db, order_id)  # fine
    assert sync_db(db).first("SELECT COUNT(*) AS n FROM exceptions WHERE order_id = ?", (order_id,))["n"] == 2


def test_reopening_is_refused_while_another_case_is_open(db, order_id, dana):
    old = new_case(db, order_id, status="resolved", outcome="redelivered", resolved_at=now_iso(), owner_id=dana)
    new_case(db, order_id)
    with pytest.raises(ConflictError, match="UNIQUE"):
        update(db, old, status="in_progress", outcome=None, resolved_at=None)


# --- Status changes ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        ["in_progress", "waiting", "in_progress", "resolved"],
        ["resolved"],
        ["in_progress", "resolved"],
        ["in_progress", "waiting", "resolved"],
        ["in_progress", "resolved", "in_progress"],  # reopened
    ],
)
def test_allowed_status_paths(db, order_id, dana, path):
    case_id = new_case(db, order_id)
    for status in path:
        values = {"status": status, "owner_id": dana, "waiting_on": "customer" if status == "waiting" else None}
        values.update({"outcome": "redelivered", "resolved_at": now_iso()} if status == "resolved"
                      else {"outcome": None, "resolved_at": None})
        update(db, case_id, **values)
    assert case(db, case_id)["status"] == path[-1]


@pytest.mark.parametrize(
    "start, target",
    [("open", "waiting"), ("in_progress", "open"), ("waiting", "open"), ("resolved", "open"), ("resolved", "waiting")],
)
def test_refused_status_changes(db, order_id, dana, start, target):
    start_values = {"status": start, "owner_id": dana}
    if start == "waiting":
        start_values["waiting_on"] = "carrier"
    if start == "resolved":
        start_values.update(outcome="credited", resolved_at=now_iso())
    case_id = new_case(db, order_id, **start_values)
    target_values = {"status": target, "waiting_on": "carrier" if target == "waiting" else None,
                     "outcome": None, "resolved_at": None}
    with pytest.raises(ConflictError, match="invalid exception status transition"):
        update(db, case_id, **target_values)
    assert case(db, case_id)["status"] == start


def test_saving_the_same_status_is_not_a_transition(db, order_id):
    case_id = new_case(db, order_id)
    update(db, case_id, status="open", type="damaged")
    assert case(db, case_id)["type"] == "damaged"


# --- Fields that go with a status ---------------------------------------------------------


def test_resolved_needs_an_outcome(db, order_id, dana):
    case_id = new_case(db, order_id, status="in_progress", owner_id=dana)
    with pytest.raises(ConflictError, match="CHECK"):
        update(db, case_id, status="resolved", resolved_at=now_iso())
    with pytest.raises(ConflictError, match="CHECK"):
        new_case(db, order_id, status="resolved", resolved_at=now_iso())


def test_an_outcome_means_resolved(db, order_id):
    with pytest.raises(ConflictError, match="CHECK"):
        new_case(db, order_id, outcome="credited")


def test_reopening_must_clear_the_outcome(db, order_id, dana):
    case_id = new_case(db, order_id, status="resolved", outcome="credited", resolved_at=now_iso(), owner_id=dana)
    with pytest.raises(ConflictError, match="CHECK"):
        update(db, case_id, status="in_progress")


def test_waiting_says_on_whom(db, order_id, dana):
    case_id = new_case(db, order_id, status="in_progress", owner_id=dana)
    with pytest.raises(ConflictError, match="CHECK"):
        update(db, case_id, status="waiting")
    with pytest.raises(ConflictError, match="CHECK"):
        update(db, case_id, waiting_on="customer")  # not waiting
    update(db, case_id, status="waiting", waiting_on="customer")


def test_work_in_progress_has_an_owner(db, order_id):
    case_id = new_case(db, order_id)
    with pytest.raises(ConflictError, match="CHECK"):
        update(db, case_id, status="in_progress")


def test_customer_service_cannot_own_a_case(db, order_id):
    lena = staff_id(db, "lena@demo.test")
    with pytest.raises(ConflictError, match="dispatcher or manager"):
        new_case(db, order_id, owner_id=lena)
    case_id = new_case(db, order_id)
    with pytest.raises(ConflictError, match="dispatcher or manager"):
        update(db, case_id, owner_id=lena)
    update(db, case_id, owner_id=staff_id(db, "jamal@demo.test"))  # a manager can


def test_unknown_types_and_outcomes_are_refused(db, order_id):
    with pytest.raises(ConflictError, match="CHECK"):
        new_case(db, order_id, type="lost_in_space")
    with pytest.raises(ConflictError, match="CHECK"):
        new_case(db, order_id, status="resolved", outcome="shrugged", resolved_at=now_iso())


def test_analyzed_sentiment_needs_its_values(db, order_id):
    with pytest.raises(ConflictError, match="CHECK"):
        new_case(db, order_id, driver_text="Box crushed", driver_sentiment_status="analyzed")
    with pytest.raises(ConflictError, match="CHECK"):
        new_case(db, order_id, cs_sentiment_status="failed")  # failed on what text?
    with pytest.raises(ConflictError, match="CHECK"):
        new_case(db, order_id, driver_text="x", driver_sentiment=0.4, driver_sentiment_label="negative",
                 driver_sentiment_scores="not json", driver_sentiment_status="analyzed")
    with pytest.raises(ConflictError, match="CHECK"):
        new_case(db, order_id, driver_text="x", driver_sentiment=1.4, driver_sentiment_label="negative",
                 driver_sentiment_scores="{}", driver_sentiment_status="analyzed")
    new_case(db, order_id, driver_text="x", driver_sentiment=0.4, driver_sentiment_label="negative",
             driver_sentiment_scores='{"negative": 0.4}', driver_sentiment_status="analyzed")


# --- The version guard (optimistic locking) --------------------------------------------------


def save_owner(db, case_id, version, owner):
    return [
        repo.require_exception_version(case_id, version),
        Stmt("UPDATE exceptions SET owner_id = ?, version = version + 1 WHERE id = ?", (owner, case_id)),
    ]


def test_the_second_save_of_the_same_version_is_refused(db, order_id, dana):
    marcus = staff_id(db, "marcus@demo.test")
    case_id = new_case(db, order_id)
    sync_db(db).batch(save_owner(db, case_id, 1, dana))  # Dana saves what she loaded
    with pytest.raises(ConflictError):
        sync_db(db).batch(save_owner(db, case_id, 1, marcus))  # Marcus loaded the same version
    assert case(db, case_id)["owner_id"] == dana and case(db, case_id)["version"] == 2
    sync_db(db).batch(save_owner(db, case_id, 2, marcus))  # after reloading, it works
    assert case(db, case_id)["version"] == 3


def test_a_refused_save_writes_nothing_else(db, order_id, dana):
    case_id = new_case(db, order_id)
    stale = save_owner(db, case_id, 7, dana) + [
        Stmt("INSERT INTO exception_actions (exception_id, staff_id, action_type, created_at) VALUES (?, ?, 'note', ?)",
             (case_id, dana, now_iso()))
    ]
    with pytest.raises(ConflictError):
        sync_db(db).batch(stale)
    assert sync_db(db).first("SELECT COUNT(*) AS n FROM exception_actions WHERE exception_id = ?", (case_id,))["n"] == 0


# --- History and events are append-only ---------------------------------------------------------


def test_case_history_cannot_be_edited(db):
    with pytest.raises(ConflictError, match="append-only"):
        sync_db(db).run("UPDATE exception_actions SET note = 'rewritten' WHERE id = 1")


def test_shipment_events_cannot_be_edited(db):
    with pytest.raises(ConflictError, match="append-only"):
        sync_db(db).run("UPDATE shipment_events SET note = 'rewritten' WHERE id = 1")


def test_only_carrier_and_ticket_events_come_from_a_file(db, order_id):
    with pytest.raises(ConflictError, match="CHECK"):
        sync_db(db).run(
            "INSERT INTO shipment_events (order_id, source, event_type, occurred_at, imported_batch_id)"
            " VALUES (?, 'driver_app', 'delivered', ?, 1)",
            (order_id, now_iso()),
        )


def test_a_ticket_is_typed_in_or_imported_not_both(db, order_id):
    lena = staff_id(db, "lena@demo.test")
    case_id = new_case(db, order_id)
    insert = ("INSERT INTO tickets (order_id, exception_id, staff_id, imported_batch_id, category, customer_text,"
              " created_at) VALUES (?, ?, ?, ?, 'delay', 'Where is it?', ?)")
    for staff, batch in [(None, None), (lena, 1)]:
        with pytest.raises(ConflictError, match="CHECK"):
            sync_db(db).run(insert, (order_id, case_id, staff, batch, now_iso()))
    sync_db(db).run(insert, (order_id, case_id, lena, None, now_iso()))


# --- Reference data -------------------------------------------------------------------------


def test_there_is_one_company_fleet(db):
    with pytest.raises(ConflictError, match="UNIQUE"):
        sync_db(db).run("INSERT INTO carriers (name, kind) VALUES ('Second Fleet', 'company')")


def test_staff_roles_are_checked(db):
    with pytest.raises(ConflictError, match="CHECK"):
        sync_db(db).batch([repo.insert_staff("Eve", "eve@demo.test", None, "owner", None)])


def test_new_staff_default_to_customer_service(db):
    sync_db(db).run("INSERT INTO staff (name, email) VALUES ('New Hire', 'new@demo.test')")
    assert repo.find_user_by_email(db, "new@demo.test")["role"] == "customer_service"


# --- Upgrading a database from before this migration --------------------------------------------


def test_migration_keeps_existing_managers_and_orders(tmp_path, monkeypatch):
    real_dir = db_module.MIGRATIONS_DIR
    old_dir = tmp_path / "migrations"
    old_dir.mkdir()
    for path in sorted(real_dir.glob("*.sql")):
        if path.name < "0004":
            shutil.copy(path, old_dir)
    monkeypatch.setattr(db_module, "MIGRATIONS_DIR", old_dir)
    database = Database(tmp_path / "old.db")
    database.migrate()
    sync_db(database).batch(
        [
            Stmt("INSERT INTO managers (name, email) VALUES ('Jamal', 'jamal@demo.test')"),
            Stmt(
                "INSERT INTO orders (tracking_number, customer_name, customer_phone, address, city,"
                " package_description, weight_kg, created_at, updated_at)"
                " VALUES ('TRK-OLD111', 'A', '1', '1 St', 'X', 'Box', 1.0, ?, ?)",
                (now_iso(), now_iso()),
            ),
        ]
    )

    monkeypatch.setattr(db_module, "MIGRATIONS_DIR", real_dir)
    assert "0004_exceptions.sql" in database.migrate()
    assert repo.find_user_by_email(database, "jamal@demo.test")["role"] == "manager"
    order = sync_db(database).first("SELECT * FROM orders WHERE tracking_number = 'TRK-OLD111'")
    assert order["customer_id"] is None and order["route_id"] is None and order["promised_by"] is None
    assert repo.pending_orders(database)[0]["tracking_number"] == "TRK-OLD111"  # no route: our drivers carry it
