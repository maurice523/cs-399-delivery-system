"""Opt-in: call the real sentiment service once (RUN_SENTIMENT_SMOKE=1).

Reads SENTIMENT_URL and SENTIMENT_KEY from the environment or backend/.env.
Every other test runs with sentiment off or a fake service. The first call
after the service has been idle can take about 8s (a Cloud Run cold start).

    RUN_SENTIMENT_SMOKE=1 uv run pytest -q tests/test_sentiment_smoke.py -s
"""

import os
import time

import pytest

from app import sentiment
from app.config import Settings, settings
from tests.sync import run

pytestmark = pytest.mark.skipif(os.environ.get("RUN_SENTIMENT_SMOKE") != "1",
                                reason="set RUN_SENTIMENT_SMOKE=1 to call the real sentiment service")


def test_the_real_service_scores_an_angry_ticket_above_a_calm_note(monkeypatch):
    real = Settings()
    if not real.sentiment_url or not real.sentiment_key:
        pytest.fail("RUN_SENTIMENT_SMOKE=1 needs SENTIMENT_URL and SENTIMENT_KEY (environment or backend/.env)")
    monkeypatch.setattr(settings, "sentiment_url", real.sentiment_url)
    monkeypatch.setattr(settings, "sentiment_key", real.sentiment_key)
    monkeypatch.setattr(settings, "sentiment_model", real.sentiment_model)

    started = time.monotonic()
    angry = run(sentiment.analyze("Third time asking, where is my order?? This is unacceptable."))
    first = time.monotonic() - started
    started = time.monotonic()
    calm = run(sentiment.analyze("Left the parcel with the neighbour at number 12, as agreed."))
    second = time.monotonic() - started
    print(f"\nangry: {angry.label} {angry.negativity:.2f} in {first:.2f}s;"
          f" calm: {calm.label} {calm.negativity:.2f} in {second:.2f}s (model {angry.model})")

    assert angry is not None and calm is not None
    assert angry.label == "negative" and angry.negativity > 0.7
    assert calm.negativity < angry.negativity and calm.label != "negative"
    assert set(angry.scores) == {"negative", "neutral", "positive"}
