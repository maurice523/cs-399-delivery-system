"""Signals becoming cases, and the queue API: driver reports, the delay rule,
one case per order, views, roles, and the store intake's event and deadline."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from app import repo as real_repo
from app import seed_history
from app.db import ConflictError, to_iso
from app.exceptions import cases
from app.local_time import next_business_day_deadline, parse_iso, start_of_today
from tests.conftest import TEST_PASSWORD
from tests.helpers import DEMO_TRACKING, order_fields
from tests.sync import repo, run, services, sync_db

STAFF_EMAILS = ["jamal@demo.test", "dana@demo.test", "lena@demo.test"]


def log_in(client, email):
    assert client.post("/api/auth/login", json={"email": email, "password": TEST_PASSWORD}).status_code == 200
    return client


def queue(client, view="all_open"):
    response = client.get("/api/exceptions", params={"view": view})
    assert response.status_code == 200, response.text
    return response.json()


def staff_id(db, email):
    return sync_db(db).first("SELECT id FROM staff WHERE email = ?", (email,))["id"]


def open_case(db, order_id):
    return repo.open_case_for_order(db, order_id)


def history(db, case_id):
    return sync_db(db).all("SELECT * FROM exception_actions WHERE exception_id = ? ORDER BY id", (case_id,))


def events(db, order_id):
    return sync_db(db).all("SELECT * FROM shipment_events WHERE order_id = ? ORDER BY id", (order_id,))


def set_deadline(db, order_id, moment):
    sync_db(db).run("UPDATE orders SET promised_by = ? WHERE id = ?", (to_iso(moment), order_id))


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def out_for_delivery(db, driver_id=1) -> dict:
    """Driver `driver_id` starts their run; returns the first open delivery."""
    return services.start_delivery(db, driver_id)[0]


@pytest.fixture
def client(db, make_client):
    return make_client(db)


@pytest.fixture
def places_db(fleet_db):
    """Four free drivers, no orders, and the customers, carriers and routes."""
    sync_db(fleet_db).batch(seed_history.insert_stmts(seed_history.reference_rows()))
    return fleet_db


# --- Who may read the queue ------------------------------------------------------------------


def test_the_queue_needs_a_login(client):
    assert client.get("/api/exceptions").status_code == 401


def test_drivers_cannot_see_exceptions(client):
    log_in(client, "driver1@demo.test")
    assert client.get("/api/exceptions").status_code == 403


@pytest.mark.parametrize("email", STAFF_EMAILS)
def test_every_staff_role_can_read_every_view(client, email):
    log_in(client, email)
    for view in ("mine", "unassigned", "all_open", "waiting", "resolved_today"):
        assert queue(client, view)["view"] == view


def test_an_unknown_view_is_refused(client):
    log_in(client, "dana@demo.test")
    assert client.get("/api/exceptions", params={"view": "everything"}).status_code == 422


# --- The seeded queue --------------------------------------------------------------------------


def test_all_open_is_sorted_by_score_then_oldest(client):
    log_in(client, "dana@demo.test")
    body = queue(client)
    rows = body["rows"]
    assert len(rows) == body["counts"]["all_open"] == 10
    assert [(-r["score"], r["detected_at"]) for r in rows] == sorted((-r["score"], r["detected_at"]) for r in rows)
    top = rows[0]
    assert (top["type"], top["customer"]["segment"]) == ("damaged", "key_account")  # Lehigh Valley's crushed supplies
    for row in rows:
        assert row["status"] != "resolved"
        assert row["score"] == sum(f["points"] for f in row["factors"])
        assert len(row["factors"]) == 6 and len(row["chips"]) <= 3
        assert row["chips"] == sorted(row["chips"], key=lambda c: -c["points"])


def test_views_split_the_open_cases(client, db):
    log_in(client, "dana@demo.test")
    body = queue(client, "mine")
    dana = staff_id(db, "dana@demo.test")
    assert body["rows"] and all(r["owner"]["id"] == dana and r["status"] != "resolved" for r in body["rows"])
    assert all(r["owner"] is None for r in queue(client, "unassigned")["rows"])
    assert all(r["status"] == "waiting" and r["waiting_on"] for r in queue(client, "waiting")["rows"])
    counts = body["counts"]
    assert counts["unassigned"] + sum(1 for r in queue(client)["rows"] if r["owner"]) == counts["all_open"]


def test_resolved_today_is_newest_first(client, db):
    log_in(client, "lena@demo.test")
    body = queue(client, "resolved_today")
    rows = body["rows"]
    since = to_iso(start_of_today(now()))
    expected = sync_db(db).all("SELECT id FROM exceptions WHERE status = 'resolved' AND resolved_at >= ?", (since,))
    assert {r["id"] for r in rows} == {e["id"] for e in expected}
    assert all(r["status"] == "resolved" and r["outcome"] for r in rows)
    assert [r["resolved_at"] for r in rows] == sorted((r["resolved_at"] for r in rows), reverse=True)
    assert body["counts"]["mine"] == 0  # customer service owns nothing


def test_a_row_has_what_the_queue_shows(client):
    log_in(client, "dana@demo.test")
    row = queue(client)["rows"][0]
    assert {"score", "factors", "chips", "type", "status", "owner", "customer", "promised_by", "age_minutes",
            "route", "tracking_number", "version"} <= set(row)
    assert row["route"] == {"code": "PA-3", "carrier": "Keystone Freight", "carrier_kind": "contract"}
    assert row["age_minutes"] >= 239  # detected 4h ago


# --- Driver reports Not delivered ---------------------------------------------------------------


def test_driver_reports_damaged_and_the_case_is_queued(client, db):
    log_in(client, "driver1@demo.test")
    delivery = client.post("/api/me/start-delivery").json()["out_for_delivery"][0]
    board = client.post(f"/api/deliveries/{delivery['delivery_id']}/result",
                        json={"success": False, "reason_code": "damaged", "reason": "Box is soaked through"}).json()
    assert board["history"][0]["reason_code"] == "damaged"
    order_id = delivery["id"]

    case = open_case(db, order_id)
    assert (case["type"], case["status"], case["detected_by"]) == ("damaged", "open", "driver_report")
    assert (case["driver_text"], case["driver_sentiment_status"], case["version"]) == ("Box is soaked through", "none", 1)
    assert repo.get_order(db, order_id)["status"] == "under-review"
    assert repo.get_delivery(db, delivery["delivery_id"])["reason_code"] == "damaged"
    assert [(e["event_type"], e["note"]) for e in events(db, order_id)][-2:] == [
        ("out_for_delivery", None), ("not_delivered", "Box is soaked through")]
    assert [(a["action_type"], a["to_status"], a["staff_id"]) for a in history(db, case["id"])] == [("opened", "open", None)]

    client.cookies.clear()
    log_in(client, "dana@demo.test")
    row = next(r for r in queue(client)["rows"] if r["id"] == case["id"])
    assert row["score"] == sum(f["points"] for f in row["factors"])
    factors = {f["key"]: f for f in row["factors"]}
    assert factors["severity"]["label"] == "Damaged" and factors["severity"]["points"] == 15
    assert factors["driver_sentiment"]["label"] == "Driver: not analyzed"
    assert factors["driver_sentiment"]["text"] == "Box is soaked through"
    assert row in queue(client, "unassigned")["rows"]


def test_a_damaged_report_tops_an_otherwise_calm_queue(places_db, make_client):
    client = make_client(places_db)
    calm = services.create_order(places_db, order_fields(customer_id=1))  # occasional, due next business day: driver 1
    urgent = services.create_order(  # a key account, due in an hour: driver 2
        places_db, order_fields(customer_id=22, promised_by=now() + timedelta(hours=1)))
    services.report_result(places_db, 1, out_for_delivery(places_db, 1)["id"], False, reason_code="nobody_home")
    services.report_result(places_db, 2, out_for_delivery(places_db, 2)["id"], False, reason_code="damaged")
    log_in(client, "jamal@demo.test")
    rows = queue(client)["rows"]
    assert [r["order_id"] for r in rows] == [urgent["id"], calm["id"]]
    top = rows[0]
    assert [c["key"] for c in top["chips"]] == ["deadline", "segment", "severity"]
    assert top["score"] == sum(f["points"] for f in top["factors"]) == 26 + 15 + 15
    assert rows[1]["score"] == 3 + 6  # occasional, failed attempt, deadline 8h+ away


def test_not_delivered_needs_a_reason_code(client):
    log_in(client, "driver1@demo.test")
    delivery = client.post("/api/me/start-delivery").json()["out_for_delivery"][0]["delivery_id"]
    path = f"/api/deliveries/{delivery}/result"
    assert client.post(path, json={"success": False, "reason": "No one home"}).status_code == 422
    assert client.post(path, json={"success": False, "reason_code": "lost"}).status_code == 422
    assert client.post(path, json={"success": True, "reason_code": "damaged"}).status_code == 422
    assert client.post(path, json={"success": False, "reason_code": "refused"}).status_code == 200


def test_a_second_failure_attaches_to_the_open_case(db):
    first = out_for_delivery(db)
    order_id = first["order_id"]
    services.report_result(db, 1, first["id"], False, reason="Nobody answered", reason_code="nobody_home")
    case = open_case(db, order_id)

    # Back to dispatch for a redelivery: a driver who hasn't started gives it a slot.
    services.requeue_order(db, order_id, staff_id(db, "jamal@demo.test"))
    assert repo.get_order(db, order_id)["status"] == "assigned"
    driver = repo.active_assignment(db, order_id)["driver_id"]
    second = next(d for d in services.start_delivery(db, driver) if d["order_id"] == order_id)
    services.report_result(db, driver, second["id"], False, reason="Box got crushed on the stairs",
                           reason_code="damaged")

    cases_now = sync_db(db).all("SELECT * FROM exceptions WHERE order_id = ?", (order_id,))
    assert len(cases_now) == 1
    after = cases_now[0]
    assert after["type"] == "failed_attempt"  # a specific type stays; the dispatcher can change it
    assert after["driver_text"] == "Box got crushed on the stairs"
    assert after["version"] == case["version"] + 2  # the requeue and the second report
    assert [a["action_type"] for a in history(db, case["id"])] == ["opened", "scheduled_redelivery", "event_added"]


def test_requeue_is_logged_on_the_case_as_a_redelivery(client, db):
    delivery = out_for_delivery(db)
    order_id = delivery["order_id"]
    services.report_result(db, 1, delivery["id"], False, reason_code="wrong_address")
    log_in(client, "jamal@demo.test")
    assert client.post(f"/api/orders/{order_id}/requeue").json()["status"] == "assigned"  # took a free slot
    case = open_case(db, order_id)
    assert case["status"] == "open" and case["version"] == 2
    last = history(db, case["id"])[-1]
    assert (last["action_type"], last["staff_id"]) == ("scheduled_redelivery", staff_id(db, "jamal@demo.test"))


def test_delivering_an_order_with_an_open_case_logs_how_late_it_was(db):
    delivery = out_for_delivery(db)
    order_id = delivery["order_id"]
    set_deadline(db, order_id, now() - timedelta(minutes=52))
    assert run(cases.detect_delays(db, now())) == 1
    case = open_case(db, order_id)
    services.report_result(db, 1, delivery["id"], True)
    after = open_case(db, order_id)
    assert after["status"] == "open" and after["version"] == case["version"] + 1  # a dispatcher resolves it
    note = history(db, case["id"])[-1]["note"]
    assert note.startswith("Delivered at ") and note.endswith("(52 min late)")
    assert events(db, order_id)[-1]["event_type"] == "delivered"


# --- The delay rule --------------------------------------------------------------------------------


def test_the_delay_rule_opens_one_case_per_late_order(client, db):
    delivery = out_for_delivery(db)
    set_deadline(db, delivery["order_id"], now() - timedelta(minutes=5))
    log_in(client, "dana@demo.test")
    before = queue(client)["counts"]["all_open"]
    rows = queue(client)["rows"]
    assert queue(client)["counts"]["all_open"] == before  # reading again changes nothing
    case = next(r for r in rows if r["order_id"] == delivery["order_id"])
    assert (case["type"], case["detected_by"], case["status"]) == ("delay", "past_promised_by", "open")
    assert sync_db(db).first("SELECT COUNT(*) AS n FROM exceptions WHERE order_id = ?", (delivery["order_id"],))["n"] == 1
    opened = history(db, case["id"])
    assert len(opened) == 1 and "still out for delivery" in opened[0]["note"]


def test_the_delay_rule_is_idempotent(db):
    late = [o["id"] for o in repo.list_orders(db, "pending") if o["tracking_number"] in DEMO_TRACKING][:3]
    for order_id in late:
        set_deadline(db, order_id, now() - timedelta(hours=1))
    assert run(cases.detect_delays(db, now())) == 3
    assert run(cases.detect_delays(db, now())) == 0


def test_the_delay_rule_leaves_a_handled_order_alone(db):
    order_id = [o["id"] for o in repo.list_orders(db, "pending") if o["tracking_number"] in DEMO_TRACKING][0]
    set_deadline(db, order_id, now() - timedelta(hours=1))
    run(cases.detect_delays(db, now()))
    case = open_case(db, order_id)
    sync_db(db).run("UPDATE exceptions SET status = 'resolved', outcome = 'no_action_needed', resolved_at = ?"
                    " WHERE id = ?", (to_iso(now()), case["id"]))
    assert run(cases.detect_delays(db, now())) == 0  # someone handled it after the deadline


def test_the_delay_rule_skips_delivered_and_failed_orders(db):
    first, second = services.start_delivery(db, 1)[:2]
    services.report_result(db, 1, first["id"], True)
    services.report_result(db, 1, second["id"], False, reason_code="nobody_home")
    for d in (first, second):
        set_deadline(db, d["order_id"], now() - timedelta(hours=1))
    run(cases.detect_delays(db, now()))
    assert open_case(db, first["order_id"]) is None
    assert open_case(db, second["order_id"])["type"] == "failed_attempt"


def test_a_late_order_that_fails_takes_the_drivers_type(db):
    delivery = out_for_delivery(db)
    set_deadline(db, delivery["order_id"], now() - timedelta(hours=1))
    run(cases.detect_delays(db, now()))
    case = open_case(db, delivery["order_id"])
    services.report_result(db, 1, delivery["id"], False, reason="Crushed", reason_code="damaged")
    after = open_case(db, delivery["order_id"])
    assert after["id"] == case["id"] and after["type"] == "damaged"
    assert [a["action_type"] for a in history(db, case["id"])] == ["opened", "event_added", "type_changed"]


# --- Two signals at once ------------------------------------------------------------------------------


def test_a_stale_read_still_gives_one_case(db, monkeypatch):
    """The driver's report read "no case", but the delay rule opened one just before its batch."""
    delivery = out_for_delivery(db)
    set_deadline(db, delivery["order_id"], now() - timedelta(hours=1))
    run(cases.detect_delays(db, now()))
    real = real_repo.open_case_for_order
    calls = []

    async def stale_once(database, order_id):
        calls.append(order_id)
        return None if len(calls) == 1 else await real(database, order_id)

    monkeypatch.setattr(real_repo, "open_case_for_order", stale_once)
    services.report_result(db, 1, delivery["id"], False, reason_code="refused")
    assert len(calls) == 2  # the guard refused the first plan; the retry attached
    rows = sync_db(db).all("SELECT * FROM exceptions WHERE order_id = ?", (delivery["order_id"],))
    assert len(rows) == 1 and rows[0]["type"] == "refused"


