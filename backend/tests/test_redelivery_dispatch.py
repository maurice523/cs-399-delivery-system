"""Redeliveries in dispatch: the pending line (redeliveries first, then the earliest
deadline, then the oldest), the swap that gives a redelivery a driver's slot when
nobody is free, and the dispatch status the case page shows for the case's order."""

from datetime import datetime, timedelta, timezone

import pytest

from app import repo as real_repo
from app import services as real_services
from app.db import to_iso
from app.services import dispatch_text, driver_counts, ordinal, plan_swaps
from tests.helpers import order_fields
from tests.sync import repo, services, sync_db
from tests.test_case_workspace import act, failed_case, log_in, page


@pytest.fixture
def dana(db, make_client):
    return log_in(make_client(db), "dana@demo.test")


@pytest.fixture
def jamal_fleet(fleet_db, make_client):
    return log_in(make_client(fleet_db), "jamal@demo.test")


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def on_run(db, *driver_ids):
    """Drivers who have started their run (in a test, without taking their orders out)."""
    sync_db(db).batch([real_repo.set_driver_on_run(i, True) for i in driver_ids])


def drivers(db) -> dict[int, dict]:
    return {d["id"]: d for d in repo.drivers_with_load(db)}


def events(db, order_id) -> list[dict]:
    return repo.order_events(db, order_id)


def within_limits(db) -> bool:
    return all(d["assigned_count"] + d["out_count"] <= d["max_orders"] for d in drivers(db).values())


def insert_pending(db, minutes_ago: int, due_in_minutes: int | None) -> int:
    """A pending fleet order (no auto-assign), created and due relative to now."""
    order = {**order_fields(), "tracking_number": real_services.new_tracking_number(),
             "created_at": to_iso(now() - timedelta(minutes=minutes_ago)),
             "promised_by": None if due_in_minutes is None else to_iso(now() + timedelta(minutes=due_in_minutes))}
    return sync_db(db).batch([real_repo.insert_order(order, order["created_at"])])[0].last_row_id


def resolve_as_recommended(client, case_id):
    body = page(client, case_id)
    advice = body["recommendation"]
    assert advice["rule"] == "delivered" and advice["action"] == "Resolve as redelivered"
    done = act(client, case_id, body["version"], **advice["prefill"])
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "resolved" and done.json()["outcome"] == "redelivered"


# --- The words (no database) ---------------------------------------------------------------------


def test_ordinals():
    assert [ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 103, 111)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "103rd", "111th"]


def test_driver_counts_use_the_auto_assign_rule():
    rows = [
        {"on_run": 0, "out_count": 0, "assigned_count": 1, "max_orders": 3},  # free
        {"on_run": 0, "out_count": 0, "assigned_count": 3, "max_orders": 3},  # full
        {"on_run": 1, "out_count": 2, "assigned_count": 0, "max_orders": 3},  # out
        {"on_run": 1, "out_count": 0, "assigned_count": 0, "max_orders": 3},  # returning: still on the run
    ]
    assert driver_counts(rows) == {"total": 4, "free": 1, "on_run": 2, "full": 1}


def counts(free=0, on_run=0, full=0):
    return {"total": free + on_run + full, "free": free, "on_run": on_run, "full": full}


