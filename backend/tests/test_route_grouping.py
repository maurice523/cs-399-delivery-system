"""Route grouping and the input rules: the served cities (route_cities and its backfill),
what the store's intake accepts (city, deadline, customer), the cities endpoints, the
route-grouped planner and swap, address corrections on a case, the full loop, and the
delivered rule on a store order that arrived on the first attempt."""

import shutil
from datetime import datetime, timedelta, timezone

import pytest

from app import db as db_module
from app import repo as real_repo
from app import seed_data, seed_history
from app.config import settings
from app.db import Database, to_iso
from app.services import plan_auto_assignments, plan_swaps
from tests.conftest import TEST_PASSWORD
from tests.helpers import order_fields
from tests.sync import repo, seed_module, services, sync_db
from tests.test_case_workspace import act, failed_case, history, log_in, page
from tests.test_import import csv_text, event_row, imported

ALL_CITIES = {(city, r["code"]) for r in seed_data.ROUTES for city, _ in r["cities"]}


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def route_id(code: str) -> int:
    return next(r["id"] for r in seed_data.ROUTES if r["code"] == code)


def intake(client, **overrides):
    return client.post("/api/intake/orders", json=order_fields(**overrides))


def customers_count(db) -> int:
    return sync_db(db).first("SELECT COUNT(*) AS n FROM customers")["n"]


@pytest.fixture
def store(fleet_db, make_client):
    return make_client(fleet_db)  # four free drivers, the reference data, no orders


@pytest.fixture
def dana(db, make_client):
    return log_in(make_client(db), "dana@demo.test")


# --- route_cities: one list of served cities --------------------------------------------------


def test_route_cities_match_the_seed_routes(empty_db):
    rows = sync_db(empty_db).all("SELECT city, route_code FROM route_cities")
    assert {(r["city"], r["route_code"]) for r in rows} == ALL_CITIES
    assert len(rows) == len(ALL_CITIES) == 23
    assert {r["route_code"] for r in rows} == {r["code"] for r in seed_data.ROUTES}  # all 8, fleet and contract


def test_route_cities_survive_every_reset(db):
    services.clear_all_orders(db)  # "Clear all orders" (reset-empty)
    assert len(repo.served_cities(db)) == 23
    services.reset_demo_orders(db)
    assert len(repo.served_cities(db)) == 23
    seed_module.reset(db, TEST_PASSWORD)  # the full reseed deletes and re-adds the routes
    assert len(repo.served_cities(db)) == 23


def test_a_served_city_carries_its_route_state_and_carrier(fleet_db):
    place = repo.served_city(fleet_db, "ALLENTOWN")
    assert place == {"city": "Allentown", "route_id": route_id("PA-3"), "route_code": "PA-3", "state": "PA",
                     "carrier_name": "Keystone Freight", "carrier_kind": "contract"}
    assert repo.served_city(fleet_db, "Springfield") is None


def test_the_migration_backfills_orders_without_a_route(tmp_path, monkeypatch):
    # A database at migration 0006, with orders from before every order had a route.
    before = tmp_path / "before"
    before.mkdir()
    for path in sorted(db_module.MIGRATIONS_DIR.glob("*.sql")):
        if path.name < "0007":
            shutil.copy(path, before / path.name)
    real_dir = db_module.MIGRATIONS_DIR
    monkeypatch.setattr(db_module, "MIGRATIONS_DIR", before)
    db = Database(tmp_path / "old.db")
    db.migrate()
    stamp = to_iso(now())
    driver = real_repo.insert_driver("D", "d@demo.test", "+1 555-0000", "Van", "P1", 3, None)

    def order(tracking, city, **extra):
        return real_repo.insert_order({**order_fields(city=city), "tracking_number": tracking, **extra}, stamp)

    sync_db(db).batch(seed_history.insert_stmts(seed_history.reference_rows()) + [
        driver,
        order("TRK-NEWARK", " newark "),
        order("TRK-ALLEN1", "allentown"),
        order("TRK-ALLEN2", "Allentown"),
        order("TRK-NOWHERE", "Springfield"),
        order("TRK-ROUTED", "philadelphia", route_id=route_id("PA-1"), state="PA"),
    ])
    held = repo.get_order_by_tracking(db, "TRK-ALLEN2")["id"]  # a fleet driver has this one
    sync_db(db).batch([real_repo.add_assignment(held, 1, "auto", stamp),
                       real_repo.set_order_status(held, "assigned", stamp)])

    monkeypatch.setattr(db_module, "MIGRATIONS_DIR", real_dir)
    assert db.migrate() == ["0007_route_cities.sql"]
    got = {o["tracking_number"]: (o["city"], o["route_id"], o["state"]) for o in repo.list_orders(db)}
    assert got == {
        "TRK-NEWARK": ("Newark", route_id("NJ-7"), "NJ"),
        "TRK-ALLEN1": ("Allentown", route_id("PA-3"), "PA"),  # never with the fleet: goes to the carrier
        "TRK-ALLEN2": ("Allentown", None, None),  # a fleet driver holds it: it stays with the fleet
        "TRK-NOWHERE": ("Springfield", None, None),
        "TRK-ROUTED": ("philadelphia", route_id("PA-1"), "PA"),  # already had a route: untouched
    }


