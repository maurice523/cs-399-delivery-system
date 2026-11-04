import secrets

from fastapi import APIRouter, Depends, Header, HTTPException

from app import services
from app.config import settings
from app.db import Database, get_db
from app.schemas import IntakeOrderIn, IntakeOut

router = APIRouter(prefix="/api/intake", tags=["intake"])


def check_intake_key(x_intake_key: str | None = Header(default=None)) -> None:
    """Public by default. If INTAKE_API_KEY is set, the store must send it."""
    expected = settings.intake_api_key
    if expected and not (x_intake_key and secrets.compare_digest(x_intake_key, expected)):
        raise HTTPException(status_code=401, detail="Invalid intake key")


@router.post("/orders", status_code=201, response_model=IntakeOut, dependencies=[Depends(check_intake_key)])
async def create_order(body: IntakeOrderIn, db: Database = Depends(get_db)):
    """The only way an order gets created: saved as pending, then auto-assigned."""
    return await services.create_order(db, body.model_dump())