@pytest.mark.parametrize(("args", "summary", "message"), [
    ({"state": "pending", "position": 1, "counts": counts(full=4)},
     "waiting for a free driver (1st in line)",
     "Waiting for a free driver: all 4 drivers are full. It goes to the next driver who finishes a run (1st in line)."),
    ({"state": "pending", "position": 1, "counts": counts(on_run=4), "redelivery": True},
     "waiting for a free driver (1st in line)",
     "Waiting for a free driver: all 4 drivers are out on a run. Redeliveries go first: it goes to the next driver"
     " who finishes a run (1st in line)."),
    ({"state": "pending", "position": 3, "counts": counts(on_run=1, full=3)},
     "waiting for a free driver (3rd in line)",
     "Waiting for a free driver: 1 driver is out on a run and 3 are full. It goes to the next driver who finishes"
     " a run (3rd in line)."),
    ({"state": "pending", "position": 2, "counts": counts(full=1)},
     "waiting for a free driver (2nd in line)",
     "Waiting for a free driver: the only driver is full. It goes to the next driver who finishes a run (2nd in line)."),
    ({"state": "pending", "position": 1, "counts": counts(free=1, full=3)},
     "waiting in dispatch (1st in line)",
     "Waiting in dispatch (1st in line). 1 of 4 drivers is free, so the next auto-assign gives it out;"
     " a manager can also assign it now."),
    ({"state": "pending", "position": 1, "counts": counts()},
     "waiting for a driver (1st in line)", "Waiting in dispatch (1st in line): there are no drivers yet."),
    ({"state": "assigned", "driver_name": "Michael Smith"},
     "assigned to Michael Smith", "Assigned to Michael Smith; not out yet."),
    ({"state": "assigned", "driver_name": "Dale Torres", "made_room": "TRK-ABC123"},
     "assigned to Dale Torres; TRK-ABC123 went back to pending to make room",
     "Assigned to Dale Torres; not out yet. TRK-ABC123 went back to pending to make room for this redelivery."),
    ({"state": "out_for_delivery", "driver_name": "Michael Smith"},
     "out for delivery with Michael Smith", "Out for delivery with Michael Smith."),
    ({"state": "under_review"}, "held under review",
     "Held under review after a failed delivery. Schedule a redelivery to send it back to dispatch."),
    ({"state": "contract_carrier", "carrier": "Keystone Freight"}, "with the carrier (Keystone Freight)",
     "With the carrier (Keystone Freight); the fleet doesn't deliver it."),
    ({"state": "completed", "delivered": True}, "delivered", "Delivered."),
    ({"state": "completed", "delivered": True, "carrier": "Keystone Freight"}, "delivered",
     "Delivered by Keystone Freight."),
    ({"state": "completed"}, "closed", "Closed in dispatch without a delivery."),
])
def test_dispatch_text(args, summary, message):
    assert dispatch_text(**args) == (summary, message)


def test_plan_swaps_uses_each_candidate_once_least_urgent_first():
    waiting = [{"id": 1}, {"id": 2}, {"id": 3}]
    candidates = [{"id": 10, "driver_id": 2}, {"id": 11, "driver_id": 3}]
    assert plan_swaps(waiting, candidates) == [(waiting[0], candidates[0]), (waiting[1], candidates[1])]
    assert plan_swaps(waiting, []) == []


# --- The pending line ----------------------------------------------------------------------------


def test_the_line_puts_redeliveries_first_then_the_earliest_deadline(fleet_db, jamal_fleet):
    order = services.create_order(fleet_db, order_fields())  # driver 1, created now
    case = failed_case(fleet_db, driver_id=1)
    services.finish_delivery(fleet_db, 1)
    on_run(fleet_db, 1, 2, 3, 4)  # nobody can take anything, and nobody can be swapped
    older_later = insert_pending(fleet_db, minutes_ago=120, due_in_minutes=180)
    newer_sooner = insert_pending(fleet_db, minutes_ago=60, due_in_minutes=60)
    oldest_no_deadline = insert_pending(fleet_db, minutes_ago=180, due_in_minutes=None)
    assert services.requeue_order(fleet_db, order["id"])["status"] == "pending"

    line = repo.pending_orders(fleet_db)
    # The redelivery beats older fresh orders; an earlier deadline beats an older order; no deadline is last.
    assert [o["id"] for o in line] == [order["id"], newer_sooner, older_later, oldest_no_deadline]
    assert [o["is_redelivery"] for o in line] == [1, 0, 0, 0]
    assert page(jamal_fleet, case["id"])["order_dispatch"]["position"] == 1

    # A driver comes free: auto-assign hands the line out in that order.
    sync_db(fleet_db).batch([real_repo.set_driver_on_run(4, False)])
    assert services.auto_assign(fleet_db) == 3
    assert [repo.get_order(fleet_db, i)["status"] for i in (order["id"], newer_sooner, older_later)] == ["assigned"] * 3
    assert repo.get_order(fleet_db, oldest_no_deadline)["status"] == "pending"


