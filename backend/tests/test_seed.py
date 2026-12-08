import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest

from app import seed_data, seed_history
from app.auth.local import verify_password
from app.exceptions.constants import DRIVER_REASONS
from tests.conftest import TEST_PASSWORD
from tests.helpers import DEMO_TRACKING, live_counts, live_orders
from tests.sync import repo, seed_module, sync_db


def count(db, sql, params=()):
    return sync_db(db).first(f"SELECT COUNT(*) AS n FROM ({sql})", params)["n"]


# --- People and the live orders (what dispatch starts with) ------------------------


def test_seed_people(db):
    assert repo.staff_by_role(db) == {"manager": 1, "dispatcher": 3, "customer_service": 2}
    assert len(repo.drivers_with_load(db)) == 4


def test_seed_live_orders_are_12_assigned_and_8_pending(db):
    assert live_counts(db) == {"assigned": 12, "pending": 8}
    assert [d["assigned_count"] for d in repo.drivers_with_load(db)] == [3, 3, 3, 3]


def test_live_orders_are_assigned_in_line_and_grouped_by_route(db):
    orders = live_orders(db)
    assert [o["tracking_number"] for o in orders] == list(DEMO_TRACKING)
    in_line = sorted(orders, key=lambda o: (o["promised_by"], o["created_at"], o["id"]))  # repo.PENDING_LINE
    assert in_line[0]["status"] == "assigned"
    # Each driver's run is one route (the four fleet routes, one driver each) ...
    runs = {d["id"]: {o["route_id"] for o in repo.driver_orders(db, d["id"], "assigned")}
            for d in repo.drivers_with_load(db)}
    assert all(len(routes) == 1 for routes in runs.values())
    assert len(set().union(*runs.values())) == 4
    # ... and within a route, the orders that got a driver are the first ones in line.
    for route in {o["route_id"] for o in orders}:
        statuses = [o["status"] for o in in_line if o["route_id"] == route]
        assert statuses == sorted(statuses)  # "assigned" before "pending"


def test_live_orders_have_a_customer_a_fleet_route_and_a_deadline(db):
    rows = sync_db(db).all(
        "SELECT o.*, c.name AS customer, k.kind FROM orders o JOIN customers c ON c.id = o.customer_id"
        " JOIN routes r ON r.id = o.route_id JOIN carriers k ON k.id = r.carrier_id"
        " WHERE o.tracking_number IN ({})".format(", ".join("?" * len(DEMO_TRACKING))),
        DEMO_TRACKING,
    )
    assert len(rows) == 20
    assert all(r["customer"] == r["customer_name"] and r["kind"] == "company" for r in rows)
    assert all(r["promised_by"] > r["created_at"] and r["state"] for r in rows)


def test_demo_users_can_be_found_by_email(db):
    jamal = repo.find_user_by_email(db, "JAMAL@demo.test")
    assert jamal["role"] == "manager" and jamal["name"] == "Jamal"
    assert verify_password(TEST_PASSWORD, jamal["password_hash"])
    dana = repo.find_user_by_email(db, "dana@demo.test")
    assert dana["role"] == "dispatcher" and verify_password(TEST_PASSWORD, dana["password_hash"])
    assert repo.find_user_by_email(db, "lena@demo.test")["role"] == "customer_service"
    assert repo.find_user_by_email(db, "driver4@demo.test")["role"] == "driver"
    assert repo.find_user_by_email(db, "nobody@demo.test") is None


# --- History and cases ----------------------------------------------------------------


def test_seed_has_30_days_of_history(db):
    orders = count(db, "SELECT id FROM orders")
    assert 550 <= orders <= 680
    oldest = sync_db(db).first("SELECT MIN(created_at) AS t FROM orders")["t"]
    oldest_day = datetime.fromisoformat(oldest.replace("Z", "+00:00")).astimezone(seed_history.LOCAL).date()
    assert (datetime.now(seed_history.LOCAL).date() - oldest_day).days == 30  # the 30 Eastern days before today
    without_events = count(db, "SELECT id FROM orders WHERE id NOT IN (SELECT order_id FROM shipment_events)")
    assert without_events == 0  # the live demo orders have their order_placed event too


