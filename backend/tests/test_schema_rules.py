"""The database refuses invalid states on its own, whatever the Python code does."""

import pytest

from tests.sync import repo, sync_db
from app.db import ConflictError, Stmt, now_iso


def first_order(db, status):
    """The oldest order in that status that our own drivers carry. (A contract carrier's
    pending order may go straight to completed, when its carrier reports it delivered.)"""
    return sync_db(db).first(
        f"SELECT o.* FROM orders o WHERE o.status = ? AND {repo.FLEET_ORDER} ORDER BY o.created_at, o.id", (status,))


def active_assignment(db, order_id):
    return sync_db(db).first("SELECT * FROM assigned_orders WHERE order_id = ? AND is_active = 1", (order_id,))


def start_delivery_stmts(db, order_id):
    a = active_assignment(db, order_id)
    return [
        Stmt(
            "INSERT INTO deliveries (assigned_order_id, order_id, driver_id, started_at) VALUES (?, ?, ?, ?)",
            (a["id"], order_id, a["driver_id"], now_iso()),
        ),
        Stmt("UPDATE orders SET status = 'out-for-delivery' WHERE id = ?", (order_id,)),
    ]


def test_skipping_a_step_is_refused(db):
    order = first_order(db, "pending")
    with pytest.raises(ConflictError, match="invalid order status transition"):
        sync_db(db).run("UPDATE orders SET status = 'completed' WHERE id = ?", (order["id"],))


def test_assigned_needs_an_assignment_row(db):
    order = first_order(db, "pending")
    with pytest.raises(ConflictError, match="no active assignment"):
        sync_db(db).run("UPDATE orders SET status = 'assigned' WHERE id = ?", (order["id"],))


def test_an_order_cannot_have_two_active_assignments(db):
    order = first_order(db, "assigned")
    with pytest.raises(ConflictError, match="UNIQUE"):
        sync_db(db).run(
            "INSERT INTO assigned_orders (order_id, driver_id, assigned_at, assigned_by) VALUES (?, 1, ?, 'manager')",
            (order["id"], now_iso()),
        )


def test_failed_batch_saves_nothing(db):
    pending = first_order(db, "pending")
    with pytest.raises(ConflictError):
        sync_db(db).batch(
            [
                Stmt("UPDATE orders SET customer_name = 'changed' WHERE id = ?", (pending["id"],)),
                Stmt("UPDATE orders SET status = 'completed' WHERE id = ?", (pending["id"],)),
            ]
        )
    assert sync_db(db).first("SELECT customer_name FROM orders WHERE id = ?", (pending["id"],))["customer_name"] != "changed"


def test_start_delivery_then_complete(db):
    order = first_order(db, "assigned")
    sync_db(db).batch(start_delivery_stmts(db, order["id"]))
    assert sync_db(db).first("SELECT status FROM orders WHERE id = ?", (order["id"],))["status"] == "out-for-delivery"

    a = active_assignment(db, order["id"])
    sync_db(db).batch(
        [
            Stmt(
                "UPDATE deliveries SET finished_at = ?, outcome = 'success' WHERE order_id = ? AND finished_at IS NULL",
                (now_iso(), order["id"]),
            ),
            Stmt("UPDATE assigned_orders SET is_active = 0 WHERE id = ?", (a["id"],)),
            Stmt("UPDATE orders SET status = 'completed' WHERE id = ?", (order["id"],)),
        ]
    )
    assert sync_db(db).first("SELECT status FROM orders WHERE id = ?", (order["id"],))["status"] == "completed"


def test_cannot_unassign_while_out_for_delivery(db):
    order = first_order(db, "assigned")
    sync_db(db).batch(start_delivery_stmts(db, order["id"]))
    with pytest.raises(ConflictError, match="open delivery"):
        sync_db(db).run("UPDATE assigned_orders SET is_active = 0 WHERE order_id = ?", (order["id"],))


def test_cannot_complete_while_delivery_still_open(db):
    order = first_order(db, "assigned")
    sync_db(db).batch(start_delivery_stmts(db, order["id"]))
    with pytest.raises(ConflictError):
        sync_db(db).run("UPDATE orders SET status = 'completed' WHERE id = ?", (order["id"],))


def test_delivery_must_match_the_active_driver(db):
    order = first_order(db, "assigned")
    a = active_assignment(db, order["id"])
    other_driver = 1 if a["driver_id"] != 1 else 2
    with pytest.raises(ConflictError, match="does not match"):
        sync_db(db).run(
            "INSERT INTO deliveries (assigned_order_id, order_id, driver_id, started_at) VALUES (?, ?, ?, ?)",
            (a["id"], order["id"], other_driver, now_iso()),
        )


def test_auto_assign_statement_refuses_a_full_driver(db):
    # Every driver already has 3 orders, so this stale plan must roll back.
    order = first_order(db, "pending")
    with pytest.raises(ConflictError, match="no active assignment"):
        sync_db(db).batch(repo.auto_assign(order["id"], 1, now_iso()))
