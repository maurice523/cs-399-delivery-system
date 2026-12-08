"""Every manager and driver action, allowed and refused, plus the refill rule and races."""

import re
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import repo as real_repo
from tests.sync import repo, services, sync_db
from app.db import ConflictError
from tests.helpers import driver_of, live_counts, live_orders, order_fields, order_in_state

STATES = ["pending", "assigned", "out-for-delivery", "completed", "under-review"]


def status_of(db, order_id):
    return repo.get_order(db, order_id)["status"]


def count_by_status(db):
    return live_counts(db)


# --- Intake ----------------------------------------------------------------------


def test_new_order_is_assigned_straight_away_when_a_driver_is_free(fleet_db):
    order = services.create_order(fleet_db, order_fields())
    assert order["status"] == "assigned"
    assert re.fullmatch(r"TRK-[A-Z2-9]{6}", order["tracking_number"])
    assert repo.active_assignment(fleet_db, order["id"])["assigned_by"] == "auto"


def test_new_orders_on_different_routes_spread_over_drivers(fleet_db):
    cities = ["Newark", "Edison", "Philadelphia", "Yonkers"]  # NJ-7, NJ-3, PA-1, NY-5
    drivers = [driver_of(fleet_db, services.create_order(fleet_db, order_fields(city=c))["id"]) for c in cities]
    assert drivers == [1, 2, 3, 4]


def test_new_orders_on_one_route_fill_one_driver_first(fleet_db):
    cities = ["Newark", "Elizabeth", "Jersey City", "Newark"]  # all NJ-7
    drivers = [driver_of(fleet_db, services.create_order(fleet_db, order_fields(city=c))["id"]) for c in cities]
    assert drivers == [1, 1, 1, 2]


def test_new_order_waits_as_pending_when_every_driver_is_full(db):
    order = services.create_order(db, order_fields())
    assert order["status"] == "pending"
    assert count_by_status(db) == {"assigned": 12, "pending": 9}


def test_bad_order_data_is_refused(fleet_db):
    with pytest.raises(ConflictError):
        services.create_order(fleet_db, order_fields(weight_kg=0))


# --- Allowed and refused moves, for every status ---------------------------------


@pytest.mark.parametrize("state,allowed", [(s, s in ("pending", "assigned")) for s in STATES])
def test_manager_assign_by_status(fleet_db, state, allowed):
    order = order_in_state(fleet_db, state)
    if allowed:
        result = services.assign_order(fleet_db, order["id"], 4)
        assert result["status"] == "assigned"
        assert driver_of(fleet_db, order["id"]) == 4
    else:
        with pytest.raises(ConflictError):
            services.assign_order(fleet_db, order["id"], 4)
        assert status_of(fleet_db, order["id"]) == state


@pytest.mark.parametrize("state", STATES)
def test_manager_unassign_by_status(fleet_db, state):
    order = order_in_state(fleet_db, state)
    if state == "assigned":
        assert services.unassign_order(fleet_db, order["id"])["status"] == "pending"
        assert repo.active_assignment(fleet_db, order["id"]) is None
    else:
        with pytest.raises(ConflictError):
            services.unassign_order(fleet_db, order["id"])
        assert status_of(fleet_db, order["id"]) == state


@pytest.mark.parametrize("state", STATES)
def test_manager_requeue_by_status(fleet_db, state):
    order = order_in_state(fleet_db, state)
    if state == "under-review":
        # Back to pending, then auto-assign gives it to a free driver.
        assert services.requeue_order(fleet_db, order["id"])["status"] == "assigned"
    else:
        with pytest.raises(ConflictError):
            services.requeue_order(fleet_db, order["id"])
        assert status_of(fleet_db, order["id"]) == state


def test_unknown_ids_are_not_found(fleet_db):
    order = order_in_state(fleet_db, "pending")
    with pytest.raises(services.NotFoundError):
        services.assign_order(fleet_db, 999, 1)
    with pytest.raises(services.NotFoundError):
        services.assign_order(fleet_db, order["id"], 999)
    with pytest.raises(services.NotFoundError):
        services.unassign_order(fleet_db, 999)
    with pytest.raises(services.NotFoundError):
        services.requeue_order(fleet_db, 999)
    with pytest.raises(services.NotFoundError):
        services.start_delivery(fleet_db, 999)
    with pytest.raises(services.NotFoundError):
        services.report_result(fleet_db, 1, 999, success=True)


# --- Manager overrides -------------------------------------------------------------