def test_about_one_order_in_eight_has_an_exception(db):
    share = count(db, "SELECT id FROM exceptions") / count(db, "SELECT id FROM orders")
    assert 0.10 <= share <= 0.18


def test_ten_cases_are_open_right_now_with_a_spread(db):
    open_cases = sync_db(db).all("SELECT * FROM exceptions WHERE status != 'resolved'")
    assert len(open_cases) == 10
    assert Counter(c["status"] for c in open_cases) == {"open": 5, "in_progress": 3, "waiting": 2}
    assert len({c["type"] for c in open_cases}) >= 5
    resolved_today = count(
        db, "SELECT id FROM exceptions WHERE resolved_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-3 hours')"
    )
    assert resolved_today >= 2  # the two hand-written ones, resolved 1 and 2 hours ago


def test_resolved_cases_have_an_owner_an_outcome_and_a_history(db):
    bad = count(
        db,
        "SELECT e.id FROM exceptions e WHERE e.status = 'resolved' AND (e.owner_id IS NULL"
        " OR (SELECT COUNT(*) FROM exception_actions a WHERE a.exception_id = e.id AND a.to_status = 'resolved') != 1"
        " OR (SELECT COUNT(*) FROM exception_actions a WHERE a.exception_id = e.id AND a.action_type = 'opened') != 1)",
    )
    assert bad == 0


def test_case_history_status_chain_matches_the_case(db):
    """Replaying each case's status changes in order ends at the case's status."""
    cases = {c["id"]: c for c in sync_db(db).all("SELECT id, status, version FROM exceptions")}
    rows = sync_db(db).all(
        "SELECT exception_id, staff_id, from_status, to_status FROM exception_actions ORDER BY created_at, id"
    )
    state: dict[int, str] = {}
    staff_writes: Counter = Counter()
    for row in rows:
        if row["to_status"] is not None:
            assert state.get(row["exception_id"]) == row["from_status"]
            state[row["exception_id"]] = row["to_status"]
        if row["staff_id"] is not None:
            staff_writes[row["exception_id"]] += 1
    assert state == {i: c["status"] for i, c in cases.items()}
    assert all(c["version"] == 1 + staff_writes[i] for i, c in cases.items())


def test_seeded_sentiment_is_precomputed(db):
    cases = sync_db(db).all("SELECT * FROM exceptions")
    driver = [c for c in cases if c["driver_sentiment_status"] == "analyzed"]
    customer = [c for c in cases if c["cs_sentiment_status"] == "analyzed"]
    assert len(driver) >= 15 and len(customer) >= 15
    assert all(c["driver_sentiment_status"] in ("none", "analyzed") for c in cases)  # nothing was called
    known = {n["text"]: n["negativity"] for n in seed_data.DRIVER_NOTES + seed_data.TICKET_TEXTS}
    assert all(known[c["driver_text"]] == c["driver_sentiment"] for c in driver)
    assert all(known[c["cs_text"]] == c["cs_sentiment"] for c in customer)


def test_carrier_events_come_from_imported_files(db):
    loose = count(db, "SELECT id FROM shipment_events WHERE source = 'carrier_portal' AND imported_batch_id IS NULL")
    assert loose == 0
    late = count(
        db,
        "SELECT e.id FROM shipment_events e JOIN import_batches b ON b.id = e.imported_batch_id"
        " WHERE b.created_at < e.occurred_at",
    )
    assert late == 0


def test_nothing_is_in_the_future(db):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for table, column in [("shipment_events", "occurred_at"), ("exception_actions", "created_at"),
                          ("tickets", "created_at"), ("customer_messages", "created_at"),
                          ("import_batches", "created_at"), ("exceptions", "resolved_at")]:
        assert count(db, f"SELECT 1 FROM {table} WHERE {column} > ?", (now,)) == 0, table