# --- The intake: city, deadline and customer --------------------------------------------------


def test_the_intake_stores_the_canonical_city_and_its_route(store, fleet_db):
    response = intake(store, city="  new   BRUNSWICK ")
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["city"], body["state"], body["route_code"], body["carrier_kind"]) == ("New Brunswick", "NJ", "NJ-3",
                                                                                      "company")
    stored = repo.get_order(fleet_db, body["id"])
    assert (stored["city"], stored["route_id"], stored["state"]) == ("New Brunswick", route_id("NJ-3"), "NJ")


def test_the_intake_turns_down_a_city_we_dont_serve(store, fleet_db):
    response = intake(store, city="Springfield")
    assert response.status_code == 422
    assert response.json()["detail"] == [{"type": "value_error", "loc": ["body", "city"],
                                          "msg": "We don't deliver to Springfield yet"}]
    assert repo.list_orders(fleet_db) == []


def test_the_state_never_comes_from_the_client(store):
    assert intake(store, state="CA").status_code == 422


def test_a_store_order_in_a_contract_city_goes_to_the_carrier(store, fleet_db, make_client):
    body = intake(store, city="Allentown").json()
    assert (body["status"], body["carrier_kind"], body["carrier_name"]) == ("pending", "contract", "Keystone Freight")
    assert services.auto_assign(fleet_db) == 0  # never offered to the fleet
    jamal = log_in(make_client(fleet_db), "jamal@demo.test")
    assert body["id"] not in {o["id"] for o in jamal.get("/api/orders").json()}  # not on the order board
    # The carrier's file closes it (before rule 2, every carrier event on a store order was `fleet_order`).
    result = imported(jamal, csv_text(event_row(body["tracking_number"], "delivered", minutes=5)))
    assert result["rows_imported"] == 1 and result["orders_completed"] == 1
    assert repo.get_order(fleet_db, body["id"])["status"] == "completed"


def test_a_carrier_row_on_a_fleet_store_order_is_still_turned_down(store, fleet_db, make_client):
    body = intake(store, city="Newark").json()
    jamal = log_in(make_client(fleet_db), "jamal@demo.test")
    result = imported(jamal, csv_text(event_row(body["tracking_number"], "in_transit")))
    assert [e["code"] for e in result["errors"]] == ["fleet_order"]


@pytest.mark.parametrize("days,status", [(29, 201), (31, 422)])
def test_a_deadline_may_be_at_most_30_days_ahead(store, days, status):
    response = intake(store, promised_by=(now() + timedelta(days=days)).isoformat())
    assert response.status_code == status, response.text
    if status == 422:
        assert response.json()["detail"][0]["loc"][-1] == "promised_by"


def test_a_new_name_becomes_an_occasional_customer_matched_by_phone(store, fleet_db):
    before = customers_count(fleet_db)
    first = intake(store, customer_name="Ada Lovelace", customer_phone="+1 (609) 555-0177").json()
    again = intake(store, customer_name="Ada L.", customer_phone="609-555-0177").json()
    assert first["segment"] == again["segment"] == "occasional"
    assert first["customer_id"] == again["customer_id"]
    assert customers_count(fleet_db) == before + 1
    assert repo.get_customer(fleet_db, first["customer_id"])["name"] == "Ada Lovelace"
    assert repo.get_order(fleet_db, again["id"])["customer_name"] == "Ada L."  # the order keeps what was typed


