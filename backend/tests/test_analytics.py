"""The dashboard API (FR-6): the planted patterns stand out, exact numbers on a small
hand-built dataset, every drill-down filter lists exactly what its number counts,
who may read it, 7 vs 30 days, and an empty database."""

from datetime import datetime, timedelta, timezone

import pytest

from app import analytics, repo, seed_data, seed_history
from app.db import Database
from tests.conftest import TEST_PASSWORD
from tests.sync import run, sync_db


def log_in(client, email):
    assert client.post("/api/auth/login", json={"email": email, "password": TEST_PASSWORD}).status_code == 200
    return client


def summary(db, days, now):
    return run(analytics.summary(db, days, now))


def case_ids(db, filters, now):
    return [row["id"] for row in run(analytics.case_list(db, filters, now))["rows"]]


def by_key(rows):
    return {row["key"]: row for row in rows}


def type_measure(row, case_type):
    """(exceptions, deliveries, rate) of one type inside a group row; zeros if the type has no cases."""
    item = next((t for t in row["by_type"] if t["type"] == case_type), None)
    return (item["exceptions"], item["deliveries"], item["rate_per_100"]) if item else (0, row["deliveries"], 0)


def top_for_type(rows, case_type):
    """The group with the highest rate of this type, small samples after the rest (the API's own order)."""
    def key(row):
        exceptions, deliveries, rate = type_measure(row, case_type)
        return (deliveries < analytics.SMALL_SAMPLE, -(rate or 0), -exceptions)
    return min(rows, key=key)


# --- The planted patterns, on the real seed -------------------------------------------------


@pytest.fixture
def manager(db, make_client):
    return log_in(make_client(db), "jamal@demo.test")


def test_planted_patterns_stand_out_in_the_api(manager):
    response = manager.get("/api/analytics/summary", params={"days": 30})
    assert response.status_code == 200, response.text
    body = response.json()
    causes = body["causes"]

    # Keystone Freight on PA-3 damages the most, per 100 deliveries.
    assert top_for_type(causes["by_route"], "damaged")["key"] == "PA-3"
    assert top_for_type(causes["by_carrier"], "damaged")["label"] == "Keystone Freight"
    damaged = next(row for row in causes["by_type"] if row["type"] == "damaged")
    assert damaged["by_carrier"][0]["label"] == "Keystone Freight"

    # Wrong addresses cluster in Elizabeth.
    assert top_for_type(causes["by_city"], "wrong_address")["key"] == "Elizabeth, NJ"

    # Tri-State Couriers' missed pickups bunch up on Friday afternoons.
    tristate = [c for c in body["timing"]["cells"]
                if c["type"] == "missed_pickup" and c["carrier"]["name"] == "Tri-State Couriers"]
    assert (tristate[0]["weekday_label"], tristate[0]["daypart"]) == ("Friday", "afternoon")
    assert tristate[0]["exceptions"] >= 0.5 * sum(c["exceptions"] for c in tristate)

    # The two strongest are the top two highlights.
    top_two = {(h["dimension"], h["key"], h["type"]) for h in body["highlights"][:2]}
    assert ("city", "Elizabeth, NJ", "wrong_address") in top_two
    assert ("carrier_weekday", "3:4", "missed_pickup") in top_two


STAFF_IDS = {member["key"]: n for n, member in enumerate(seed_data.STAFF, start=1)}
START_DAYS = [datetime(2026, 12, 7, 14, tzinfo=timezone.utc) + timedelta(days=d, hours=3 * d) for d in range(7)]
START_DAYS += [datetime(2026, 7, 10, 20, tzinfo=timezone.utc)]  # summer: Eastern daylight time


def seeded_at(path, now) -> Database:
    """The seed's history and open cases as of `now` (no live orders, no drivers)."""
    db = Database(path)
    db.migrate()
    rows = seed_history.build(now, STAFF_IDS)
    rows.update(seed_history.reference_rows())
    staff = [repo.insert_staff(m["name"], m["email"], m["phone"], m["role"], None) for m in seed_data.STAFF]
    sync_db(db).batch(staff + seed_history.insert_stmts(rows))
    return db