# --- The swap ------------------------------------------------------------------------------------


def test_a_redelivery_takes_the_least_urgent_slot_when_every_driver_is_full(dana, db):
    """The seeded drivers are all full and haven't started. Driver 1 starts and fails one."""
    case = failed_case(db)
    expected = repo.swap_candidates(db)[0]  # least urgent order of a driver who hasn't started
    assert expected["driver_id"] != 1  # driver 1 is on a run
    loads = {i: d["assigned_count"] for i, d in drivers(db).items()}

    body = act(dana, case["id"], 1, action_type="scheduled_redelivery", status="in_progress").json()
    assert body["order"]["status"] == "assigned" and body["order"]["driver"]["id"] == expected["driver_id"]
    name, bumped = expected["driver_name"], expected["tracking_number"]
    dispatch = body["order_dispatch"]
    assert dispatch["state"] == "assigned" and dispatch["driver"] == {"id": expected["driver_id"], "name": name}
    assert dispatch["summary"] == f"assigned to {name}; {bumped} went back to pending to make room"
    assert dispatch["message"] == (f"Assigned to {name}; not out yet. {bumped} went back to pending"
                                   " to make room for this redelivery.")

    # The bumped order is pending again, and its history says why.
    assert repo.get_order(db, expected["id"])["status"] == "pending"
    last = events(db, expected["id"])[-1]
    assert (last["source"], last["event_type"]) == ("system", "bumped_for_redelivery")
    assert last["note"] == f"Moved back to pending so {name} could take redelivery {body['tracking_number']}."
    # The redelivery's case timeline says who got it and who made room.
    entry = next(e for e in body["timeline"] if e["kind"] == "redelivery_prioritized")
    assert entry["source"] == "event" and entry["actor"]["kind"] == "system"
    assert entry["note"] == f"Assigned to {name}; {bumped} went back to pending to make room."

    # Same number of orders per driver; nobody over the limit.
    after = {i: d["assigned_count"] for i, d in drivers(db).items()}
    assert after[expected["driver_id"]] == loads[expected["driver_id"]] == 3
    assert within_limits(db)
    assert body["recommendation"]["rule"] == "redelivery_under_way"
    assert body["version"] == 2  # one case write: the swap is in the order's events, not the case history


def test_no_swap_when_every_other_driver_is_on_a_run(dana, db):
    on_run(db, 2, 3, 4)
    case = failed_case(db)  # driver 1 is on a run too now
    body = act(dana, case["id"], 1, action_type="scheduled_redelivery", status="in_progress").json()
    assert body["order"]["status"] == "pending"
    dispatch = body["order_dispatch"]
    assert dispatch["state"] == "pending" and dispatch["position"] == 1 and dispatch["driver"] is None
    assert dispatch["drivers"] == {"total": 4, "free": 0, "on_run": 4, "full": 0}
    assert dispatch["message"] == ("Waiting for a free driver: all 4 drivers are out on a run. Redeliveries go first:"
                                   " it goes to the next driver who finishes a run (1st in line).")
    assert not [e for e in events(db, case["order_id"]) if e["source"] == "system"]