def test_a_known_phone_links_the_existing_customer(store, fleet_db):
    before = customers_count(fleet_db)
    body = intake(store, customer_name="Front desk", customer_phone="610 555 0187").json()  # Lehigh Valley Medical
    assert (body["customer_id"], body["segment"]) == (22, "key_account")
    assert customers_count(fleet_db) == before


def test_a_picked_customer_works_as_before(store, fleet_db):
    before = customers_count(fleet_db)
    body = intake(store, customer_id=25, customer_phone="+1 555-0199").json()
    assert (body["customer_id"], body["segment"]) == (25, "key_account")
    assert customers_count(fleet_db) == before


def test_a_phone_needs_seven_digits(store):
    response = intake(store, customer_phone="+1 ()- 55")
    assert response.status_code == 422 and response.json()["detail"][0]["loc"][-1] == "customer_phone"


# --- The cities endpoints ---------------------------------------------------------------------


def test_the_store_lists_every_served_city_by_state(store, monkeypatch):
    cities = store.get("/api/intake/cities").json()
    assert {(c["city"], c["route_code"]) for c in cities} == ALL_CITIES
    assert [c["state"] for c in cities] == sorted(c["state"] for c in cities)
    assert {"city": "Allentown", "state": "PA", "route_code": "PA-3", "carrier_kind": "contract"} in cities
    assert {"city": "Newark", "state": "NJ", "route_code": "NJ-7", "carrier_kind": "company"} in cities
    monkeypatch.setattr(settings, "intake_api_key", "s3cret")
    assert store.get("/api/intake/cities").status_code == 401
    assert store.get("/api/intake/cities", headers={"x-intake-key": "s3cret"}).status_code == 200


def test_the_store_may_read_cities_across_origins(store, monkeypatch):
    monkeypatch.setattr(settings, "intake_allowed_origins", ["https://store.example.com"])
    origin = {"origin": "https://store.example.com"}
    preflight = store.options("/api/intake/cities", headers={**origin, "access-control-request-method": "GET"})
    assert preflight.status_code == 204
    assert store.get("/api/intake/cities", headers=origin).headers["access-control-allow-origin"] == origin["origin"]


def test_staff_read_the_cities_with_their_carrier(fleet_db, make_client):
    client = make_client(fleet_db)
    assert client.get("/api/cities").status_code == 401
    cities = log_in(client, "jamal@demo.test").get("/api/cities").json()
    newark = next(c for c in cities if c["city"] == "Newark")
    assert newark == {"city": "Newark", "state": "NJ", "route_code": "NJ-7", "carrier_name": "RouteWise Fleet",
                      "carrier_kind": "company"}


# --- The planner (no database) ------------------------------------------------------------------


def driver(id, assigned=0, on_run=0, max_orders=3):
    return {"id": id, "assigned_count": assigned, "out_count": 0, "on_run": on_run, "max_orders": max_orders}


def order(id, route, redelivery=0):
    return {"id": id, "route_id": route, "is_redelivery": redelivery}


def test_a_driver_fills_up_from_one_route():
    pending = [order(1, 10), order(2, 20), order(3, 10), order(4, 10), order(5, 20)]
    assert plan_auto_assignments(pending, [driver(1), driver(2)]) == [(1, 1), (3, 1), (4, 1), (2, 2), (5, 2)]


def test_a_driver_takes_other_routes_once_theirs_runs_dry():
    pending = [order(1, 10), order(2, 20), order(3, 10)]
    assert plan_auto_assignments(pending, [driver(1), driver(2, assigned=3)]) == [(1, 1), (3, 1), (2, 1)]


def test_another_route_goes_to_an_empty_driver_before_a_half_full_one():
    pending = [order(1, 10), order(2, 20)]
    assert plan_auto_assignments(pending, [driver(1), driver(2)]) == [(1, 1), (2, 2)]


def test_a_driver_already_on_the_route_is_preferred_to_an_emptier_one():
    pending = [order(7, 10)]
    assert plan_auto_assignments(pending, [driver(1), driver(2, assigned=2)], {2: {10}}) == [(7, 2)]


def test_the_most_urgent_order_goes_first_even_on_a_route_nobody_holds():
    pending = [order(9, 30), order(8, 10)]
    assert plan_auto_assignments(pending, [driver(1, assigned=2)], {1: {10}}) == [(9, 1)]