def test_assign_to_the_same_driver_is_refused(fleet_db):
    order = order_in_state(fleet_db, "assigned")
    with pytest.raises(ConflictError, match="already assigned"):
        services.assign_order(fleet_db, order["id"], driver_of(fleet_db, order["id"]))


def test_assign_to_a_full_driver_is_refused(db):
    pending = repo.pending_orders(db)[0]
    with pytest.raises(ConflictError, match="3 orders"):
        services.assign_order(db, pending["id"], 1)


def test_assign_to_a_driver_out_on_delivery_is_refused(fleet_db):
    services.create_order(fleet_db, order_fields())  # driver 1
    services.start_delivery(fleet_db, 1)
    held = order_in_state(fleet_db, "pending")
    with pytest.raises(ConflictError, match="out on a delivery"):
        services.assign_order(fleet_db, held["id"], 1)


def test_reassign_moves_the_order_and_keeps_the_history(fleet_db):
    order = order_in_state(fleet_db, "assigned")
    services.assign_order(fleet_db, order["id"], 3)
    rows = sync_db(fleet_db).all("SELECT driver_id, assigned_by, is_active FROM assigned_orders WHERE order_id = ? ORDER BY id", (order["id"],))
    assert [(r["driver_id"], r["assigned_by"], r["is_active"]) for r in rows] == [(1, "auto", 0), (3, "manager", 1)]


def test_reassign_frees_a_slot_that_a_pending_order_takes(db):
    # Seeded: every driver is full.
    on_driver_1 = repo.driver_orders(db, 1, "assigned")[0]
    on_driver_2 = repo.driver_orders(db, 2, "assigned")[0]
    services.unassign_order(db, on_driver_2["id"])  # driver 2 has room; the order is held as pending
    first_in_line = repo.pending_orders(db)[0]
    services.assign_order(db, on_driver_1["id"], 2)  # driver 1 now has room instead
    # The refill rule gives driver 1 the first order in the pending line.
    assert driver_of(db, first_in_line["id"]) == 1
    assert driver_of(db, on_driver_1["id"]) == 2
    assert count_by_status(db) == {"assigned": 12, "pending": 8}


def test_unassign_does_not_refill_by_itself(fleet_db):
    order = order_in_state(fleet_db, "assigned")
    services.unassign_order(fleet_db, order["id"])
    assert status_of(fleet_db, order["id"]) == "pending"  # held by the manager
    assert services.auto_assign(fleet_db) == 1  # until Auto-assign runs
    assert status_of(fleet_db, order["id"]) == "assigned"


# --- Driver actions ----------------------------------------------------------------


def test_start_delivery_takes_all_assigned_orders(db):
    deliveries = services.start_delivery(db, 1)
    assert len(deliveries) == 3
    assert count_by_status(db) == {"assigned": 9, "out-for-delivery": 3, "pending": 8}
    assert all(d["driver_id"] == 1 and d["finished_at"] is None for d in deliveries)
    assert repo.get_driver_with_load(db, 2)["assigned_count"] == 3  # other drivers untouched


def test_start_delivery_twice_is_refused(db):
    services.start_delivery(db, 1)
    with pytest.raises(ConflictError, match="already out"):
        services.start_delivery(db, 1)


def test_start_delivery_with_nothing_assigned_is_refused(fleet_db):
    with pytest.raises(ConflictError, match="no assigned orders"):
        services.start_delivery(fleet_db, 1)


def test_success_completes_the_order(db):
    delivery = services.start_delivery(db, 1)[0]
    order = services.report_result(db, 1, delivery["id"], success=True)
    assert order["status"] == "completed"
    row = repo.get_delivery(db, delivery["id"])
    assert row["outcome"] == "success" and row["finished_at"] and row["failure_reason"] is None
    assert repo.active_assignment(db, order["id"]) is None


def test_failure_sends_the_order_to_review_with_the_reason(db):
    delivery = services.start_delivery(db, 1)[0]
    order = services.report_result(db, 1, delivery["id"], success=False, reason="  Nobody home  ", reason_code="nobody_home")
    assert order["status"] == "under-review"
    row = repo.get_delivery(db, delivery["id"])
    assert row["outcome"] == "failed" and row["failure_reason"] == "Nobody home"


def test_failure_without_a_reason_is_fine(db):
    delivery = services.start_delivery(db, 1)[0]
    services.report_result(db, 1, delivery["id"], success=False, reason="   ", reason_code="nobody_home")
    assert repo.get_delivery(db, delivery["id"])["failure_reason"] is None


def test_reason_is_ignored_on_success(db):
    delivery = services.start_delivery(db, 1)[0]
    services.report_result(db, 1, delivery["id"], success=True, reason="ignored")
    assert repo.get_delivery(db, delivery["id"])["failure_reason"] is None


