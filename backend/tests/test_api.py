"""The HTTP layer: who may call what, what each route returns, and how errors look."""

import pytest

from tests.sync import repo, services, sync_db
from app import seed_data
from app.config import settings
from tests.conftest import TEST_PASSWORD
from tests.helpers import DEMO_TRACKING, live_counts, order_fields

MANAGER_ROUTES = [
    ("get", "/api/orders"),
    ("get", "/api/drivers"),
    ("post", "/api/orders/auto-assign"),
    ("post", "/api/orders/reset-demo"),
    ("post", "/api/orders/reset-empty"),
    ("post", "/api/orders/1/assign"),
    ("post", "/api/orders/1/unassign"),
    ("post", "/api/orders/1/requeue"),
]
DRIVER_ROUTES = [
    ("get", "/api/me/orders"),
    ("post", "/api/me/start-delivery"),
    ("post", "/api/me/finish-delivery"),
    ("post", "/api/deliveries/1/result"),
]


@pytest.fixture
def client(db, make_client):
    return make_client(db)  # seeded: 12 assigned (3 per driver), 8 pending


@pytest.fixture
def fleet_client(fleet_db, make_client):
    return make_client(fleet_db)  # four free drivers, no orders


def log_in(client, email):
    response = client.post("/api/auth/login", json={"email": email, "password": TEST_PASSWORD})
    assert response.status_code == 200
    return client


def call(client, method, path, json=None):
    return client.request(method.upper(), path, json=json)


def intake(client, **overrides):
    return client.post("/api/intake/orders", json=order_fields(**overrides))


# --- Who may call what ---------------------------------------------------------


@pytest.mark.parametrize("method,path", MANAGER_ROUTES + DRIVER_ROUTES)
def test_every_route_needs_a_login(client, method, path):
    assert call(client, method, path, json={}).status_code == 401


@pytest.mark.parametrize("method,path", MANAGER_ROUTES)
def test_drivers_cannot_use_manager_routes(client, method, path):
    log_in(client, "driver1@demo.test")
    assert call(client, method, path, json={"driver_id": 1}).status_code == 403


@pytest.mark.parametrize("method,path", DRIVER_ROUTES)
def test_the_manager_cannot_use_driver_routes(client, method, path):
    log_in(client, "jamal@demo.test")
    assert call(client, method, path, json={"success": True}).status_code == 403


def test_a_driver_only_sees_their_own_orders(client, db):
    log_in(client, "driver2@demo.test")
    board = client.get("/api/me/orders").json()
    assert board["driver"]["id"] == 2
    assert len(board["assigned"]) == 3
    own = {o["id"] for o in repo.driver_orders(db, 2, "assigned")}
    assert {o["id"] for o in board["assigned"]} == own
    others = {o["id"] for o in repo.list_orders(db, "assigned")} - own
    assert not own & others and len(others) == 9


def test_a_driver_cannot_report_someone_elses_delivery(client, db):
    delivery = services.start_delivery(db, 1)[0]
    log_in(client, "driver2@demo.test")
    response = client.post(f"/api/deliveries/{delivery['id']}/result", json={"success": True})
    assert response.status_code == 404
    assert repo.get_order(db, delivery["order_id"])["status"] == "out-for-delivery"


def test_a_driver_cannot_start_someone_elses_delivery(client, db):
    log_in(client, "driver2@demo.test")
    client.post("/api/me/start-delivery")
    assert {o["status"] for o in repo.driver_orders(db, 1, "assigned")} == {"assigned"}
    assert len(repo.driver_orders(db, 2, "out-for-delivery")) == 3


# --- Manager -------------------------------------------------------------------


def test_manager_sees_orders_with_their_drivers(client):
    log_in(client, "jamal@demo.test")
    orders = [o for o in client.get("/api/orders").json() if o["tracking_number"] in DEMO_TRACKING]
    assert len(orders) == 20
    first = orders[0]
    assert first["status"] == "assigned" and first["driver_name"] and first["driver_id"]
    assert all(o["driver_id"] is None for o in orders if o["status"] == "pending")