def test_redeliveries_are_placed_before_a_same_route_ordinary_order():
    pending = [order(10, 1, redelivery=1), order(11, 2, redelivery=1), order(12, 1)]
    assert plan_auto_assignments(pending, [driver(1, max_orders=2)]) == [(10, 1), (11, 1)]


def test_orders_without_a_route_go_in_line_to_the_least_loaded_driver():
    pending = [order(1, None), order(2, None), order(3, None)]
    assert plan_auto_assignments(pending, [driver(1), driver(2)]) == [(1, 1), (2, 2), (3, 1)]


def test_a_driver_on_a_run_gets_nothing():
    assert plan_auto_assignments([order(1, 10)], [driver(1, on_run=1)], {1: {10}}) == []


def test_the_swap_prefers_a_driver_on_the_redeliverys_route():
    waiting = [order(50, 20, redelivery=1)]
    candidates = [{"id": 1, "driver_id": 1}, {"id": 2, "driver_id": 2}]  # least urgent first
    assert plan_swaps(waiting, candidates, {1: {10}, 2: {20}}) == [(waiting[0], candidates[1])]
    assert plan_swaps(waiting, candidates, {1: {10}, 2: {30}}) == [(waiting[0], candidates[0])]  # nobody on it
    assert plan_swaps(waiting, candidates) == [(waiting[0], candidates[0])]


def test_each_swap_candidate_is_used_once():
    waiting = [order(50, 20, redelivery=1), order(51, 20, redelivery=1), order(52, 20, redelivery=1)]
    candidates = [{"id": 1, "driver_id": 1}, {"id": 2, "driver_id": 2}]
    pairs = plan_swaps(waiting, candidates, {2: {20}})
    assert [(o["id"], c["id"]) for o, c in pairs] == [(50, 2), (51, 1)]


def test_six_store_orders_on_two_routes_make_two_runs(store, fleet_db):
    cities = ["Newark", "Philadelphia", "Elizabeth", "Norristown", "Jersey City", "King of Prussia"]
    placed = [intake(store, city=c).json() for c in cities]
    runs = {}
    for body in placed:
        runs.setdefault(repo.active_assignment(fleet_db, body["id"])["driver_id"], set()).add(body["route_code"])
    assert sorted(runs.values(), key=sorted) == [{"NJ-7"}, {"PA-1"}]


# --- Address corrections ----------------------------------------------------------------------


def test_a_corrected_address_moves_the_order_and_its_route(dana, db):
    case = failed_case(db, "wrong_address", driver_id=1)  # driver 1's run is PA-1
    order_before = repo.get_order(db, case["order_id"])
    assert page(dana, case["id"])["permissions"]["can_correct_address"] is True
    response = act(dana, case["id"], case["version"], action_type="confirmed_address", address="40 Oak Ave",
                   city=" edison", note="Customer gave the right street.")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["version"] == case["version"] + 1
    assert (body["order"]["address"], body["order"]["city"], body["order"]["state"]) == ("40 Oak Ave", "Edison", "NJ")
    assert body["route"]["code"] == "NJ-3"
    order_after = repo.get_order(db, case["order_id"])
    assert (order_after["route_id"], order_after["status"]) == (route_id("NJ-3"), "under-review")
    line = history(db, case["id"])[-1]
    assert line["action_type"] == "confirmed_address"
    assert line["note"] == (f"Address corrected: {order_before['address']}, {order_before['city']} → 40 Oak Ave, Edison"
                            " (now on NJ-3). Customer gave the right street.")


def test_the_redelivery_goes_to_the_corrected_route_and_swaps_on_it(dana, db):
    """The full loop: wrong address, corrected onto NJ-7, redelivery scheduled while every driver
    is full or out: it takes the slot of the driver already running NJ-7."""
    case = failed_case(db, "wrong_address", driver_id=1)
    nj7 = route_id("NJ-7")
    nj7_driver = next(d for d, routes in repo.held_routes(db).items() if nj7 in routes)
    fixed = act(dana, case["id"], case["version"], action_type="confirmed_address", address="12 Elm St", city="Newark")
    assert fixed.status_code == 200, fixed.text
    sent = act(dana, case["id"], fixed.json()["version"], action_type="scheduled_redelivery")
    assert sent.status_code == 200, sent.text
    assert sent.json()["order_dispatch"]["state"] == "assigned"
    assert repo.active_assignment(db, case["order_id"])["driver_id"] == nj7_driver
    bumped = sync_db(db).first("SELECT o.* FROM orders o JOIN shipment_events e ON e.order_id = o.id"
                               " WHERE e.event_type = 'bumped_for_redelivery'")
    assert (bumped["status"], bumped["route_id"]) == ("pending", nj7)  # one of that driver's own route


