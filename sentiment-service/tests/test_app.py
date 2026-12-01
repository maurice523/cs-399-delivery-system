"""API tests with stand-in models, so they run without the model files."""

import pytest
from fastapi.testclient import TestClient

from sentiment_service import app as app_module
from sentiment_service.models import Result

KEY = "test-key"


class FakeModel:
    def __init__(self, name):
        self.name = name
        self.seen = []

    def analyze(self, text):
        self.seen.append(text)
        return Result(model=self.name, negativity=0.25, label="neutral", scores={"negative": 0.25, "neutral": 0.75})


@pytest.fixture
def fakes(monkeypatch):
    models = {}

    def fake_load(names, models_dir, threads):
        models.update({n: FakeModel(n) for n in names})
        return models

    monkeypatch.setattr(app_module, "load_models", fake_load)
    monkeypatch.setenv("SERVICE_KEY", KEY)
    monkeypatch.setenv("MODELS", "cardiff,emotion")
    monkeypatch.delenv("DEFAULT_MODEL", raising=False)
    return models


@pytest.fixture
def client(fakes):
    with TestClient(app_module.app) as c:
        yield c


def post(client, body, key=KEY):
    headers = {} if key is None else {"X-Service-Key": key}
    return client.post("/analyze", json=body, headers=headers)


def test_health(client):
    assert client.get("/health").json() == "ok"


def test_analyze_returns_the_model_result(client):
    r = post(client, {"text": "where is my order", "model": "emotion"})
    assert r.status_code == 200
    assert r.json() == {"model": "emotion", "negativity": 0.25, "label": "neutral", "scores": {"negative": 0.25, "neutral": 0.75}}


def test_default_model_is_the_first_listed(client, fakes):
    assert post(client, {"text": "hello"}).json()["model"] == "cardiff"
    assert fakes["cardiff"].seen == ["hello"]


def test_default_model_can_be_set(fakes, monkeypatch):
    monkeypatch.setenv("DEFAULT_MODEL", "emotion")
    with TestClient(app_module.app) as c:
        assert post(c, {"text": "hello"}).json()["model"] == "emotion"


def test_text_is_trimmed(client, fakes):
    post(client, {"text": "  late again  "})
    assert fakes["cardiff"].seen == ["late again"]


@pytest.mark.parametrize("key", [None, "", "wrong-key"])
def test_missing_or_wrong_key_is_rejected(client, key):
    assert post(client, {"text": "hi"}, key=key).status_code == 401


def test_unknown_model_is_rejected(client):
    r = post(client, {"text": "hi", "model": "sst2"})
    assert r.status_code == 422
    assert "not loaded" in r.json()["detail"]


@pytest.mark.parametrize("text", ["", "   \n ", "x" * (app_module.MAX_TEXT_CHARS + 1)])
def test_empty_or_overlong_text_is_rejected(client, text):
    assert post(client, {"text": text}).status_code == 422


def test_service_refuses_to_start_without_a_key(fakes, monkeypatch):
    monkeypatch.delenv("SERVICE_KEY")
    with pytest.raises(RuntimeError, match="SERVICE_KEY"):
        with TestClient(app_module.app):
            pass


def test_default_model_must_be_loaded(fakes, monkeypatch):
    monkeypatch.setenv("DEFAULT_MODEL", "sst2")
    with pytest.raises(RuntimeError, match="DEFAULT_MODEL"):
        with TestClient(app_module.app):
            pass