def test_reporting_twice_is_refused(db):
    delivery = services.start_delivery(db, 1)[0]
    services.report_result(db, 1, delivery["id"], success=True)
    with pytest.raises(ConflictError, match="already reported"):
        services.report_result(db, 1, delivery["id"], success=False, reason_code="nobody_home")
    assert status_of(db, delivery["order_id"]) == "completed"


def test_another_drivers_delivery_looks_like_it_does_not_exist(db):
    delivery = services.start_delivery(db, 1)[0]
    with pytest.raises(services.NotFoundError):
        services.report_result(db, 2, delivery["id"], success=True)
    assert status_of(db, delivery["order_id"]) == "out-for-delivery"


# --- The refill rule ---------------------------------------------------------------


def test_driver_is_refilled_only_after_finishing_the_run(db):
    first, second, third = services.start_delivery(db, 1)
    # What the refill will take: the first order in line, then its route's next orders, then the rest of the line.
    head, *rest = repo.pending_orders(db)
    same_route = [o["id"] for o in rest if o["route_id"] == head["route_id"]]
    oldest_pending = ([head["id"]] + same_route + [o["id"] for o in rest if o["id"] not in same_route])[:3]

    services.report_result(db, 1, first["id"], success=True)
    services.report_result(db, 1, second["id"], success=False, reason="Wrong address", reason_code="wrong_address")
    assert count_by_status(db)["pending"] == 8  # still out with one order: no refill yet
    assert repo.get_driver_with_load(db, 1)["assigned_count"] == 0

    services.report_result(db, 1, third["id"], success=True)
    driver = repo.get_driver_with_load(db, 1)
    assert (driver["assigned_count"], driver["out_count"], driver["on_run"]) == (0, 0, 1)  # returning, not free
    assert count_by_status(db)["pending"] == 8

    services.finish_delivery(db, 1)
    driver = repo.get_driver_with_load(db, 1)
    assert (driver["assigned_count"], driver["out_count"], driver["on_run"]) == (3, 0, 0)
    taken = [o["order_id"] for o in repo.driver_assigned_orders(db, 1)]
    assert taken == oldest_pending  # in line, grouped by route
    assert count_by_status(db) == {"assigned": 12, "completed": 2, "under-review": 1, "pending": 5}


def report_all(db, driver_id):
    for d in repo.open_deliveries(db, driver_id):
        services.report_result(db, driver_id, d["id"], success=True)


def test_finish_with_orders_still_out_is_refused(db):
    first = services.start_delivery(db, 1)[0]
    services.report_result(db, 1, first["id"], success=True)
    with pytest.raises(ConflictError, match="report every order"):
        services.finish_delivery(db, 1)


def test_finish_without_a_run_is_refused(db):
    with pytest.raises(ConflictError, match="no delivery to finish"):
        services.finish_delivery(db, 1)


def test_finish_twice_is_refused(db):
    services.start_delivery(db, 1)
    report_all(db, 1)
    services.finish_delivery(db, 1)
    with pytest.raises(ConflictError, match="no delivery to finish"):
        services.finish_delivery(db, 1)


def test_finish_for_unknown_driver_is_not_found(db):
    with pytest.raises(services.NotFoundError):
        services.finish_delivery(db, 999)


def test_returning_driver_gets_nothing_from_new_orders_or_auto_assign(fleet_db):
    services.create_order(fleet_db, order_fields())  # driver 1
    services.start_delivery(fleet_db, 1)
    report_all(fleet_db, 1)
    later = [driver_of(fleet_db, services.create_order(fleet_db, order_fields())["id"]) for _ in range(4)]
    assert 1 not in later
    assert repo.get_driver_with_load(fleet_db, 1)["assigned_count"] == 0


def test_manager_cannot_assign_to_a_returning_driver(fleet_db):
    services.create_order(fleet_db, order_fields())  # driver 1
    services.start_delivery(fleet_db, 1)
    report_all(fleet_db, 1)
    held = order_in_state(fleet_db, "pending")
    with pytest.raises(ConflictError, match="not finished"):
        services.assign_order(fleet_db, held["id"], 1)


def test_finish_picks_up_orders_that_waited(fleet_db):
    services.create_order(fleet_db, order_fields())  # driver 1
    services.start_delivery(fleet_db, 1)
    report_all(fleet_db, 1)
    services.create_order(fleet_db, order_fields())  # goes to driver 2, 3 or 4
    services.finish_delivery(fleet_db, 1)
    assert repo.get_driver_with_load(fleet_db, 1)["on_run"] == 0
    assert services.create_order(fleet_db, order_fields())["status"] == "assigned"