@pytest.mark.parametrize("attempt", range(3))
def test_two_simultaneous_signals_give_one_case(db, attempt):
    delivery = out_for_delivery(db)
    order_id = delivery["order_id"]
    set_deadline(db, order_id, now() - timedelta(hours=1))
    barrier = threading.Barrier(2)

    def driver(_):
        barrier.wait()
        services.report_result(db, 1, delivery["id"], False, reason_code="damaged")

    def delay_rule(_):
        barrier.wait()
        run(cases.detect_delays(db, now()))

    with ThreadPoolExecutor(2) as pool:
        for future in [pool.submit(driver, 0), pool.submit(delay_rule, 0)]:
            future.result()
    rows = sync_db(db).all("SELECT * FROM exceptions WHERE order_id = ?", (order_id,))
    assert len(rows) == 1 and rows[0]["type"] == "damaged"


def test_a_conflict_that_keeps_happening_is_reported(db, monkeypatch):
    """Every read misses the open case: three tries, then a 409, and nothing is saved."""
    delivery = out_for_delivery(db)
    set_deadline(db, delivery["order_id"], now() - timedelta(hours=1))
    run(cases.detect_delays(db, now()))

    async def never_sees_it(database, order_id):
        return None

    monkeypatch.setattr(real_repo, "open_case_for_order", never_sees_it)
    with pytest.raises(ConflictError):
        services.report_result(db, 1, delivery["id"], False, reason_code="other")
    assert repo.get_delivery(db, delivery["id"])["finished_at"] is None


