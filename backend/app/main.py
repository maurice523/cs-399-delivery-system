import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.config import DEFAULT_SECRET_KEY, settings
from app.db import ConflictError, DatabaseConflict, get_db
from app.routers import auth, driver, intake, manager
from app.seed import seed_if_empty
from app.services import NotFoundError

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
app.include_router(intake.router)
app.include_router(manager.router)
app.include_router(driver.router)


@app.exception_handler(NotFoundError)
async def not_found(request: Request, exc: NotFoundError):
    return JSONResponse({"detail": str(exc)}, status_code=404)


@app.exception_handler(ConflictError)
async def conflict(request: Request, exc: ConflictError):
    if isinstance(exc, DatabaseConflict):
        detail = "That just changed. Refresh and try again."
    else:
        detail = str(exc)
    return JSONResponse({"detail": detail}, status_code=409)


@app.middleware("http")
async def intake_cors(request: Request, call_next):
    """Let the store's website (another domain) call the intake endpoint, and nothing else."""
    if not request.url.path.startswith("/api/intake/"):
        return await call_next(request)
    origin = request.headers.get("origin")
    allowed = origin is not None and origin in settings.intake_allowed_origins
    if request.method == "OPTIONS":
        response = Response(status_code=204 if allowed else 403)
        if allowed:
            response.headers["Access-Control-Allow-Methods"] = "POST"
            response.headers["Access-Control-Allow-Headers"] = "content-type, x-intake-key"
            response.headers["Access-Control-Max-Age"] = "600"
    else:
        response = await call_next(request)
    if allowed:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
    return response


@app.get("/api/health")
def health():
    return {"status": "ok"}