# --- The failed deliveries behind the orders held under review ----------------------------


def test_each_held_order_has_a_failed_delivery_as_a_driver_reported_it(db):
    """As services.report_result writes it: an ended assignment, a failed delivery with the
    reason for the case's type and the driver's words, finished when the case opened, and
    the not_delivered event at that moment. The driver runs the order's route today."""
    held = repo.list_orders(db, "under-review")
    assert len(held) == 6
    runs = repo.held_routes(db)
    reasons = {case_type: reason for reason, case_type in DRIVER_REASONS.items()}
    for order in held:
        case = repo.open_case_for_order(db, order["id"])
        attempts = sync_db(db).all(
            "SELECT d.*, a.assigned_at, a.is_active, a.driver_id AS assignment_driver FROM deliveries d"
            " JOIN assigned_orders a ON a.id = d.assigned_order_id WHERE d.order_id = ?", (order["id"],))
        assert len(attempts) == 1, order["tracking_number"]
        attempt = attempts[0]
        assert attempt["outcome"] == "failed" and attempt["is_active"] == 0
        assert attempt["reason_code"] == reasons[case["type"]]
        assert attempt["failure_reason"] == case["driver_text"] and attempt["failure_reason"]
        assert order["created_at"] < attempt["assigned_at"] <= attempt["started_at"] < attempt["finished_at"]
        assert attempt["finished_at"] == case["detected_at"]
        assert attempt["driver_id"] == attempt["assignment_driver"]
        assert order["route_id"] in runs[attempt["driver_id"]]
        failed = [e for e in repo.order_events(db, order["id"]) if e["event_type"] == "not_delivered"]
        assert [(e["occurred_at"], e["note"]) for e in failed] == [(attempt["finished_at"], attempt["failure_reason"])]
        assert repo.active_assignment(db, order["id"]) is None
    # Ended assignments are no driver's load, and nobody is on a run.
    assert [(d["assigned_count"], d["out_count"], d["on_run"]) for d in repo.drivers_with_load(db)] == [(3, 0, 0)] * 4
    assert count(db, "SELECT id FROM deliveries WHERE finished_at IS NULL") == 0
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert count(db, "SELECT id FROM deliveries WHERE finished_at > ?", (now,)) == 0


def test_the_board_names_the_driver_and_time_of_each_held_orders_attempt(db, make_client):
    client = make_client(db)
    assert client.post("/api/auth/login", json={"email": "jamal@demo.test", "password": TEST_PASSWORD}).status_code == 200
    held = [o for o in client.get("/api/orders").json() if o["status"] == "under-review"]
    assert len(held) == 6
    names = {d["name"] for d in repo.drivers_with_load(db)}
    for order in held:
        assert order["last_outcome"] == "failed"
        assert order["last_attempt_driver_name"] in names and order["last_attempt_at"]
        assert order["last_failure_reason"]


def test_the_seed_sql_loads_into_a_fresh_database(tmp_path):
    """The D1 export: the attempts' rows get past the lifecycle triggers in a migrated database."""
    from app.db import Database

    seed_module.write_sql(str(tmp_path / "seed.sql"), "jamal@demo.test", [f"driver{n}@demo.test" for n in range(1, 5)], None)
    fresh = Database(tmp_path / "fresh.db")
    fresh.migrate()
    with sqlite3.connect(fresh.path) as conn:
        conn.executescript((tmp_path / "seed.sql").read_text())
    assert live_counts(fresh) == {"assigned": 12, "pending": 8}
    assert len(repo.list_orders(fresh, "under-review")) == 6
    assert count(fresh, "SELECT id FROM deliveries WHERE outcome = 'failed'") >= 6
    assert count(fresh, "SELECT id FROM assigned_orders WHERE is_active = 1") == 12
    assert [d["assigned_count"] for d in repo.drivers_with_load(fresh)] == [3, 3, 3, 3]