# --- Store intake ---------------------------------------------------------------------------------------


def test_intake_logs_the_order_and_sets_the_default_deadline(client, db):
    before = now()
    body = client.post("/api/intake/orders", json=order_fields()).json()
    assert body["promised_by"] in {to_iso(next_business_day_deadline(t)) for t in (before, now())}
    placed = events(db, body["id"])
    assert [(e["source"], e["event_type"]) for e in placed] == [("store", "order_placed")]


def test_intake_takes_a_customer_and_a_deadline(client, db):
    due = (now() + timedelta(hours=5)).isoformat()
    body = client.post("/api/intake/orders", json=order_fields(customer_id=22, promised_by=due)).json()
    order = repo.get_order(db, body["id"])
    assert order["customer_id"] == 22 and order["promised_by"] == body["promised_by"] == to_iso(parse_iso(due))


@pytest.mark.parametrize(
    "extra",
    [
        {"customer_id": 999},
        {"customer_id": 0},
        {"promised_by": "2020-01-01T17:00:00Z"},
        {"promised_by": "2030-01-01T17:00:00"},  # no time zone
    ],
)
def test_intake_refuses_a_bad_customer_or_deadline(client, extra):
    response = client.post("/api/intake/orders", json=order_fields(**extra))
    assert response.status_code == 422
    assert list(extra)[0] in str(response.json()["detail"])


def test_starting_a_run_logs_out_for_delivery_events(db):
    started = services.start_delivery(db, 2)
    for delivery in started:
        assert events(db, delivery["order_id"])[-1]["event_type"] == "out_for_delivery"
