import secrets

from fastapi import APIRouter, Depends, Header, HTTPException

from app import repo, services
from app.config import settings
from app.db import Database, get_db
from app.schemas import IntakeCityOut, IntakeCustomerOut, IntakeOrderIn, IntakeOut

router = APIRouter(prefix="/api/intake", tags=["intake"])


def check_intake_key(x_intake_key: str | None = Header(default=None)) -> None:
    """Public by default. If INTAKE_API_KEY is set, the store must send it."""
    expected = settings.intake_api_key
    if expected and not (x_intake_key and secrets.compare_digest(x_intake_key, expected)):
        raise HTTPException(status_code=401, detail="Invalid intake key")


def field_error(field: str, message: str) -> HTTPException:
    """A 422 shaped like FastAPI's own, so the store shows it next to the field."""
    return HTTPException(status_code=422, detail=[{"type": "value_error", "loc": ["body", field], "msg": message}])


@router.post("/orders", status_code=201, response_model=IntakeOut, dependencies=[Depends(check_intake_key)])
async def create_order(body: IntakeOrderIn, db: Database = Depends(get_db)):
    """The only way an order gets created: saved as pending with its deadline, route and
    customer, then auto-assigned. The city must be one we serve (GET /cities): 422 otherwise."""
    if body.customer_id is not None and await repo.get_customer(db, body.customer_id) is None:
        raise field_error("customer_id", "Unknown customer")
    try:
        return await services.create_order(db, body.model_dump())
    except services.UnservedCity as exc:
        raise field_error("city", str(exc)) from None


@router.get("/customers", response_model=list[IntakeCustomerOut], dependencies=[Depends(check_intake_key)])
async def list_customers(db: Database = Depends(get_db)):
    """The known customers, so the store can place an order for one (key accounts first)."""
    return await repo.list_customers(db)


@router.get("/cities", response_model=list[IntakeCityOut], dependencies=[Depends(check_intake_key)])
async def list_cities(db: Database = Depends(get_db)):
    """The cities we deliver to, by state and then name: the store's city picker."""
    return await repo.served_cities(db)