def test_a_redelivery_never_bumps_another_redelivery(db):
    on_run(db, 3, 4)
    # Driver 2 holds a single order and can hold only one.
    held = repo.driver_assigned_orders(db, 2)
    for row in held[1:]:
        services.unassign_order(db, row["order_id"])
    sync_db(db).run("UPDATE drivers SET max_orders = 1 WHERE id = 2")

    first = failed_case(db)
    assert services.requeue_order(db, first["order_id"])["status"] == "assigned"
    assert repo.active_assignment(db, first["order_id"])["driver_id"] == 2  # took driver 2's only slot
    assert repo.get_order(db, held[0]["order_id"])["status"] == "pending"

    second = failed_case(db)  # driver 1's next order fails too
    assert services.requeue_order(db, second["order_id"])["status"] == "pending"  # driver 2 holds only a redelivery
    assert repo.active_assignment(db, first["order_id"])["driver_id"] == 2
    line = repo.pending_orders(db)
    assert (line[0]["id"], line[0]["is_redelivery"]) == (second["order_id"], 1)
    assert drivers(db)[2]["assigned_count"] == 1 and within_limits(db)


def test_a_swap_that_loses_a_race_plans_again(db, monkeypatch):
    """Between the read and the batch, the chosen driver starts their run: the guards
    refuse the batch, and the next plan uses another driver."""
    case = failed_case(db)
    real_candidates = real_repo.swap_candidates
    raced = []

    async def racing(database):
        rows = await real_candidates(database)
        if not raced:
            raced.append(rows[0]["driver_id"])
            await real_services.start_delivery(database, rows[0]["driver_id"])
        return rows

    monkeypatch.setattr(real_repo, "swap_candidates", racing)
    assert services.requeue_order(db, case["order_id"])["status"] == "assigned"
    driver = repo.active_assignment(db, case["order_id"])["driver_id"]
    assert driver not in (1, raced[0])
    assert within_limits(db)
    # The refused batch left nothing behind: one swap's events, no more.
    swapped = [e for e in sync_db(db).all("SELECT * FROM shipment_events WHERE event_type = 'bumped_for_redelivery'")]
    assert len(swapped) == 1


# --- The dispatch status in each state, and the whole loop ----------------------------------------


def test_the_full_loop_reaches_a_driver_at_once(dana, db):
    case = failed_case(db)
    body = page(dana, case["id"])
    assert body["order_dispatch"]["state"] == "under_review"
    assert body["order_dispatch"]["message"].startswith("Held under review after a failed delivery.")

    body = act(dana, case["id"], 1, action_type="scheduled_redelivery", status="in_progress").json()
    driver = body["order_dispatch"]["driver"]
    assert body["order_dispatch"]["state"] == "assigned" and driver["id"] != 1
    assert body["recommendation"]["rule"] == "redelivery_under_way" and body["recommendation"]["prefill"] is None

    services.start_delivery(db, driver["id"])
    body = page(dana, case["id"])
    assert body["order_dispatch"]["state"] == "out_for_delivery"
    assert body["order_dispatch"]["message"] == f"Out for delivery with {driver['name']}."
    assert body["recommendation"]["rule"] == "redelivery_under_way"

    delivery = next(d for d in repo.open_deliveries(db, driver["id"]) if d["order_id"] == case["order_id"])
    services.report_result(db, driver["id"], delivery["id"], True)
    body = page(dana, case["id"])
    assert body["order_dispatch"] == {"state": "completed", "driver": None, "carrier": None, "position": None,
                                      "drivers": None, "summary": "delivered", "message": "Delivered."}
    resolve_as_recommended(dana, case["id"])


def test_the_loop_when_the_redelivery_has_to_wait_for_a_run_to_finish(dana, db):
    on_run(db, 2, 3, 4)
    case = failed_case(db)
    body = act(dana, case["id"], 1, action_type="scheduled_redelivery", status="in_progress").json()
    assert body["order_dispatch"]["summary"] == "waiting for a free driver (1st in line)"
    assert body["recommendation"]["rule"] == "redelivery_under_way"

    for delivery in repo.open_deliveries(db, 1):
        services.report_result(db, 1, delivery["id"], True)
    services.finish_delivery(db, 1)  # driver 1 is free: the redelivery goes first
    body = page(dana, case["id"])
    name = drivers(db)[1]["name"]
    assert body["order_dispatch"]["state"] == "assigned" and body["order_dispatch"]["driver"]["id"] == 1
    assert body["order_dispatch"]["message"] == f"Assigned to {name}; not out yet."

    delivery = next(d for d in services.start_delivery(db, 1) if d["order_id"] == case["order_id"])
    services.report_result(db, 1, delivery["id"], True)
    resolve_as_recommended(dana, case["id"])