def test_order_board_shows_only_fleet_orders_and_recent_completions(client, db):
    log_in(client, "jamal@demo.test")
    board = {o["id"] for o in client.get("/api/orders").json()}
    expected = sync_db(db).all(
        "SELECT o.id FROM orders o LEFT JOIN routes r ON r.id = o.route_id LEFT JOIN carriers c ON c.id = r.carrier_id"
        " WHERE (c.kind IS NULL OR c.kind = 'company')"
        " AND (o.status != 'completed' OR o.updated_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-24 hours'))"
    )
    assert board == {row["id"] for row in expected}
    assert len(board) < 100  # the 30 days of history stay off the board


def test_manager_can_filter_by_status(client):
    log_in(client, "jamal@demo.test")
    assert len(client.get("/api/orders", params={"status": "pending"}).json()) == 8
    assert client.get("/api/orders", params={"status": "nonsense"}).status_code == 422


def test_manager_sees_driver_states(client, db):
    log_in(client, "jamal@demo.test")
    assert [d["state"] for d in client.get("/api/drivers").json()] == ["full"] * 4
    services.start_delivery(db, 1)
    assert client.get("/api/drivers").json()[0]["state"] == "out"
    assert "password_hash" not in client.get("/api/drivers").text


def test_manager_assigns_unassigns_and_reassigns(fleet_client, fleet_db):
    order = services.create_order(fleet_db, order_fields())  # lands on driver 1
    log_in(fleet_client, "jamal@demo.test")
    moved = fleet_client.post(f"/api/orders/{order['id']}/assign", json={"driver_id": 3}).json()
    assert moved["driver_id"] == 3 and moved["status"] == "assigned"
    held = fleet_client.post(f"/api/orders/{order['id']}/unassign").json()
    assert held["status"] == "pending" and held["driver_id"] is None
    assert fleet_client.post("/api/orders/auto-assign").json() == {"assigned": 1}
    assert fleet_client.post(f"/api/orders/{order['id']}/assign", json={"driver_id": 2}).json()["driver_id"] == 2


def test_manager_requeues_a_failed_order(client, db):
    delivery = services.start_delivery(db, 1)[0]
    services.report_result(db, 1, delivery["id"], success=False, reason="Door locked", reason_code="nobody_home")
    log_in(client, "jamal@demo.test")
    review = [o for o in client.get("/api/orders", params={"status": "under-review"}).json() if o["tracking_number"] in DEMO_TRACKING]
    assert len(review) == 1
    assert review[0]["last_failure_reason"] == "Door locked" and review[0]["last_attempt_driver_name"]
    back = client.post(f"/api/orders/{review[0]['id']}/requeue").json()
    # Driver 1 is on a run; the others are full but haven't started, so the redelivery
    # takes the slot of their least urgent order, which goes back to pending.
    assert back["status"] == "assigned" and back["driver_id"] != 1


def test_errors_use_the_right_status_codes(client):
    log_in(client, "jamal@demo.test")
    assert client.post("/api/orders/999/assign", json={"driver_id": 1}).status_code == 404
    assert client.post("/api/orders/999/unassign").status_code == 404
    pending = client.get("/api/orders", params={"status": "pending"}).json()[0]
    full = client.post(f"/api/orders/{pending['id']}/assign", json={"driver_id": 1})
    assert full.status_code == 409 and "3 orders" in full.json()["detail"]
    assert client.post(f"/api/orders/{pending['id']}/unassign").status_code == 409
    assert client.post(f"/api/orders/{pending['id']}/assign", json={}).status_code == 422


# --- Driver --------------------------------------------------------------------


def test_driver_runs_a_full_delivery_through_the_api(client, db):
    log_in(client, "driver1@demo.test")
    board = client.post("/api/me/start-delivery").json()
    assert board["assigned"] == [] and len(board["out_for_delivery"]) == 3
    assert board["driver"]["state"] == "out"
    first, second, third = [o["delivery_id"] for o in board["out_for_delivery"]]

    board = client.post(f"/api/deliveries/{first}/result", json={"success": True}).json()
    assert len(board["out_for_delivery"]) == 2 and board["history"][0]["outcome"] == "success"
    board = client.post(f"/api/deliveries/{second}/result", json={"success": False, "reason": "No one home", "reason_code": "nobody_home"}).json()
    assert board["history"][0]["failure_reason"] == "No one home"
    board = client.post(f"/api/deliveries/{third}/result", json={"success": True}).json()

    # Everything is reported, but the driver is not free until they finish the run.
    assert board["out_for_delivery"] == [] and board["assigned"] == []
    assert board["driver"]["state"] == "returning"

    board = client.post("/api/me/finish-delivery").json()
    assert len(board["assigned"]) == 3
    assert board["driver"]["state"] == "full"
    # Newest first: this run's three, then the seeded failed delivery behind driver 1's open case.
    assert [h["delivery_id"] for h in board["history"][:3]] == [third, second, first]
    assert [h["outcome"] for h in board["history"][3:]] == ["failed"]
    assert live_counts(db) == {"assigned": 12, "completed": 2, "under-review": 1, "pending": 5}


