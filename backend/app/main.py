import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import DEFAULT_SECRET_KEY, settings
from app.db import get_db
from app.routers import auth
from app.seed import seed_if_empty

log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = get_db()
    db.migrate()
    if settings.seed_on_empty:
        seed_if_empty(db, settings.demo_password)
    if settings.secret_key == DEFAULT_SECRET_KEY:
        log.warning("SECRET_KEY is the built-in dev value; set your own before deploying.")
    yield


app = FastAPI(title="Package Tracking MVP", lifespan=lifespan)
app.include_router(auth.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}
