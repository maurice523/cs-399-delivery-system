from fastapi import APIRouter, Depends

from app import repo, services
from app.auth import User, require_manager
from app.db import Database, get_db
from app.schemas import AssignIn, AutoAssignOut, DriverOut, OrderOut, OrderStatus

router = APIRouter(prefix="/api", tags=["manager"], dependencies=[Depends(require_manager)])


def with_state(driver: dict) -> dict:
    if driver["out_count"] > 0:
        state = "out"
    elif driver["assigned_count"] >= driver["max_orders"]:
        state = "full"
    else:
        state = "free"
    return {**driver, "state": state}


def detailed(db: Database, order_id: int) -> dict:
    return next(o for o in repo.list_orders_detailed(db) if o["id"] == order_id)


@router.get("/orders", response_model=list[OrderOut])
def list_orders(status: OrderStatus | None = None, db: Database = Depends(get_db)):
    return repo.list_orders_detailed(db, status)


@router.get("/drivers", response_model=list[DriverOut])
def list_drivers(db: Database = Depends(get_db)):
    return [with_state(d) for d in repo.drivers_with_load(db)]


@router.post("/orders/auto-assign", response_model=AutoAssignOut)
def auto_assign(db: Database = Depends(get_db)):
    return {"assigned": services.auto_assign(db)}


@router.post("/orders/{order_id}/assign", response_model=OrderOut)
def assign(order_id: int, body: AssignIn, db: Database = Depends(get_db)):
    services.assign_order(db, order_id, body.driver_id)
    return detailed(db, order_id)


@router.post("/orders/{order_id}/unassign", response_model=OrderOut)
def unassign(order_id: int, db: Database = Depends(get_db)):
    services.unassign_order(db, order_id)
    return detailed(db, order_id)


@router.post("/orders/{order_id}/requeue", response_model=OrderOut)
def requeue(order_id: int, db: Database = Depends(get_db)):
    services.requeue_order(db, order_id)
    return detailed(db, order_id)