def test_driver_errors(client):
    log_in(client, "driver1@demo.test")
    client.post("/api/me/start-delivery")
    again = client.post("/api/me/start-delivery")
    assert again.status_code == 409 and "already out" in again.json()["detail"]
    assert client.post("/api/deliveries/999/result", json={"success": True}).status_code == 404
    assert client.post("/api/deliveries/1/result", json={}).status_code == 422
    too_long = client.post("/api/deliveries/1/result", json={"success": False, "reason": "x" * 501, "reason_code": "other"})
    assert too_long.status_code == 422


def test_finish_errors_and_manager_view(client, db):
    log_in(client, "driver1@demo.test")
    assert client.post("/api/me/finish-delivery").status_code == 409  # no run
    board = client.post("/api/me/start-delivery").json()
    assert client.post("/api/me/finish-delivery").status_code == 409  # orders still out
    for o in board["out_for_delivery"]:
        client.post(f"/api/deliveries/{o['delivery_id']}/result", json={"success": True})
    log_in(client, "jamal@demo.test")
    driver1 = client.get("/api/drivers").json()[0]
    assert driver1["state"] == "returning" and driver1["on_run"] is True


def test_starting_with_nothing_assigned_is_a_conflict(fleet_client):
    log_in(fleet_client, "driver1@demo.test")
    assert fleet_client.post("/api/me/start-delivery").status_code == 409


# --- Intake (the store) --------------------------------------------------------


def test_store_creates_an_order_without_logging_in(fleet_client, fleet_db):
    response = intake(fleet_client)
    assert response.status_code == 201
    body = response.json()
    assert body["tracking_number"].startswith("TRK-") and body["status"] == "assigned"
    assert set(body) == {"id", "tracking_number", "status", "promised_by", "city", "state", "route_code",
                         "carrier_kind", "carrier_name", "customer_id", "segment"}
    assert (body["city"], body["state"], body["route_code"], body["carrier_kind"]) == ("Newark", "NJ", "NJ-7", "company")
    assert body["segment"] == "occasional"  # a new customer, made from the phone number
    assert repo.get_order(fleet_db, body["id"])["customer_name"] == "Test Customer"


def test_store_order_waits_when_every_driver_is_full(client):
    assert intake(client).json()["status"] == "pending"


def test_intake_strips_whitespace(fleet_client, fleet_db):
    body = intake(fleet_client, customer_name="  Ada Lovelace  ").json()
    assert repo.get_order(fleet_db, body["id"])["customer_name"] == "Ada Lovelace"


@pytest.mark.parametrize(
    "field,value",
    [
        ("customer_name", "A"),
        ("customer_name", "x" * 101),
        ("customer_phone", "12345"),
        ("customer_phone", "call me maybe"),
        ("customer_phone", "1" * 21),
        ("address", "Hi"),
        ("city", ""),
        ("package_description", "x"),
        ("weight_kg", 0),
        ("weight_kg", -2),
        ("weight_kg", 100.5),
        ("weight_kg", "heavy"),
    ],
)
def test_intake_rejects_bad_fields(fleet_client, field, value):
    response = intake(fleet_client, **{field: value})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == field


def test_intake_requires_every_field(fleet_client):
    payload = order_fields()
    del payload["city"]
    response = fleet_client.post("/api/intake/orders", json=payload)
    assert response.status_code == 422 and response.json()["detail"][0]["loc"][-1] == "city"


def test_intake_refuses_fields_it_owns(fleet_client, fleet_db):
    response = intake(fleet_client, status="completed", tracking_number="TRK-HACKED")
    assert response.status_code == 422
    assert repo.list_orders(fleet_db) == []


