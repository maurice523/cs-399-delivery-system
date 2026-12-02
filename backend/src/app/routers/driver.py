from fastapi import APIRouter, BackgroundTasks, Depends

from app import repo, services
from app.auth import User, require_driver
from app.db import Database, get_db
from app.exceptions import analysis
from app.routers.manager import with_state
from app.schemas import DriverBoardOut, DriverOrderOut, ResultIn

router = APIRouter(prefix="/api", tags=["driver"])


async def board(db: Database, driver_id: int) -> dict:
    return {
        "driver": with_state(await repo.get_driver_with_load(db, driver_id)),
        "assigned": await repo.driver_orders(db, driver_id, "assigned"),
        "out_for_delivery": await repo.driver_orders(db, driver_id, "out-for-delivery"),
        "history": await repo.driver_history(db, driver_id),
    }


@router.get("/me/orders", response_model=DriverBoardOut)
async def my_orders(user: User = Depends(require_driver), db: Database = Depends(get_db)):
    return await board(db, user.id)


@router.post("/me/start-delivery", response_model=DriverBoardOut)
async def start_delivery(user: User = Depends(require_driver), db: Database = Depends(get_db)):
    await services.start_delivery(db, user.id)
    return await board(db, user.id)


@router.post("/deliveries/{delivery_id}/result", response_model=DriverBoardOut)
async def report_result(delivery_id: int, body: ResultIn, background: BackgroundTasks,
                        user: User = Depends(require_driver), db: Database = Depends(get_db)):
    """Not delivered with the driver's own words: the sentiment model scores them after
    the report is saved, as a background task, so the driver never waits on (or
    fails because of) the model."""
    order = await services.report_result(db, user.id, delivery_id, body.success, body.reason, body.reason_code)
    if not body.success and body.reason:
        background.add_task(analysis.after_driver_report, db, order["id"], body.reason)
    return await board(db, user.id)


@router.post("/me/finish-delivery", response_model=DriverBoardOut)
async def finish_delivery(user: User = Depends(require_driver), db: Database = Depends(get_db)):
    await services.finish_delivery(db, user.id)
    return await board(db, user.id)