@pytest.mark.parametrize("now", START_DAYS, ids=lambda d: d.strftime("%a-%b%d"))
def test_planted_patterns_stand_out_whatever_day_it_is(tmp_path, now):
    body = summary(seeded_at(tmp_path / "s.db", now), 30, now)
    causes = body["causes"]
    assert top_for_type(causes["by_route"], "damaged")["key"] == "PA-3"
    assert top_for_type(causes["by_city"], "wrong_address")["key"] == "Elizabeth, NJ"
    tristate = [c for c in body["timing"]["cells"]
                if c["type"] == "missed_pickup" and c["carrier"]["name"] == "Tri-State Couriers"]
    assert (tristate[0]["weekday"], tristate[0]["daypart"]) == (4, "afternoon")
    top_two = {(h["dimension"], h["key"], h["type"]) for h in body["highlights"][:2]}
    assert top_two == {("city", "Elizabeth, NJ", "wrong_address"), ("carrier_weekday", "3:4", "missed_pickup")}


def test_every_filter_lists_exactly_the_cases_it_counts(manager):
    """Drill-down: each number's `filter`, sent to /api/analytics/cases, gives that many cases."""
    for days in (7, 30):
        body = manager.get("/api/analytics/summary", params={"days": days}).json()
        expected = [(t["filter"], t["value"]) for t in body["headline"].values() if t["value"] is not None
                    and "sample" not in t]
        expected.append((body["headline"]["median_resolve_minutes"]["filter"],
                         body["headline"]["median_resolve_minutes"]["sample"]))
        expected.append((body["totals"]["filter"], body["totals"]["exceptions"]))
        expected += [(b["filter"], b["count"]) for b in body["aging"]["buckets"]]
        for rows in body["causes"].values():
            for row in rows:
                expected.append((row["filter"], row["exceptions"]))
                expected += [(item["filter"], item["exceptions"]) for item in row.get("by_type", [])]
                expected += [(item["filter"], item["exceptions"]) for item in row.get("by_carrier", [])]
        expected += [(c["filter"], c["exceptions"]) for c in body["timing"]["cells"]]
        expected += [(o["filter"], o["count"]) for o in body["outcomes"]["by_outcome"]]
        expected += [(t["filter"], t["resolved"]) for t in body["outcomes"]["by_type"]]
        for h in body["highlights"]:
            expected.append((h["filter"], h["exceptions"]))
            if h.get("peak_daypart"):
                expected.append((h["peak_daypart"]["filter"], h["peak_daypart"]["count"]))
        assert len(expected) > 50
        for filters, count in expected:
            response = manager.get("/api/analytics/cases", params=filters)
            assert response.status_code == 200, (filters, response.text)
            assert response.json()["count"] == count, filters


def test_the_drill_down_rows_are_queue_rows(manager):
    body = manager.get("/api/analytics/cases", params={"days": 30, "route": "PA-3", "type": "damaged"}).json()
    assert body["count"] == len(body["rows"]) > 0
    row = body["rows"][0]
    assert row["route"]["code"] == "PA-3" and row["type"] == "damaged"
    assert {"score", "chips", "next_action", "owner", "version"} <= set(row)
    detected = [r["detected_at"] for r in body["rows"]]
    assert detected == sorted(detected, reverse=True)


# --- Exact numbers on a small dataset ----------------------------------------------------------

NOW = datetime(2026, 12, 2, 17, 0, tzinfo=timezone.utc)  # Wednesday, noon Eastern (EST)
KEY, BUSINESS, OCCASIONAL = 21, 27, 37  # customer ids by segment (seed_data.CUSTOMERS)
NJ7, PA3, NJ12 = 1, 5, 7  # route ids: fleet, Keystone, Tri-State


