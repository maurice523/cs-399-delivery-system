"""Migration 0005: resolving a case whose order is held under review.

A failed delivery holds the order under review for its case. A redelivery sends
it back to pending (step 3). Resolving without one (returned to sender,
credited, reshipped, no action needed) now closes the order (completed) in the
same batch, so it no longer sits under review forever. Also: the migration's
backfill of per-ticket sentiment."""

import json
import shutil

import pytest

from app import db as db_module
from app.db import ConflictError, Database, Stmt, now_iso
from tests.conftest import TEST_PASSWORD
from tests.sync import repo, services, sync_db


def log_in(client, email):
    assert client.post("/api/auth/login", json={"email": email, "password": TEST_PASSWORD}).status_code == 200
    return client


@pytest.fixture
def jamal(db, make_client):
    return log_in(make_client(db), "jamal@demo.test")


@pytest.fixture
def held(db) -> dict:
    """A fresh case on an order held under review after a failed delivery."""
    delivery = services.start_delivery(db, 1)[0]
    services.report_result(db, 1, delivery["id"], False, reason_code="refused")
    return repo.open_case_for_order(db, delivery["order_id"])


def act(client, case_id, version, **body):
    return client.post(f"/api/exceptions/{case_id}/actions", json={"version": version, **body})


def events(db, order_id):
    return sync_db(db).all("SELECT source, event_type, note FROM shipment_events WHERE order_id = ? ORDER BY id",
                           (order_id,))


@pytest.mark.parametrize("outcome,event", [
    ("returned_to_sender", ("system", "returned_to_sender", None)),
    ("reshipped", ("system", "reshipped", "Replacement shipped")),
    ("credited", None),
    ("no_action_needed", None),
])
def test_resolving_without_a_redelivery_closes_the_order(jamal, db, held, outcome, event):
    response = act(jamal, held["id"], 1, action_type="note", status="resolved", outcome=outcome)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["outcome"], body["order"]["status"]) == ("resolved", outcome, "completed")
    assert repo.get_order(db, held["order_id"])["status"] == "completed"
    assert sync_db(db).all("SELECT * FROM exception_actions WHERE exception_id = ? ORDER BY id DESC LIMIT 1",
                           (held["id"],))[0]["note"].endswith("Order closed in dispatch.")
    last = events(db, held["order_id"])[-1]
    assert (tuple(last.values()) == event) if event else last["event_type"] == "not_delivered"
    # Closed is not delivered: the score doesn't call it "Delivered", and the order has no delivery time.
    assert body["order"]["delivered_at"] is None
    assert body["factors"][0]["label"] != "Delivered"


@pytest.mark.parametrize("outcome", ["redelivered", "address_corrected", "delivered_late"])
def test_an_outcome_that_needs_the_goods_delivered_waits_for_the_redelivery(jamal, db, held, outcome):
    response = act(jamal, held["id"], 1, action_type="note", status="resolved", outcome=outcome)
    assert response.status_code == 409 and response.json()["code"] == "state"
    assert "Schedule the redelivery first" in response.json()["detail"]
    assert repo.get_case_row(db, held["id"])["version"] == 1
    assert repo.get_order(db, held["order_id"])["status"] == "under-review"


def test_the_redelivery_and_the_resolution_can_be_one_submit(jamal, db, held):
    response = act(jamal, held["id"], 1, action_type="scheduled_redelivery", note="Booked for tomorrow",
                   status="resolved", outcome="redelivered")
    assert response.status_code == 200, response.text
    assert repo.get_order(db, held["order_id"])["status"] in ("pending", "assigned")


def test_the_redelivery_path_still_requeues(jamal, db, held):
    body = act(jamal, held["id"], 1, action_type="scheduled_redelivery", note="Tomorrow", status="in_progress").json()
    assert body["order"]["status"] in ("pending", "assigned")
    later = act(jamal, held["id"], body["version"], action_type="note", status="resolved", outcome="redelivered")
    assert later.status_code == 200
    assert repo.get_order(db, held["order_id"])["status"] in ("pending", "assigned")  # still on its way


def test_permissions_offer_only_the_closing_outcomes_while_held(jamal, db, held):
    page = jamal.get(f"/api/exceptions/{held['id']}").json()
    assert page["permissions"]["outcomes"] == ["returned_to_sender", "credited", "reshipped", "no_action_needed"]
    body = act(jamal, held["id"], 1, action_type="scheduled_redelivery", status="in_progress").json()
    assert len(body["permissions"]["outcomes"]) == 7


def test_the_order_trigger_allows_under_review_to_completed_only(db, held):
    order_id = held["order_id"]
    with pytest.raises(ConflictError):
        sync_db(db).batch([repo.set_order_status(order_id, "out-for-delivery", now_iso())])
    sync_db(db).batch([repo.set_order_status(order_id, "completed", now_iso())])
    assert repo.get_order(db, order_id)["status"] == "completed"
    with pytest.raises(ConflictError):  # completed is still final
        sync_db(db).batch([repo.set_order_status(order_id, "pending", now_iso())])


# --- Upgrading a database from 0004 ----------------------------------------------------------------


def test_the_migration_gives_existing_tickets_their_cases_scores(tmp_path, monkeypatch):
    real_dir = db_module.MIGRATIONS_DIR
    old_dir = tmp_path / "migrations"
    old_dir.mkdir()
    for path in sorted(real_dir.glob("*.sql")):
        if path.name < "0005":
            shutil.copy(path, old_dir)
    monkeypatch.setattr(db_module, "MIGRATIONS_DIR", old_dir)
    database = Database(tmp_path / "old.db")
    database.migrate()
    now = now_iso()
    scores = json.dumps({"negative": 0.9, "neutral": 0.08, "positive": 0.02})
    sync_db(database).batch([
        Stmt("INSERT INTO staff (id, name, email, role) VALUES (1, 'Lena', 'lena@demo.test', 'customer_service')"),
        Stmt("INSERT INTO orders (id, tracking_number, customer_name, customer_phone, address, city,"
             " package_description, weight_kg, created_at, updated_at)"
             " VALUES (1, 'TRK-OLD111', 'A', '1', '1 St', 'X', 'Box', 1.0, ?, ?)", (now, now)),
        Stmt("INSERT INTO exceptions (id, order_id, type, detected_at, detected_by, cs_text, cs_sentiment,"
             " cs_sentiment_label, cs_sentiment_scores, cs_sentiment_status, updated_at)"
             " VALUES (1, 1, 'delay', ?, 'customer_ticket', 'Furious', 0.9, 'negative', ?, 'analyzed', ?)",
             (now, scores, now)),
        Stmt("INSERT INTO tickets (order_id, exception_id, staff_id, category, customer_text, created_at)"
             " VALUES (1, 1, 1, 'delay', 'Furious', ?), (1, 1, 1, 'delay', 'Calmer', ?)", (now, now)),
    ])

    monkeypatch.setattr(db_module, "MIGRATIONS_DIR", real_dir)
    assert database.migrate()[0] == "0005_ticket_sentiment.sql"
    rows = sync_db(database).all("SELECT customer_text, sentiment, sentiment_label, sentiment_status FROM tickets ORDER BY id")
    assert [tuple(r.values()) for r in rows] == [("Furious", 0.9, "negative", "analyzed"), ("Calmer", None, None, "none")]
    with pytest.raises(ConflictError):  # analyzed needs its scores
        sync_db(database).run("UPDATE tickets SET sentiment_status = 'analyzed' WHERE customer_text = 'Calmer'")