# --- The planted patterns, whatever day the seed runs ------------------------------------


STAFF_IDS = {member["key"]: n for n, member in enumerate(seed_data.STAFF, start=1)}
START_DAYS = [datetime(2026, 12, 7, 14, tzinfo=timezone.utc) + timedelta(days=d, hours=3 * d) for d in range(7)]


@pytest.fixture(scope="module", params=START_DAYS, ids=lambda d: d.strftime("%a"))
def history(request):
    rows = seed_history.build(request.param, STAFF_IDS)
    orders = {o["id"]: o for o in rows["orders"]}
    routes = {r["id"]: r["code"] for r in seed_data.ROUTES}
    return rows, orders, routes


def test_keystone_on_pa3_damages_about_three_times_as_much(history):
    rows, orders, routes = history
    damaged = Counter(routes[orders[e["order_id"]]["route_id"]] == "PA-3" for e in rows["exceptions"] if e["type"] == "damaged")
    shipped = Counter(routes[o["route_id"]] == "PA-3" for o in orders.values())
    pa3, others = damaged[True] / shipped[True], damaged[False] / shipped[False]
    assert pa3 >= 2.5 * others


def test_wrong_addresses_cluster_in_elizabeth_on_nj7(history):
    rows, orders, routes = history
    cities = Counter(orders[e["order_id"]]["city"] for e in rows["exceptions"] if e["type"] == "wrong_address")
    (top, top_n), (_, second_n) = cities.most_common(2)
    assert top == "Elizabeth" and top_n >= 3 * second_n


def test_tristate_misses_pickups_on_friday_afternoons(history):
    rows, _, _ = history
    missed = [e for e in rows["shipment_events"] if e["event_type"] == "pickup_missed"]

    def friday_afternoon(event):
        t = datetime.fromisoformat(event["occurred_at"].replace("Z", "+00:00")).astimezone(seed_history.LOCAL)
        return t.weekday() == 4 and t.hour >= 12

    fridays = sum(map(friday_afternoon, missed))
    # Friday afternoons are 1 of about 6 working days, but hold far more than 1/6 of the misses.
    assert fridays >= 0.35 * len(missed)


@pytest.mark.parametrize("hour", [0, 1, 5, 9, 13, 17, 21, 23])
@pytest.mark.parametrize("weekday", range(7))
def test_history_is_never_in_the_future_at_any_hour(weekday, hour):
    """Built at any Eastern hour on any weekday, nothing in the seed is later than now."""
    monday = datetime(2026, 12, 7, tzinfo=seed_history.LOCAL)
    now = (monday + timedelta(days=weekday, hours=hour, minutes=30)).astimezone(timezone.utc)
    rows = seed_history.build(now, STAFF_IDS)
    limit = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    times = (
        [e["occurred_at"] for e in rows["shipment_events"]]
        + [a["created_at"] for a in rows["exception_actions"]]
        + [t["created_at"] for t in rows["tickets"]]
        + [b["created_at"] for b in rows["import_batches"]]
        + [o["updated_at"] for o in rows["orders"]]
    )
    assert max(times) <= limit


# --- Seeding again ----------------------------------------------------------------------


def test_seed_if_empty_does_not_seed_twice(db):
    before = count(db, "SELECT id FROM orders")
    assert seed_module.seed_if_empty(db, TEST_PASSWORD) is False
    assert count(db, "SELECT id FROM orders") == before


def test_reset_gives_the_same_data(db):
    def snapshot():
        orders = [(o["tracking_number"], o["customer_name"]) for o in repo.list_orders(db)]
        cases = sync_db(db).all("SELECT order_id, type, status, outcome FROM exceptions ORDER BY id")
        return orders, cases

    before = snapshot()
    seed_module.reset(db, TEST_PASSWORD)
    assert snapshot() == before
    assert live_counts(db) == {"assigned": 12, "pending": 8}


def test_migrate_is_safe_to_run_again(db):
    assert db.migrate() == []
