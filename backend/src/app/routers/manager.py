from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends

from app import repo, services
from app.auth import User, require_manager
from app.db import Database, get_db, to_iso
from app.schemas import AssignIn, AutoAssignOut, DriverOut, OrderOut, OrderStatus, ResetOut

router = APIRouter(prefix="/api", tags=["manager"], dependencies=[Depends(require_manager)])


def with_state(driver: dict) -> dict:
    if driver["out_count"] > 0:
        state = "out"
    elif driver["on_run"]:
        state = "returning"
    elif driver["assigned_count"] >= driver["max_orders"]:
        state = "full"
    else:
        state = "free"
    return {**driver, "state": state}


async def detailed(db: Database, order_id: int) -> dict:
    return await repo.get_order_detailed(db, order_id)


@router.get("/orders", response_model=list[OrderOut])
async def list_orders(status: OrderStatus | None = None, db: Database = Depends(get_db)):
    """The order board: orders our own drivers carry, leaving out those completed over a day ago."""
    since = to_iso(datetime.now(timezone.utc) - timedelta(hours=repo.BOARD_COMPLETED_HOURS))
    return await repo.list_orders_detailed(db, status, completed_since=since)


@router.get("/drivers", response_model=list[DriverOut])
async def list_drivers(db: Database = Depends(get_db)):
    return [with_state(d) for d in await repo.drivers_with_load(db)]


@router.post("/orders/auto-assign", response_model=AutoAssignOut)
async def auto_assign(db: Database = Depends(get_db)):
    return {"assigned": await services.auto_assign(db)}


@router.post("/orders/{order_id}/assign", response_model=OrderOut)
async def assign(order_id: int, body: AssignIn, db: Database = Depends(get_db)):
    await services.assign_order(db, order_id, body.driver_id)
    return await detailed(db, order_id)


@router.post("/orders/{order_id}/unassign", response_model=OrderOut)
async def unassign(order_id: int, db: Database = Depends(get_db)):
    await services.unassign_order(db, order_id)
    return await detailed(db, order_id)


@router.post("/orders/{order_id}/requeue", response_model=OrderOut)
async def requeue(order_id: int, user: User = Depends(require_manager), db: Database = Depends(get_db)):
    """Under review -> pending, logged on the order's open case as a scheduled redelivery."""
    await services.requeue_order(db, order_id, user.id)
    return await detailed(db, order_id)


@router.post("/orders/reset-demo", response_model=ResetOut)
async def reset_demo(db: Database = Depends(get_db)):
    """Back to the starting data: the history, its cases, and 20 live orders (12 assigned, 8 pending)."""
    return await services.reset_demo_orders(db)


@router.post("/orders/reset-empty", response_model=ResetOut)
async def reset_empty(db: Database = Depends(get_db)):
    """Delete every order and delivery, so there are none. New orders then come from the store."""
    return await services.clear_all_orders(db)