def test_intake_key_is_enforced_when_configured(fleet_client, monkeypatch):
    monkeypatch.setattr(settings, "intake_api_key", "s3cret")
    assert intake(fleet_client).status_code == 401
    assert fleet_client.post("/api/intake/orders", json=order_fields(), headers={"x-intake-key": "wrong"}).status_code == 401
    ok = fleet_client.post("/api/intake/orders", json=order_fields(), headers={"x-intake-key": "s3cret"})
    assert ok.status_code == 201


def test_store_origin_gets_cors_headers_only_when_allowed(fleet_client, monkeypatch):
    monkeypatch.setattr(settings, "intake_allowed_origins", ["https://store.example.com"])
    store = {"origin": "https://store.example.com"}
    preflight = fleet_client.options("/api/intake/orders", headers={**store, "access-control-request-method": "POST"})
    assert preflight.status_code == 204
    assert preflight.headers["access-control-allow-origin"] == "https://store.example.com"
    assert "x-intake-key" in preflight.headers["access-control-allow-headers"]
    posted = fleet_client.post("/api/intake/orders", json=order_fields(), headers=store)
    assert posted.headers["access-control-allow-origin"] == "https://store.example.com"

    stranger = {"origin": "https://evil.example.com"}
    assert fleet_client.options("/api/intake/orders", headers=stranger).status_code == 403
    assert "access-control-allow-origin" not in fleet_client.post("/api/intake/orders", json=order_fields(), headers=stranger).headers


def test_store_lists_customers_key_accounts_first(client):
    response = client.get("/api/intake/customers")  # no login: the store is not a user
    assert response.status_code == 200
    customers = response.json()
    assert len(customers) == 40
    assert set(customers[0]) == {"id", "name", "segment", "phone"}
    order = {"key_account": 0, "business": 1, "occasional": 2}
    keys = [(order[c["segment"]], c["name"]) for c in customers]
    assert keys == sorted(keys)
    lehigh = next(c for c in customers if c["name"] == "Lehigh Valley Medical Supply")
    assert lehigh == {"id": 22, "name": "Lehigh Valley Medical Supply", "segment": "key_account", "phone": "+1 610-555-0187"}


def test_store_customer_list_is_empty_without_customers(people_db, make_client):
    assert make_client(people_db).get("/api/intake/customers").json() == []


def test_customer_list_needs_the_intake_key_when_configured(client, monkeypatch):
    monkeypatch.setattr(settings, "intake_api_key", "s3cret")
    assert client.get("/api/intake/customers").status_code == 401
    assert client.get("/api/intake/customers", headers={"x-intake-key": "wrong"}).status_code == 401
    assert client.get("/api/intake/customers", headers={"x-intake-key": "s3cret"}).status_code == 200


def test_store_origin_may_read_customers_across_origins(fleet_client, monkeypatch):
    monkeypatch.setattr(settings, "intake_allowed_origins", ["https://store.example.com"])
    store = {"origin": "https://store.example.com"}
    preflight = fleet_client.options(
        "/api/intake/customers",
        headers={**store, "access-control-request-method": "GET", "access-control-request-headers": "x-intake-key"},
    )
    assert preflight.status_code == 204
    assert "GET" in preflight.headers["access-control-allow-methods"]
    listed = fleet_client.get("/api/intake/customers", headers=store)
    assert listed.headers["access-control-allow-origin"] == "https://store.example.com"
    stranger = {"origin": "https://evil.example.com"}
    assert "access-control-allow-origin" not in fleet_client.get("/api/intake/customers", headers=stranger).headers


def test_other_routes_never_get_cors_headers(fleet_client, monkeypatch):
    monkeypatch.setattr(settings, "intake_allowed_origins", ["https://store.example.com"])
    response = fleet_client.get("/api/health", headers={"origin": "https://store.example.com"})
    assert "access-control-allow-origin" not in response.headers