@pytest.fixture
def small_db(fleet_db):
    """Jamal, the reference data, 8 orders and 6 cases (times relative to NOW):

    order  route  city         customer    placed          case
    1-4    PA-3   Allentown    key acct    Fri Nov 27      1 damaged (Fri 3 PM, 2h), 2 damaged (Sat 10 AM, 1h)
    5-6    NJ-7   Elizabeth    business    Mon Nov 30      3 wrong_address open (today, 1.5h), 4 failed_attempt open (21h)
    7      NJ-12  Camden       occasional  Fri Nov 20      5 missed_pickup (Fri 2 PM, 24h): only in 30 days
    8      none   Springfield  none        today           6 other, resolved today (1.5h)
    """
    sync_db(fleet_db).batch(seed_history.insert_stmts(seed_history.reference_rows()))
    orders = [
        *[(PA3, "Allentown", "PA", KEY, "2026-11-27T15:00:00Z")] * 4,
        *[(NJ7, "Elizabeth", "NJ", BUSINESS, "2026-11-30T14:00:00Z")] * 2,
        (NJ12, "Camden", "NJ", OCCASIONAL, "2026-11-20T14:00:00Z"),
        (None, "Springfield", None, None, "2026-12-02T14:00:00Z"),
    ]
    db = sync_db(fleet_db)
    for n, (route, city, state, customer, created) in enumerate(orders, start=1):
        db.run(
            "INSERT INTO orders (id, tracking_number, customer_name, customer_phone, address, city,"
            " package_description, weight_kg, status, created_at, updated_at, customer_id, route_id, state)"
            " VALUES (?, ?, 'C', '+1 555', '1 Main St', ?, 'Books', 1, 'completed', ?, ?, ?, ?, ?)",
            (n, f"TRK-T{n}", city, created, created, customer, route, state),
        )
    cases = [
        (1, 1, "damaged", "resolved", "2026-11-27T20:00:00Z", "2026-11-27T22:00:00Z", "reshipped"),
        (2, 2, "damaged", "resolved", "2026-11-28T15:00:00Z", "2026-11-28T16:00:00Z", "credited"),
        (3, 5, "wrong_address", "open", "2026-12-02T15:30:00Z", None, None),
        (4, 6, "failed_attempt", "open", "2026-12-01T20:00:00Z", None, None),
        (5, 7, "missed_pickup", "resolved", "2026-11-20T19:00:00Z", "2026-11-21T19:00:00Z", "delivered_late"),
        (6, 8, "other", "resolved", "2026-12-02T14:30:00Z", "2026-12-02T16:00:00Z", "no_action_needed"),
    ]
    for case_id, order_id, case_type, status, detected, resolved, outcome in cases:
        db.run(
            "INSERT INTO exceptions (id, order_id, type, status, detected_at, detected_by, resolved_at, outcome,"
            " updated_at) VALUES (?, ?, ?, ?, ?, 'driver_report', ?, ?, ?)",
            (case_id, order_id, case_type, status, detected, resolved, outcome, resolved or detected),
        )
    return fleet_db


def measured(item):
    return (item["exceptions"], item["deliveries"], item["rate_per_100"], item["small_sample"])


def test_range_is_eastern_days_including_today(small_db):
    body = summary(small_db, 7, NOW)
    assert body["range"] == {
        "days": 7, "from": "2026-11-26T05:00:00Z", "to": "2026-12-02T17:00:00Z", "from_date": "2026-11-26",
        "to_date": "2026-12-02", "time_zone": "US Eastern", "today_from": "2026-12-02T05:00:00Z",
    }


def test_headline_aging_and_totals(small_db):
    body = summary(small_db, 7, NOW)
    assert measured(body["totals"]) == (5, 7, 71.4, True)
    values = {key: tile["value"] for key, tile in body["headline"].items()}
    assert values == {"open": 2, "opened_today": 2, "resolved_today": 1, "median_resolve_minutes": 90,
                      "open_over_8h": 1}
    assert body["headline"]["median_resolve_minutes"]["sample"] == 3  # 2h, 1h, 1.5h
    assert [(b["key"], b["count"]) for b in body["aging"]["buckets"]] == [
        ("under_2h", 1), ("2h_to_8h", 0), ("8h_to_24h", 1), ("over_24h", 0)]
    assert body["aging"]["total"] == 2


def test_causes_have_rates_and_the_counts_behind_them(small_db):
    causes = summary(small_db, 7, NOW)["causes"]
    assert [(r["label"], measured(r)) for r in causes["by_carrier"]] == [
        ("RouteWise Fleet", (3, 3, 100.0, True)),  # orders 5, 6 and the store order with no route
        ("Keystone Freight", (2, 4, 50.0, True)),
        ("Tri-State Couriers", (0, 0, None, True)),
    ]
    assert [(r["key"], measured(r)) for r in causes["by_route"]] == [
        ("NJ-7", (2, 2, 100.0, True)), ("none", (1, 1, 100.0, True)), ("PA-3", (2, 4, 50.0, True))]
    route = by_key(causes["by_route"])
    assert route["PA-3"]["carrier"] == {"id": 2, "name": "Keystone Freight", "kind": "contract"}
    assert route["PA-3"]["by_type"] == [{"type": "damaged", "label": "Damaged", "exceptions": 2, "deliveries": 4,
                                         "rate_per_100": 50.0, "small_sample": True,
                                         "filter": {"days": 7, "route": "PA-3", "type": "damaged"}}]
    assert route["none"]["filter"] == {"days": 7, "route": "none"}
    city = by_key(causes["by_city"])
    assert set(city) == {"Elizabeth, NJ", "Allentown, PA", "Springfield"}
    assert city["Springfield"]["filter"] == {"days": 7, "city": "Springfield", "state": "none"}
    segment = by_key(causes["by_segment"])
    assert {k: measured(v)[:3] for k, v in segment.items()} == {
        "business": (2, 2, 100.0), "none": (1, 1, 100.0), "key_account": (2, 4, 50.0), "occasional": (0, 0, None)}
    assert segment["none"]["label"] == "No customer on file"
    damaged = next(r for r in causes["by_type"] if r["type"] == "damaged")
    assert measured(damaged) == (2, 7, 28.6, True)
    assert [(c["label"], measured(c)[:3]) for c in damaged["by_carrier"]] == [
        ("Keystone Freight", (2, 4, 50.0)), ("RouteWise Fleet", (0, 3, 0.0)), ("Tri-State Couriers", (0, 0, None))]


