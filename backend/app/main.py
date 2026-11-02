from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import settings
from app.db import get_db
from app.seed import seed_if_empty


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = get_db()
    db.migrate()
    if settings.seed_on_empty:
        seed_if_empty(db, settings.demo_password)
    yield


app = FastAPI(title="Package Tracking MVP", lifespan=lifespan)


@app.get("/api/health")
def health():
    return {"status": "ok"}