def test_pending_with_a_free_driver(fleet_db, jamal_fleet):
    """A manager unassigned the redelivery (unassign doesn't auto-assign), so it waits with drivers free."""
    order = services.create_order(fleet_db, order_fields())
    case = failed_case(fleet_db, driver_id=1)
    services.finish_delivery(fleet_db, 1)
    services.requeue_order(fleet_db, order["id"])
    services.unassign_order(fleet_db, order["id"])
    dispatch = page(jamal_fleet, case["id"])["order_dispatch"]
    assert dispatch["state"] == "pending" and dispatch["position"] == 1
    assert dispatch["drivers"] == {"total": 4, "free": 4, "on_run": 0, "full": 0}
    assert dispatch["message"] == ("Waiting in dispatch (1st in line). 4 of 4 drivers are free, so the next"
                                   " auto-assign gives it out; a manager can also assign it now.")


def test_a_contract_carrier_order_is_with_the_carrier(dana, db):
    rows = dana.get("/api/exceptions").json()["rows"]
    row = next(r for r in rows if r["route"] and r["route"]["carrier_kind"] == "contract"
               and repo.get_order(db, r["order_id"])["status"] == "pending")
    dispatch = page(dana, row["id"])["order_dispatch"]
    carrier = row["route"]["carrier"]
    assert dispatch["state"] == "contract_carrier" and dispatch["carrier"] == carrier
    assert dispatch["position"] is None and dispatch["drivers"] is None
    assert dispatch["message"] == f"With the carrier ({carrier}); the fleet doesn't deliver it."


# --- The seeded cases ------------------------------------------------------------------------------


@pytest.mark.parametrize("tracking", ["TRK-TAGDBY", "TRK-MUKR6Y"])
def test_a_seeded_held_order_swaps_onto_its_routes_driver(dana, db, tracking):
    """The demo as it starts: every driver holds 3 unstarted orders on one route. A redelivery
    scheduled on a seeded case is a redelivery (its seed has the failed delivery), so it takes
    the slot of the least urgent order of the driver on its route, who hasn't started."""
    order = next(o for o in repo.list_orders(db, "under-review") if o["tracking_number"] == tracking)
    case = repo.open_case_for_order(db, order["id"])
    route_driver = next(d for d, routes in repo.held_routes(db).items() if order["route_id"] in routes)
    theirs = [c for c in repo.swap_candidates(db) if c["driver_id"] == route_driver]
    assert len(theirs) == 3  # all of that driver's orders: nobody has started
    bumped = theirs[0]  # least urgent first
    assert all(d["assigned_count"] == 3 and not d["on_run"] for d in drivers(db).values())

    response = act(dana, case["id"], case["version"], action_type="scheduled_redelivery")
    assert response.status_code == 200, response.text
    body = response.json()
    name = drivers(db)[route_driver]["name"]
    assert body["order_dispatch"]["state"] == "assigned"
    assert body["order_dispatch"]["driver"] == {"id": route_driver, "name": name}
    assert body["order_dispatch"]["summary"] == (f"assigned to {name}; {bumped['tracking_number']}"
                                                 " went back to pending to make room")
    assert repo.active_assignment(db, order["id"])["driver_id"] == route_driver
    assert repo.get_order(db, bumped["id"])["status"] == "pending"
    assert repo.get_order(db, bumped["id"])["route_id"] == order["route_id"]  # one of that driver's own route
    assert drivers(db)[route_driver]["assigned_count"] == 3 and within_limits(db)
