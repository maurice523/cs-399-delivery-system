"""The client for our sentiment service (sentiment-service/, on Google Cloud Run).

It runs a small open-source model (cardiff, a RoBERTa sentiment classifier),
never a frontier LLM, and is worth at most 20 of a case's 100 priority points.

analyze(text) asks the service how negative the text sounds. It returns a
Result, or None when the call failed (timeout, network error, an error status
or a reply that isn't the expected shape). It never raises, because a driver's
report or a ticket must never fail because of the model. Callers check
enabled() first: with SENTIMENT_URL unset, sentiment is off and nothing is
called (statuses stay "none"), which is also the default in tests.

post_json has two paths, picked the same way db.py picks D1 or SQLite:
- in the Cloudflare Worker, the platform's fetch, because httpx fails in
  Pyodide ("SSL is not supported"); the timeout is an AbortSignal
- locally and in tests, httpx (a dev dependency, so not bundled in the Worker)

The key goes only in the X-Service-Key header, and is never logged or returned.
"""

import asyncio
import json
import logging
import math
from dataclasses import dataclass
from typing import Any

from app import config
from app.config import settings

log = logging.getLogger("uvicorn.error")

# A cold start of the Cloud Run service was measured at about 8s from a Worker.
TIMEOUT_SECONDS = 15.0
MAX_TEXT = 2000  # the service refuses longer text


@dataclass(frozen=True)
class Result:
    model: str
    negativity: float  # 0-1
    label: str  # the top label, e.g. "negative"
    scores: dict[str, float]  # every label's score


def enabled() -> bool:
    return bool(settings.sentiment_url and settings.sentiment_url.strip())


async def post_json(url: str, body: dict, headers: dict[str, str], timeout: float) -> tuple[int, Any]:
    """POST `body` as JSON. Returns (status, the parsed JSON reply, or None if it isn't JSON).

    Raises on a network error or when `timeout` (seconds, for the whole call) runs out.
    """
    send = _post_in_worker if config.IN_WORKER else _post_with_httpx
    return await asyncio.wait_for(send(url, body, headers, timeout), timeout)


async def _post_in_worker(url: str, body: dict, headers: dict[str, str], timeout: float) -> tuple[int, Any]:
    import js  # Pyodide's bridge to JavaScript
    from workers import fetch

    response = await fetch(
        url,
        method="POST",
        headers={**headers, "Content-Type": "application/json"},
        body=json.dumps(body),
        signal=js.AbortSignal.timeout(int(timeout * 1000)),
    )
    return response.status, _parse(await response.text())


async def _post_with_httpx(url: str, body: dict, headers: dict[str, str], timeout: float) -> tuple[int, Any]:
    import httpx

    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(url, json=body, headers=headers)
    return response.status_code, _parse(response.text)


def _parse(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _probability(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) and 0.0 <= value <= 1.0 else None


def to_result(data: Any) -> Result | None:
    """The service's reply {model, negativity, label, scores} as a Result, or None if it isn't that shape."""
    if not isinstance(data, dict):
        return None
    negativity = _probability(data.get("negativity"))
    label, scores, model = data.get("label"), data.get("scores"), data.get("model")
    if negativity is None or not isinstance(label, str) or not label or not isinstance(scores, dict) or not scores:
        return None
    clean = {}
    for name, value in scores.items():
        probability = _probability(value)
        if not isinstance(name, str) or probability is None:
            return None
        clean[name] = probability
    if label not in clean:
        return None
    return Result(model=model if isinstance(model, str) else "", negativity=negativity, label=label, scores=clean)


async def analyze(text: str) -> Result | None:
    """How negative `text` sounds, or None if the service couldn't say (see the module docstring)."""
    if not enabled() or not text or not text.strip():
        return None
    body: dict = {"text": text.strip()[:MAX_TEXT]}
    if settings.sentiment_model:
        body["model"] = settings.sentiment_model
    key = settings.sentiment_key.get_secret_value() if settings.sentiment_key else ""
    url = settings.sentiment_url.strip().rstrip("/") + "/analyze"
    try:
        status, data = await post_json(url, body, {"X-Service-Key": key}, TIMEOUT_SECONDS)
    except Exception as exc:  # timeout, network error: the caller marks the analysis failed
        log.warning("Sentiment service call failed: %s", type(exc).__name__)
        return None
    if status != 200:
        log.warning("Sentiment service answered HTTP %s", status)
        return None
    result = to_result(data)
    if result is None:
        log.warning("Sentiment service reply was not the expected shape")
    return result
