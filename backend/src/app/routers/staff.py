from fastapi import APIRouter, Depends

from app import repo
from app.auth import require_staff
from app.db import Database, get_db
from app.exceptions.constants import OWNER_ROLES
from app.schemas import ServedCityOut, StaffOut

router = APIRouter(prefix="/api", tags=["staff"], dependencies=[Depends(require_staff)])


@router.get("/staff", response_model=list[StaffOut])
async def list_staff(can_own: bool | None = None, db: Database = Depends(get_db)):
    """Staff for an owner picker: everyone, or with ?can_own=true only dispatchers and
    managers (the valid owner_id values), each with the open cases they own. By name."""
    rows = [{**row, "can_own": row["role"] in OWNER_ROLES} for row in await repo.staff_with_load(db)]
    return [row for row in rows if can_own is None or row["can_own"] == can_own]


@router.get("/cities", response_model=list[ServedCityOut])
async def list_cities(db: Database = Depends(get_db)):
    """The cities we deliver to, with each one's route and carrier, by state and then name:
    the case page's picker for a corrected address. The same list as GET /api/intake/cities."""
    return await repo.served_cities(db)
