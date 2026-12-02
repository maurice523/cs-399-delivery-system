from tests.sync import repo, services, sync_db
from app.services import plan_auto_assignments
from tests.helpers import live_counts


def driver(id, assigned=0, out=0, max_orders=3, on_run=0):
    return {"id": id, "assigned_count": assigned, "out_count": out, "max_orders": max_orders, "on_run": on_run}


def orders(n):
    return [{"id": i} for i in range(1, n + 1)]


def test_spreads_orders_round_robin():
    pairs = plan_auto_assignments(orders(5), [driver(1), driver(2)])
    assert pairs == [(1, 1), (2, 2), (3, 1), (4, 2), (5, 1)]


def test_least_loaded_driver_goes_first():
    pairs = plan_auto_assignments(orders(2), [driver(1, assigned=2), driver(2, assigned=0)])
    assert pairs == [(1, 2), (2, 2)]


def test_skips_drivers_out_on_delivery_or_full():
    pairs = plan_auto_assignments(orders(3), [driver(1, out=2), driver(2, assigned=3), driver(3, assigned=2)])
    assert pairs == [(1, 3)]


def test_skips_a_returning_driver_who_has_not_finished():
    pairs = plan_auto_assignments(orders(2), [driver(1, on_run=1), driver(2)])
    assert pairs == [(1, 2), (2, 2)]


def test_nothing_to_do():
    assert plan_auto_assignments([], [driver(1)]) == []
    assert plan_auto_assignments(orders(2), []) == []


def test_auto_assign_on_seeded_db_does_nothing_when_all_full(db):
    assert services.auto_assign(db) == 0
    assert live_counts(db) == {"assigned": 12, "pending": 8}