def test_the_same_address_logs_the_action_alone(dana, db):
    case = failed_case(db, "wrong_address", driver_id=1)
    order = repo.get_order(db, case["order_id"])
    response = act(dana, case["id"], case["version"], action_type="confirmed_address", address=order["address"],
                   city=order["city"].upper())
    assert response.status_code == 200, response.text
    assert history(db, case["id"])[-1]["note"] is None
    assert repo.get_order(db, order["id"]) == order


def test_an_address_correction_is_refused_once_a_driver_has_the_order(dana, db):
    case = failed_case(db, "wrong_address", driver_id=1)
    sent = act(dana, case["id"], case["version"], action_type="scheduled_redelivery").json()
    assert sent["order"]["status"] == "assigned" and sent["permissions"]["can_correct_address"] is False
    response = act(dana, case["id"], sent["version"], action_type="confirmed_address", address="40 Oak Ave",
                   city="Edison")
    assert response.status_code == 409 and response.json()["code"] == "state"


def test_an_address_correction_needs_a_served_city(dana, db):
    case = failed_case(db, "wrong_address", driver_id=1)
    response = act(dana, case["id"], case["version"], action_type="confirmed_address", address="40 Oak Ave",
                   city="Springfield")
    assert response.status_code == 422 and response.json()["detail"] == "We don't deliver to Springfield yet"
    assert repo.get_case_row(db, case["id"])["version"] == case["version"]


@pytest.mark.parametrize("body", [
    {"action_type": "confirmed_address", "address": "40 Oak Ave"},  # no city
    {"action_type": "confirmed_address", "city": "Edison"},  # no address
    {"action_type": "called_customer", "address": "40 Oak Ave", "city": "Edison"},  # another action
])
def test_an_address_correction_is_well_formed(dana, db, body):
    case = failed_case(db, "wrong_address", driver_id=1)
    assert act(dana, case["id"], case["version"], **body).status_code == 422


def test_customer_service_cannot_correct_an_address(db, make_client):
    case = failed_case(db, "wrong_address", driver_id=1)
    lena = log_in(make_client(db), "lena@demo.test")
    assert page(lena, case["id"])["permissions"]["can_correct_address"] is False
    response = act(lena, case["id"], case["version"], action_type="confirmed_address", address="40 Oak Ave",
                   city="Edison")
    assert response.status_code == 403


# --- The delivered rule on a store order delivered first time (the live repro) ----------------


@pytest.mark.parametrize("category", ["failed_attempt", "other"])
def test_a_ticket_on_a_store_order_delivered_first_time_is_not_a_redelivery(store, fleet_db, make_client, category):
    placed = intake(store, city="Newark").json()
    driver_id = repo.active_assignment(fleet_db, placed["id"])["driver_id"]
    delivery = services.start_delivery(fleet_db, driver_id)[0]
    services.report_result(fleet_db, driver_id, delivery["id"], success=True)
    jamal = log_in(make_client(fleet_db), "jamal@demo.test")
    ticket = jamal.post("/api/tickets", json={"tracking_number": placed["tracking_number"], "category": category,
                                              "customer_text": "The driver never rang the bell."})
    assert ticket.status_code == 201, ticket.text
    advice = ticket.json()["case"]["recommendation"]
    assert advice["rule"] == "delivered_first_time"
    assert "redelivered" not in advice["action"].lower()


def test_a_true_redelivery_still_resolves_as_redelivered(dana, db):
    case = failed_case(db, "nobody_home", driver_id=1)
    sent = act(dana, case["id"], case["version"], action_type="scheduled_redelivery")
    assert sent.status_code == 200, sent.text
    driver_id = repo.active_assignment(db, case["order_id"])["driver_id"]  # took a slot by swap: not on a run
    delivery = next(d for d in services.start_delivery(db, driver_id) if d["order_id"] == case["order_id"])
    services.report_result(db, driver_id, delivery["id"], success=True)
    advice = page(dana, case["id"])["recommendation"]
    assert (advice["rule"], advice["action"]) == ("delivered", "Resolve as redelivered")
