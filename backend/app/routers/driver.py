from fastapi import APIRouter, Depends

from app import repo, services
from app.auth import User, require_driver
from app.db import Database, get_db
from app.routers.manager import with_state
from app.schemas import DriverBoardOut, DriverOrderOut, ResultIn

router = APIRouter(prefix="/api", tags=["driver"])


def board(db: Database, driver_id: int) -> dict:
    return {
        "driver": with_state(repo.get_driver_with_load(db, driver_id)),
        "assigned": repo.driver_orders(db, driver_id, "assigned"),
        "out_for_delivery": repo.driver_orders(db, driver_id, "out-for-delivery"),
        "history": repo.driver_history(db, driver_id),
    }


@router.get("/me/orders", response_model=DriverBoardOut)
def my_orders(user: User = Depends(require_driver), db: Database = Depends(get_db)):
    return board(db, user.id)


@router.post("/me/start-delivery", response_model=DriverBoardOut)
def start_delivery(user: User = Depends(require_driver), db: Database = Depends(get_db)):
    services.start_delivery(db, user.id)
    return board(db, user.id)


@router.post("/deliveries/{delivery_id}/result", response_model=DriverBoardOut)
def report_result(delivery_id: int, body: ResultIn, user: User = Depends(require_driver), db: Database = Depends(get_db)):
    services.report_result(db, user.id, delivery_id, body.success, body.reason)
    return board(db, user.id)