def test_database_refusals_show_a_generic_message(client, db, monkeypatch):
    # A stale read slips past the Python checks and is stopped by the database.
    log_in(client, "jamal@demo.test")
    pending = repo.pending_orders(db)[0]
    stale = dict(pending)
    services.unassign_order(db, repo.driver_orders(db, 1, "assigned")[0]["id"])  # makes room on driver 1
    services.assign_order(db, pending["id"], 1)
    monkeypatch.setattr(repo, "get_order", lambda database, order_id: stale)
    response = client.post(f"/api/orders/{pending['id']}/assign", json={"driver_id": 1})
    assert response.status_code == 409
    assert "constraint" not in response.text.lower() and "trigger" not in response.text.lower()


# --- Reset the demo data -------------------------------------------------------------


def test_reset_demo_puts_the_starting_orders_back(client, db):
    # Make a mess: a driver starts and fails a delivery, and the store sends one more order.
    log_in(client, "driver1@demo.test")
    deliveries = client.post("/api/me/start-delivery").json()["out_for_delivery"]
    client.post(f"/api/deliveries/{deliveries[0]['delivery_id']}/result", json={"success": False, "reason": "x", "reason_code": "other"})
    intake(client)
    client.cookies.clear()

    log_in(client, "jamal@demo.test")
    response = client.post("/api/orders/reset-demo")
    assert response.status_code == 200
    assert response.json()["counts"] == repo.count_orders_by_status(db)
    assert response.json()["orders"] == sum(repo.count_orders_by_status(db).values())
    assert live_counts(db) == {"assigned": 12, "pending": 8}
    assert len(repo.drivers_with_load(db)) == 4  # people are kept
    # The mess's delivery is gone; what's left are the seeded attempts behind the recent cases, all finished.
    attempts = sync_db(db).all("SELECT o.tracking_number, d.finished_at FROM deliveries d JOIN orders o ON o.id = d.order_id")
    held = {o["tracking_number"] for o in repo.list_orders(db, "under-review")}
    assert len(held) == 6
    assert held <= {a["tracking_number"] for a in attempts} <= {c["tracking"] for c in seed_data.RECENT_CASES}
    assert all(a["finished_at"] for a in attempts)


def test_reset_demo_is_the_same_every_time(client, db):
    log_in(client, "jamal@demo.test")
    before = [(o["tracking_number"], o["customer_name"]) for o in repo.list_orders(db)]
    client.post("/api/orders/reset-demo")
    client.post("/api/orders/reset-demo")
    assert [(o["tracking_number"], o["customer_name"]) for o in repo.list_orders(db)] == before


def test_reset_empty_leaves_no_orders(client, db):
    log_in(client, "driver1@demo.test")
    client.post("/api/me/start-delivery")  # an open delivery, to be thrown away too
    client.cookies.clear()

    log_in(client, "jamal@demo.test")
    response = client.post("/api/orders/reset-empty")
    assert response.status_code == 200
    assert response.json() == {"orders": 0, "counts": {}}
    assert repo.list_orders(db) == []
    assert sync_db(db).first("SELECT COUNT(*) AS n FROM deliveries")["n"] == 0
    assert len(repo.drivers_with_load(db)) == 4  # people are kept


def test_orders_created_after_reset_empty_are_assigned(client, db):
    log_in(client, "jamal@demo.test")
    client.post("/api/orders/reset-empty")
    order = intake(client).json()
    assert order["status"] == "assigned"  # all four drivers are free again
    client.post("/api/orders/reset-demo")
    assert live_counts(db) == {"assigned": 12, "pending": 8}


def test_worker_settings_reach_the_store_preflight(monkeypatch):
    """In the Worker, INTAKE_ALLOWED_ORIGINS arrives in the request's env, not os.environ.
    It must be applied before the CORS check, also on an OPTIONS preflight, which never
    reaches the app itself (the bug: the live store's preflight got 403)."""
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr(settings, "intake_allowed_origins", [])

    class WorkerEnv:
        INTAKE_ALLOWED_ORIGINS = "https://store.example.com"

    async def in_worker(scope, receive, send):
        if scope["type"] == "http":
            scope["env"] = WorkerEnv()
        await app(scope, receive, send)

    with TestClient(in_worker) as worker:
        preflight = worker.options("/api/intake/orders", headers={
            "origin": "https://store.example.com", "access-control-request-method": "POST"})
    assert preflight.status_code == 204
    assert preflight.headers["access-control-allow-origin"] == "https://store.example.com"
