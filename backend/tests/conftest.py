import pytest

from tests.sync import repo, sync_db
from app import seed_history
from app.auth import local
from app.db import Database
from tests.sync import seed_module

TEST_PASSWORD = "test-password"


@pytest.fixture(autouse=True)
def fast_bcrypt(monkeypatch):
    monkeypatch.setattr(local, "BCRYPT_ROUNDS", 4)


@pytest.fixture(autouse=True)
def sentiment_off(monkeypatch):
    """Sentiment is off in tests, even when backend/.env points at the real service.
    Tests that need it turn it on with a fake backend (tests/test_sentiment.py)."""
    from app.config import settings

    monkeypatch.setattr(settings, "sentiment_url", None)
    monkeypatch.setattr(settings, "sentiment_key", None)
    monkeypatch.setattr(settings, "sentiment_model", None)


@pytest.fixture
def empty_db(tmp_path) -> Database:
    db = Database(tmp_path / "test.db")
    db.migrate()
    return db


@pytest.fixture
def people_db(empty_db) -> Database:
    """Jamal and four free drivers; no customers, carriers, routes or orders."""
    password_hash = local.hash_password(TEST_PASSWORD)
    stmts = [repo.insert_manager("Jamal", "jamal@demo.test", "+1 555-0000", password_hash)]
    for n in range(1, 5):
        stmts.append(
            repo.insert_driver(f"Driver {n}", f"driver{n}@demo.test", "+1 555-0000", "Van", f"PLATE{n}", 3, password_hash)
        )
    sync_db(empty_db).batch(stmts)
    return empty_db


@pytest.fixture
def fleet_db(people_db) -> Database:
    """Jamal and four free drivers, and the customers, carriers and routes (so an order
    in a served city gets its route); no orders yet."""
    sync_db(people_db).batch(seed_history.insert_stmts(seed_history.reference_rows()))
    return people_db


@pytest.fixture
def db(empty_db) -> Database:
    seed_module.seed(empty_db, TEST_PASSWORD)
    return empty_db


@pytest.fixture
def make_client(monkeypatch):
    """Build an API client on a given database; logs in with log_in(client, email)."""
    from fastapi.testclient import TestClient

    from app.db import get_db
    from app.main import app

    clients = []

    def build(database):
        app.dependency_overrides[get_db] = lambda: database
        client = TestClient(app)
        clients.append(client)
        return client

    yield build
    app.dependency_overrides.clear()


class FakeSentimentService:
    """Stands in for the sentiment service: no real model calls in tests.

    `negativity[text]` sets what a text scores (default 0.1); `behaviour` makes
    every call fail: "timeout", "error" (HTTP 500) or "malformed". `calls` records
    (url, body, headers) of each call.
    """

    def __init__(self):
        self.negativity: dict[str, float] = {}
        self.behaviour: str | None = None
        self.calls: list[tuple[str, dict, dict]] = []

    @staticmethod
    def reply(negativity: float) -> dict:
        rest = round(1 - negativity, 6)
        scores = {"negative": negativity, "neutral": round(rest * 0.8, 6), "positive": round(rest * 0.2, 6)}
        return {"model": "cardiff", "negativity": negativity, "label": max(scores, key=scores.get), "scores": scores}

    async def post_json(self, url, body, headers, timeout):
        import asyncio

        self.calls.append((url, body, headers))
        if self.behaviour == "timeout":
            raise asyncio.TimeoutError()
        if self.behaviour == "error":
            return 500, {"detail": "boom"}
        if self.behaviour == "malformed":
            return 200, {"label": "negative"}
        return 200, self.reply(self.negativity.get(body["text"], 0.1))


@pytest.fixture
def fake_sentiment(monkeypatch):
    """Sentiment on, answered by a FakeSentimentService."""
    from pydantic import SecretStr

    from app import sentiment
    from app.config import settings

    service = FakeSentimentService()
    monkeypatch.setattr(settings, "sentiment_url", "https://sentiment.test/")
    monkeypatch.setattr(settings, "sentiment_key", SecretStr("test-service-key"))
    monkeypatch.setattr(sentiment, "post_json", service.post_json)
    return service