def test_timing_uses_eastern_weekday_and_time_of_day(small_db):
    cells = summary(small_db, 7, NOW)["timing"]["cells"]
    # One case each: higher rate first, then by weekday, time of day and type. `deliveries` are
    # the carrier's orders placed that weekday (the store order with no route is the fleet's).
    assert [(c["type"], c["weekday_label"], c["daypart"], measured(c)[:3]) for c in cells] == [
        ("other", "Wednesday", "morning", (1, 1, 100.0)),  # 14:30 UTC = 9:30 AM Eastern
        ("wrong_address", "Wednesday", "morning", (1, 1, 100.0)),
        ("damaged", "Friday", "afternoon", (1, 4, 25.0)),  # 20:00 UTC = 3 PM Eastern
        ("failed_attempt", "Tuesday", "afternoon", (1, 0, None)),
        ("damaged", "Saturday", "morning", (1, 0, None)),
    ]
    friday = cells[2]
    assert friday["carrier"]["name"] == "Keystone Freight"
    assert friday["filter"] == {"days": 7, "type": "damaged", "carrier_id": 2, "weekday": 4, "daypart": "afternoon"}


def test_outcomes_and_median_by_type(small_db):
    outcomes = summary(small_db, 7, NOW)["outcomes"]
    assert (outcomes["resolved"], outcomes["unresolved"]) == (3, 2)
    assert sorted((o["outcome"], o["count"], o["share"]) for o in outcomes["by_outcome"]) == [
        ("credited", 1, 33.3), ("no_action_needed", 1, 33.3), ("reshipped", 1, 33.3)]
    assert [(t["type"], t["exceptions"], t["resolved"], t["median_resolve_minutes"]) for t in outcomes["by_type"]] == [
        ("damaged", 2, 2, 90), ("other", 1, 1, 90), ("failed_attempt", 1, 0, None), ("wrong_address", 1, 0, None)]


def test_seven_vs_thirty_days(small_db):
    week, month = summary(small_db, 7, NOW), summary(small_db, 30, NOW)
    assert measured(week["totals"])[:3] == (5, 7, 71.4)
    assert measured(month["totals"])[:3] == (6, 8, 75.0)  # adds Camden's missed pickup and its order
    assert week["headline"]["median_resolve_minutes"]["value"] == 90
    assert month["headline"]["median_resolve_minutes"]["value"] == 105  # median of 1h, 1.5h, 2h, 24h
    # "Now" numbers don't depend on the range.
    assert {k: v["value"] for k, v in week["headline"].items() if k != "median_resolve_minutes"} == \
           {k: v["value"] for k, v in month["headline"].items() if k != "median_resolve_minutes"}
    assert by_key(month["causes"]["by_carrier"])["3"]["rate_per_100"] == 100.0
    assert by_key(week["causes"]["by_carrier"])["3"]["rate_per_100"] is None
    assert month["range"]["from"] == "2026-11-03T05:00:00Z"


def test_case_list_filters(small_db):
    assert case_ids(small_db, {"days": 7, "route": "PA-3"}, NOW) == [2, 1]  # newest detection first
    assert case_ids(small_db, {"days": 30, "carrier_id": 1}, NOW) == [3, 6, 4]  # no route counts as the fleet
    assert case_ids(small_db, {"route": "none"}, NOW) == [6]
    assert case_ids(small_db, {"state": "none"}, NOW) == [6]
    assert case_ids(small_db, {"segment": "none"}, NOW) == [6]
    assert case_ids(small_db, {"segment": "key_account", "outcome": "credited"}, NOW) == [2]
    assert case_ids(small_db, {"city": "Elizabeth", "state": "NJ"}, NOW) == [3, 4]
    assert case_ids(small_db, {"status": "unresolved", "min_age_hours": 8, "max_age_hours": 24}, NOW) == [4]
    assert case_ids(small_db, {"resolved_days": 1}, NOW) == [6]
    assert case_ids(small_db, {"days": 1}, NOW) == [3, 6]
    assert case_ids(small_db, {"weekday": 4, "daypart": "afternoon"}, NOW) == [1, 5]
    assert case_ids(small_db, {"days": 7, "weekday": 4, "daypart": "afternoon"}, NOW) == [1]
    assert case_ids(small_db, {"status": "resolved", "type": "missed_pickup"}, NOW) == [5]