def test_resets_clear_the_run(db):
    services.start_delivery(db, 1)
    services.reset_demo_orders(db)
    assert repo.get_driver_with_load(db, 1)["on_run"] == 0
    services.start_delivery(db, 1)
    services.clear_all_orders(db)
    assert all(d["on_run"] == 0 for d in repo.drivers_with_load(db))


def test_trigger_blocks_ending_a_run_with_orders_out(db):
    services.start_delivery(db, 1)
    with pytest.raises(ConflictError, match="still has orders out"):
        sync_db(db).batch([real_repo.set_driver_on_run(1, False)])


def test_concurrent_finishes_give_one_success(db):
    services.start_delivery(db, 1)
    report_all(db, 1)

    def attempt(_):
        try:
            services.finish_delivery(db, 1)
            return "ok"
        except ConflictError:
            return "conflict"

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(attempt, range(2)))
    assert results.count("ok") == 1


def test_a_driver_out_on_delivery_gets_no_new_orders(fleet_db):
    services.create_order(fleet_db, order_fields())  # driver 1
    services.start_delivery(fleet_db, 1)
    later = [driver_of(fleet_db, services.create_order(fleet_db, order_fields())["id"]) for _ in range(3)]
    assert 1 not in later


def test_a_failed_order_goes_back_through_the_cycle(db):
    delivery = services.start_delivery(db, 1)[0]
    services.report_result(db, 1, delivery["id"], success=False, reason="Door locked", reason_code="nobody_home")
    order_id = delivery["order_id"]
    assert status_of(db, order_id) == "under-review"
    # Driver 1 is on a run, the others are full but haven't started: the redelivery
    # takes the slot of one of their orders, which goes back to pending.
    assert services.requeue_order(db, order_id)["status"] == "assigned"
    assert driver_of(db, order_id) != 1
    # The failed attempt stays in the history.
    attempts = sync_db(db).all("SELECT outcome FROM deliveries WHERE order_id = ? ORDER BY id", (order_id,))
    assert [a["outcome"] for a in attempts] == ["failed"]


def _returns(value):
    """An async stand-in for a repo read that always answers with `value` (a stale read)."""

    async def read(db, *args):
        return value

    return read


# --- Two things at once --------------------------------------------------------------


def test_assign_with_a_stale_read_is_refused_by_the_database(fleet_db, monkeypatch):
    order = order_in_state(fleet_db, "pending")
    stale = dict(order)  # we think it is still pending...
    services.assign_order(fleet_db, order["id"], 2)  # ...but someone else just assigned it
    monkeypatch.setattr(real_repo, "get_order", _returns(stale))
    with pytest.raises(ConflictError):
        services.assign_order(fleet_db, order["id"], 3)
    assert driver_of(fleet_db, order["id"]) == 2


def test_report_with_a_stale_read_is_refused_by_the_database(db, monkeypatch):
    delivery = services.start_delivery(db, 1)[0]
    stale = dict(delivery)  # we think it is still open...
    services.report_result(db, 1, delivery["id"], success=True)  # ...but a double click already finished it
    monkeypatch.setattr(real_repo, "get_delivery", _returns(stale))
    with pytest.raises(ConflictError):
        services.report_result(db, 1, delivery["id"], success=False, reason_code="nobody_home")
    assert status_of(db, delivery["order_id"]) == "completed"


def test_start_with_a_stale_read_does_not_double_start(db, monkeypatch):
    stale_driver = repo.get_driver_with_load(db, 1)
    stale_waiting = repo.driver_assigned_orders(db, 1)
    services.start_delivery(db, 1)
    monkeypatch.setattr(real_repo, "get_driver_with_load", _returns(stale_driver))
    monkeypatch.setattr(real_repo, "driver_assigned_orders", _returns(stale_waiting))
    with pytest.raises(ConflictError):
        services.start_delivery(db, 1)
    assert len(repo.open_deliveries(db, 1)) == 3


def test_two_simultaneous_start_clicks_only_one_wins(db):
    barrier = threading.Barrier(2)

    def click(_):
        barrier.wait()
        try:
            services.start_delivery(db, 1)
            return "ok"
        except ConflictError:
            return "conflict"

    with ThreadPoolExecutor(2) as pool:
        results = sorted(pool.map(click, range(2)))
    assert results == ["conflict", "ok"]
    assert len(repo.open_deliveries(db, 1)) == 3
