import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.config import DEFAULT_SECRET_KEY, IN_WORKER, apply_worker_env, settings
from app.db import ConflictError, DatabaseConflict, local_db
from app.exceptions.workspace import Forbidden, Invalid, VersionConflict
from app.exceptions.analysis import SentimentOff
from app.routers import analytics, auth, driver, exceptions, imports, intake, manager, staff, tickets
from app.routers import messages as message_routes
from app.services import NotFoundError

log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not IN_WORKER:  # on Cloudflare, migrations and seeding are run with wrangler instead
        from app.seed import seed_if_empty

        db = local_db()
        db.migrate()
        if settings.seed_on_empty:
            await seed_if_empty(db, settings.demo_password)
    if not IN_WORKER and settings.auth_mode == "local" and settings.secret_key == DEFAULT_SECRET_KEY:
        log.warning("SECRET_KEY is the built-in dev value; set your own before deploying.")
    yield


app = FastAPI(
    title="Routewise",
    lifespan=lifespan,
    # Under /api so they are reachable on Cloudflare, where only /api/* goes to the API Worker.
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)
app.include_router(auth.router)
app.include_router(intake.router)
app.include_router(manager.router)
app.include_router(driver.router)
app.include_router(exceptions.router)
app.include_router(message_routes.router)  # .../{id}/draft and .../{id}/messages
app.include_router(staff.router)
app.include_router(tickets.router)
app.include_router(analytics.router)
app.include_router(imports.router)


@app.exception_handler(NotFoundError)
async def not_found(request: Request, exc: NotFoundError):
    return JSONResponse({"detail": str(exc)}, status_code=404)


@app.exception_handler(ConflictError)
async def conflict(request: Request, exc: ConflictError):
    """409. `code` tells the kinds apart: "state" (not possible in the current state),
    "changed" (a database rule refused a write made from a stale read)."""
    if isinstance(exc, DatabaseConflict):
        return JSONResponse({"detail": "That just changed. Refresh and try again.", "code": "changed"}, status_code=409)
    return JSONResponse({"detail": str(exc), "code": "state"}, status_code=409)


@app.exception_handler(VersionConflict)
async def version_conflict(request: Request, exc: VersionConflict):
    """409 on a case write made from an old version: who changed it, when, and the version now."""
    return JSONResponse({"detail": str(exc), "code": "version_conflict", "conflict": exc.info}, status_code=409)


@app.exception_handler(Forbidden)
async def forbidden(request: Request, exc: Forbidden):
    return JSONResponse({"detail": str(exc)}, status_code=403)


@app.exception_handler(SentimentOff)
async def sentiment_off(request: Request, exc: SentimentOff):
    return JSONResponse({"detail": str(exc), "code": "sentiment_off"}, status_code=503)


@app.exception_handler(Invalid)
async def invalid(request: Request, exc: Invalid):
    return JSONResponse({"detail": str(exc)}, status_code=422)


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
            response.headers["Access-Control-Allow-Methods"] = "GET, POST"
            response.headers["Access-Control-Allow-Headers"] = "content-type, x-intake-key"
            response.headers["Access-Control-Max-Age"] = "600"
    else:
        response = await call_next(request)
    if allowed:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
    return response


# Registered last so it runs first: a middleware added later wraps the earlier ones. The
# intake CORS check above answers a preflight itself, so the Worker's settings (such as
# INTAKE_ALLOWED_ORIGINS) must already be applied when it runs.
@app.middleware("http")
async def worker_env(request: Request, call_next):
    """In the Worker, read settings from its vars and secrets on each request."""
    env = request.scope.get("env")
    if env is not None:
        apply_worker_env(env)
    return await call_next(request)


@app.get("/api/health")
def health():
    return {"status": "ok"}