def test_weekday_counts_follow_daylight_saving(fleet_db):
    """Orders at 04:30 UTC: still Friday in EST (23:30), already Saturday in EDT (00:30)."""
    db = sync_db(fleet_db)
    for n, created in enumerate(["2026-10-31T04:30:00Z", "2026-11-07T04:30:00Z"], start=1):
        db.run(
            "INSERT INTO orders (tracking_number, customer_name, customer_phone, address, city, package_description,"
            " weight_kg, status, created_at, updated_at) VALUES (?, 'C', '1', 'a', 'X', 'b', 1, 'pending', ?, ?)",
            (f"TRK-D{n}", created, created),
        )
    now = datetime(2026, 11, 20, 15, tzinfo=timezone.utc)
    rows = run(analytics._deliveries_by_weekday(fleet_db, analytics.range_start(now, 30), now))
    assert sorted((r["dow"], r["n"]) for r in rows) == [(5, 1), (6, 1)]  # SQLite %w: 5 = Friday, 6 = Saturday


def test_small_samples_sort_after_the_rest():
    rows = [
        {"label": "tiny", "exceptions": 1, **analytics.measure(1, 2)},
        {"label": "big", "exceptions": 5, **analytics.measure(5, 100)},
        {"label": "none", "exceptions": 1, **analytics.measure(1, 0)},
    ]
    assert [r["label"] for r in sorted(rows, key=analytics.rate_order)] == ["big", "tiny", "none"]


# --- Who may read it ------------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api/analytics/summary", "/api/analytics/cases"])
def test_needs_a_login(db, make_client, path):
    assert make_client(db).get(path).status_code == 401


@pytest.mark.parametrize("email", ["driver1@demo.test", "dana@demo.test", "lena@demo.test"])
@pytest.mark.parametrize("path", ["/api/analytics/summary", "/api/analytics/cases"])
def test_managers_only(db, make_client, email, path):
    assert log_in(make_client(db), email).get(path).status_code == 403


@pytest.mark.parametrize("params", [{"days": 14}, {"days": "x"}])
def test_summary_takes_7_or_30_days(manager, params):
    assert manager.get("/api/analytics/summary", params=params).status_code == 422


@pytest.mark.parametrize("params", [{"days": 0}, {"days": 91}, {"weekday": 7}, {"segment": "vip"},
                                    {"daypart": "noon"}, {"status": "closed"}, {"type": "lost"}])
def test_case_list_rejects_bad_filters(manager, params):
    assert manager.get("/api/analytics/cases", params=params).status_code == 422


def test_summary_defaults_to_30_days(manager):
    assert manager.get("/api/analytics/summary").json()["range"]["days"] == 30


# --- An empty database ----------------------------------------------------------------------------


def test_empty_database(fleet_db, make_client):
    """No orders, cases, carriers or routes: zeros and nulls, never a division by zero."""
    client = log_in(make_client(fleet_db), "jamal@demo.test")
    for days in (7, 30):
        body = client.get("/api/analytics/summary", params={"days": days})
        assert body.status_code == 200, body.text
        body = body.json()
        assert measured(body["totals"]) == (0, 0, None, True)
        assert body["headline"]["median_resolve_minutes"] == {
            "value": None, "sample": 0, "filter": {"days": days, "status": "resolved"}}
        assert all(t["value"] in (0, None) for t in body["headline"].values())
        assert body["causes"]["by_carrier"] == [] and body["causes"]["by_route"] == []
        assert [r["rate_per_100"] for r in body["causes"]["by_segment"]] == [None, None, None]
        assert body["timing"]["cells"] == [] and body["highlights"] == []
        assert body["outcomes"] == {"resolved": 0, "unresolved": 0, "by_outcome": [], "by_type": []}
    assert client.get("/api/analytics/cases").json()["count"] == 0
