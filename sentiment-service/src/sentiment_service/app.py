"""HTTP API for the sentiment models.

    POST /analyze   {"text": "...", "model": "cardiff"}  ->  negativity, top label, every score
    GET  /health    "ok" once the models are loaded

Every /analyze call needs the header `X-Service-Key: <SERVICE_KEY>`.

Settings (environment variables):
    SERVICE_KEY     required; the shared secret the Routewise backend sends
    MODELS          comma-separated models to load (default "cardiff")
    DEFAULT_MODEL   used when a request names no model (default: the first in MODELS)
    MODELS_DIR      where fetch_models.py put the files (default: ./models)
    ORT_THREADS     ONNX Runtime threads per request (default 1)
"""

import hmac
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from sentiment_service.models import DEFAULT_MODELS_DIR, load_models

MAX_TEXT_CHARS = 2000


class AnalyzeIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    model: str | None = None


class AnalyzeOut(BaseModel):
    model: str
    negativity: float
    label: str
    scores: dict[str, float]


def settings_from_env() -> dict:
    key = os.environ.get("SERVICE_KEY", "")
    if not key:
        raise RuntimeError("SERVICE_KEY is not set")
    names = [n.strip() for n in os.environ.get("MODELS", "cardiff").split(",") if n.strip()]
    default = os.environ.get("DEFAULT_MODEL") or names[0]
    if default not in names:
        raise RuntimeError(f"DEFAULT_MODEL {default!r} is not in MODELS {names}")
    return {
        "key": key,
        "names": names,
        "default": default,
        "models_dir": Path(os.environ.get("MODELS_DIR", DEFAULT_MODELS_DIR)),
        "threads": int(os.environ.get("ORT_THREADS", "1")),
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = settings_from_env()
    app.state.settings = settings
    app.state.models = load_models(settings["names"], settings["models_dir"], settings["threads"])
    yield


app = FastAPI(title="Routewise sentiment", lifespan=lifespan, docs_url=None, redoc_url=None)


def require_key(request: Request, x_service_key: Annotated[str | None, Header()] = None) -> None:
    expected = request.app.state.settings["key"]
    if x_service_key is None or not hmac.compare_digest(x_service_key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="missing or wrong X-Service-Key")


@app.get("/health")
def health() -> str:
    return "ok"


@app.post("/analyze", response_model=AnalyzeOut, dependencies=[Depends(require_key)])
def analyze(body: AnalyzeIn, request: Request) -> AnalyzeOut:
    # A plain (non-async) function: FastAPI runs it in a worker thread, so a slow model
    # call doesn't block other requests.
    models = request.app.state.models
    name = body.model or request.app.state.settings["default"]
    if name not in models:
        raise HTTPException(status_code=422, detail=f"model {name!r} is not loaded; available: {list(models)}")
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="text is blank")
    result = models[name].analyze(text)
    return AnalyzeOut(model=result.model, negativity=result.negativity, label=result.label, scores=result.scores)
