from tests.sync import repo, services, sync_db


def order_fields(**overrides) -> dict:
    return {
        "customer_name": "Test Customer",
        "customer_phone": "+1 555-0100",
        "address": "1 Main St",
        "city": "Springfield",
        "package_description": "Books",
        "weight_kg": 1.5,
        **overrides,
    }


def driver_of(db, order_id: int) -> int:
    return repo.active_assignment(db, order_id)["driver_id"]


def order_in_state(db, state: str) -> dict:
    """A fresh order in the given status, on a database with free drivers.

    It is created on driver 1 (the lowest id wins a tie) and then moved on.
    """
    order = services.create_order(db, order_fields())
    assert order["status"] == "assigned"
    driver_id = driver_of(db, order["id"])
    if state == "assigned":
        return order
    if state == "pending":
        return services.unassign_order(db, order["id"])
    delivery = services.start_delivery(db, driver_id)[0]
    if state == "out-for-delivery":
        return repo.get_order(db, order["id"])
    if state in ("completed", "under-review"):
        return services.report_result(db, driver_id, delivery["id"], success=(state == "completed"), reason="x")
    raise ValueError(state)
