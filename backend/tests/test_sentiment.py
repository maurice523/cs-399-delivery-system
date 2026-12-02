"""Sentiment (step 4): the client for the sentiment service, the negativity -> points
curve and chip labels, scoring the driver's words after the report is saved, the
stale-result guard, and "Analyze again". No real model calls: the service is a
fake (conftest.fake_sentiment), or httpx's MockTransport for the HTTP path."""

import asyncio
import functools
import json
import logging

import httpx
import pytest

from app import config, sentiment
from app.exceptions import analysis, priority
from tests.conftest import TEST_PASSWORD
from tests.sync import repo, run, services, sync_db

KEY = "test-service-key"


def log_in(client, email):
    assert client.post("/api/auth/login", json={"email": email, "password": TEST_PASSWORD}).status_code == 200
    return client


def report_not_delivered(client, text, reason_code="damaged"):
    """Driver 1 starts their run and reports the first order Not delivered with `text`."""
    log_in(client, "driver1@demo.test")
    delivery = client.post("/api/me/start-delivery").json()["out_for_delivery"][0]
    response = client.post(f"/api/deliveries/{delivery['delivery_id']}/result",
                           json={"success": False, "reason_code": reason_code, "reason": text})
    assert response.status_code == 200, response.text
    return repo.open_case_for_order(client.app_state_db, delivery["id"])


@pytest.fixture
def driver_client(db, make_client):
    client = make_client(db)
    client.app_state_db = db
    return client


def staff_client(make_client, db, email):
    return log_in(make_client(db), email)


# --- The client -------------------------------------------------------------------------------


def test_a_good_reply_becomes_a_result():
    reply = {"model": "cardiff", "negativity": 0.91, "label": "negative",
             "scores": {"negative": 0.91, "neutral": 0.08, "positive": 0.01}}
    assert sentiment.to_result(reply) == sentiment.Result("cardiff", 0.91, "negative", reply["scores"])


@pytest.mark.parametrize("reply", [
    None,
    "negative",
    [],
    {},
    {"negativity": 0.9, "label": "negative"},  # no scores
    {"negativity": 1.2, "label": "negative", "scores": {"negative": 1.0}},  # out of range
    {"negativity": "0.9", "label": "negative", "scores": {"negative": 0.9}},  # a string
    {"negativity": True, "label": "negative", "scores": {"negative": 0.9}},
    {"negativity": float("nan"), "label": "negative", "scores": {"negative": 0.9}},
    {"negativity": 0.9, "label": "", "scores": {"negative": 0.9}},
    {"negativity": 0.9, "label": "angry", "scores": {"negative": 0.9}},  # top label not among the scores
    {"negativity": 0.9, "label": "negative", "scores": {"negative": "high"}},
    {"negativity": 0.9, "label": "negative", "scores": {}},
])
def test_a_malformed_reply_is_not_a_result(reply):
    assert sentiment.to_result(reply) is None


def test_analyze_posts_the_text_with_the_key(fake_sentiment, monkeypatch):
    fake_sentiment.negativity["Where is my order??"] = 0.92
    result = run(sentiment.analyze("  Where is my order??  "))
    assert (result.negativity, result.label) == (0.92, "negative")
    url, body, headers = fake_sentiment.calls[0]
    assert url == "https://sentiment.test/analyze"
    assert body == {"text": "Where is my order??"}  # no model named: the service's default (cardiff)
    assert headers == {"X-Service-Key": KEY}

    monkeypatch.setattr(config.settings, "sentiment_model", "cardiff")
    run(sentiment.analyze("x" * 5000))
    assert fake_sentiment.calls[1][1] == {"text": "x" * sentiment.MAX_TEXT, "model": "cardiff"}


@pytest.mark.parametrize("behaviour", ["timeout", "error", "malformed"])
def test_a_failed_call_is_none_and_never_logs_the_key(fake_sentiment, behaviour, caplog):
    fake_sentiment.behaviour = behaviour
    with caplog.at_level(logging.WARNING):
        assert run(sentiment.analyze("Third time asking")) is None
    assert caplog.records and KEY not in caplog.text and "Third time asking" not in caplog.text


def test_unset_url_means_off_and_nothing_is_called(fake_sentiment, monkeypatch):
    monkeypatch.setattr(config.settings, "sentiment_url", None)
    assert not sentiment.enabled()
    assert run(sentiment.analyze("anything")) is None
    monkeypatch.setattr(config.settings, "sentiment_url", "   ")
    assert not sentiment.enabled()
    assert fake_sentiment.calls == []


def test_the_key_is_kept_secret_in_settings(fake_sentiment):
    assert KEY not in repr(config.settings) and KEY not in str(config.settings.model_dump())


def mock_httpx(monkeypatch, handler):
    monkeypatch.setattr(httpx, "AsyncClient", functools.partial(httpx.AsyncClient, transport=httpx.MockTransport(handler)))


def test_post_json_uses_httpx_outside_the_worker(monkeypatch):
    seen = {}

    def handler(request):
        seen.update(url=str(request.url), key=request.headers["x-service-key"], body=json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    mock_httpx(monkeypatch, handler)
    status, data = run(sentiment.post_json("https://s.test/analyze", {"text": "hi"}, {"X-Service-Key": "k"}, 5))
    assert (status, data) == (200, {"ok": True})
    assert seen == {"url": "https://s.test/analyze", "key": "k", "body": {"text": "hi"}}


def test_post_json_reports_a_reply_that_isnt_json(monkeypatch):
    mock_httpx(monkeypatch, lambda request: httpx.Response(502, text="<html>Bad gateway</html>"))
    assert run(sentiment.post_json("https://s.test/analyze", {}, {}, 5)) == (502, None)


def test_post_json_gives_up_at_the_timeout(monkeypatch):
    async def slow(request):
        await asyncio.sleep(2)
        return httpx.Response(200, json={})

    mock_httpx(monkeypatch, slow)
    with pytest.raises(asyncio.TimeoutError):
        run(sentiment.post_json("https://s.test/analyze", {}, {}, 0.05))


def test_post_json_uses_the_platform_fetch_in_the_worker(monkeypatch):
    calls = []

    async def worker_fetch(url, body, headers, timeout):
        calls.append(timeout)
        return 200, {"ok": True}

    monkeypatch.setattr(config, "IN_WORKER", True)
    monkeypatch.setattr(sentiment, "_post_in_worker", worker_fetch)
    assert run(sentiment.post_json("https://s.test/analyze", {}, {}, 15)) == (200, {"ok": True})
    assert calls == [15]


def test_the_timeout_leaves_room_for_a_cold_start():
    assert sentiment.TIMEOUT_SECONDS == 15  # a cold start measured about 8s


# --- Points and chips -------------------------------------------------------------------------


@pytest.mark.parametrize("negativity,points", [
    (None, 0), (0.0, 0), (0.04, 0), (0.05, 1), (0.449, 4), (0.45, 5), (0.91, 9), (0.95, 10), (1.0, 10), (1.5, 10),
])
def test_negativity_to_points(negativity, points):
    assert priority.sentiment_points(negativity) == points


def case_with(prefix, text, status, negativity=None, label=None, scores=None):
    return {f"{prefix}_text": text, f"{prefix}_sentiment_status": status, f"{prefix}_sentiment": negativity,
            f"{prefix}_sentiment_label": label, f"{prefix}_sentiment_scores": json.dumps(scores) if scores else None}


def test_the_chip_shows_the_top_label_its_share_and_the_points():
    scores = {"negative": 0.91, "neutral": 0.08, "positive": 0.01}
    factor = priority.sentiment_factor(case_with("cs", "Third time asking!!", "analyzed", 0.91, "negative", scores), "cs")
    assert (factor["label"], factor["points"], factor["max"], factor["status"]) == (
        "Customer: negative 91%", 9, 10, "analyzed")
    assert factor["text"] == "Third time asking!!" and factor["scores"] == scores

    calm = {"negative": 0.05, "neutral": 0.85, "positive": 0.10}
    factor = priority.sentiment_factor(case_with("driver", "Left a card", "analyzed", 0.05, "neutral", calm), "driver")
    assert (factor["label"], factor["points"]) == ("Driver: neutral 85%", 1)


@pytest.mark.parametrize("status,detail", [("failed", "didn't answer"), ("none", "Not analyzed yet")])
def test_words_not_analyzed_count_zero_and_say_so(status, detail):
    factor = priority.sentiment_factor(case_with("driver", "Box soaked", status), "driver")
    assert (factor["label"], factor["points"], factor["status"], factor["text"]) == (
        "Driver: not analyzed", 0, status, "Box soaked")
    assert detail in factor["detail"]


def test_no_words_no_status():
    factor = priority.sentiment_factor(case_with("cs", None, "none"), "cs")
    assert (factor["label"], factor["points"], factor["status"]) == ("No customer ticket", 0, None)


# --- The driver's words -------------------------------------------------------------------------


def test_the_driver_text_is_scored_after_the_report(fake_sentiment, driver_client, db, make_client):
    fake_sentiment.negativity["Box is soaked and crushed, customer furious"] = 0.8
    case = report_not_delivered(driver_client, "Box is soaked and crushed, customer furious")
    assert (case["driver_sentiment_status"], case["driver_sentiment"], case["driver_sentiment_label"]) == (
        "analyzed", 0.8, "negative")
    assert case["version"] == 1  # filling sentiment doesn't bump the version
    body = staff_client(make_client, db, "dana@demo.test").get(f"/api/exceptions/{case['id']}").json()
    driver = next(f for f in body["factors"] if f["key"] == "driver_sentiment")
    assert (driver["label"], driver["points"], driver["status"]) == ("Driver: negative 80%", 8, "analyzed")
    assert body["sentiment"]["driver"] == "analyzed" and body["permissions"]["can_analyze"] is False


@pytest.mark.parametrize("behaviour", ["timeout", "error", "malformed"])
def test_a_model_failure_never_fails_the_report(fake_sentiment, driver_client, behaviour):
    fake_sentiment.behaviour = behaviour
    case = report_not_delivered(driver_client, "Nobody answered")
    assert (case["status"], case["driver_text"], case["driver_sentiment_status"]) == ("open", "Nobody answered", "failed")
    assert case["driver_sentiment"] is None and case["version"] == 1


def test_with_sentiment_off_the_report_works_and_stays_none(driver_client):
    case = report_not_delivered(driver_client, "Gate locked")
    assert (case["driver_text"], case["driver_sentiment_status"]) == ("Gate locked", "none")


def test_a_report_without_words_calls_nothing(fake_sentiment, driver_client):
    log_in(driver_client, "driver1@demo.test")
    delivery = driver_client.post("/api/me/start-delivery").json()["out_for_delivery"][0]
    driver_client.post(f"/api/deliveries/{delivery['delivery_id']}/result",
                       json={"success": False, "reason_code": "nobody_home"})
    assert fake_sentiment.calls == []


def failed_case(db, text):
    delivery = services.start_delivery(db, 1)[0]
    services.report_result(db, 1, delivery["id"], False, reason=text, reason_code="damaged")
    return repo.open_case_for_order(db, delivery["order_id"])


def newer_words(case_id, text):
    """What a newer driver report does to the case: new words, sentiment reset."""
    return repo.update_case(case_id, "2026-01-01T00:00:00Z", driver_text=text, driver_sentiment=None,
                            driver_sentiment_label=None, driver_sentiment_scores=None, driver_sentiment_status="none")


def replace_driver_text(db, case_id, text):
    sync_db(db).batch([newer_words(case_id, text)])


def test_a_stale_result_doesnt_overwrite_newer_words(fake_sentiment, db):
    """The newer report lands while the older words are with the model: their result is dropped."""
    case = failed_case(db, "Old words")
    fake_sentiment.negativity["Old words"] = 0.9

    real = fake_sentiment.post_json

    async def newer_report_meanwhile(url, body, headers, timeout):
        await db.batch([newer_words(case["id"], "Newer words")])
        return await real(url, body, headers, timeout)

    import app.sentiment as module

    module.post_json = newer_report_meanwhile  # fake_sentiment's monkeypatch restores it
    assert run(analysis.score_driver_text(db, case["id"], "Old words")) == "analyzed"
    after = repo.get_case_row(db, case["id"])
    assert (after["driver_text"], after["driver_sentiment_status"], after["driver_sentiment"]) == (
        "Newer words", "none", None)


def test_a_stale_failure_doesnt_mark_newer_words_failed(fake_sentiment, db):
    case = failed_case(db, "Old words")
    replace_driver_text(db, case["id"], "Newer words")
    fake_sentiment.behaviour = "timeout"
    run(analysis.score_driver_text(db, case["id"], "Old words"))
    assert repo.get_case_row(db, case["id"])["driver_sentiment_status"] == "none"


def test_a_failure_doesnt_undo_a_success_for_the_same_words(fake_sentiment, db):
    case = failed_case(db, "Same words")
    run(analysis.score_driver_text(db, case["id"], "Same words"))
    fake_sentiment.behaviour = "error"
    run(analysis.score_driver_text(db, case["id"], "Same words"))
    assert repo.get_case_row(db, case["id"])["driver_sentiment_status"] == "analyzed"


# --- Analyze again ------------------------------------------------------------------------------


def analyze(client, case_id):
    return client.post(f"/api/exceptions/{case_id}/analyze")


def test_analyze_again_retries_a_failed_analysis(fake_sentiment, db, make_client):
    fake_sentiment.behaviour = "timeout"
    case = failed_case(db, "Customer screaming at me")
    run(analysis.score_driver_text(db, case["id"], "Customer screaming at me"))
    dana = staff_client(make_client, db, "dana@demo.test")
    before = dana.get(f"/api/exceptions/{case['id']}").json()
    assert (before["sentiment"]["driver"], before["permissions"]["can_analyze"]) == ("failed", True)
    driver = next(f for f in before["factors"] if f["key"] == "driver_sentiment")
    assert (driver["label"], driver["status"]) == ("Driver: not analyzed", "failed")

    fake_sentiment.behaviour = None
    fake_sentiment.negativity["Customer screaming at me"] = 0.7
    response = analyze(dana, case["id"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["sentiment"]["driver"], body["permissions"]["can_analyze"], body["version"]) == (
        "analyzed", False, before["version"])
    assert body["score"] == before["score"] + 7


def test_analyze_again_can_fail_again_without_an_error(fake_sentiment, db, make_client):
    fake_sentiment.behaviour = "error"
    case = failed_case(db, "Words")
    response = analyze(staff_client(make_client, db, "lena@demo.test"), case["id"])  # customer service may retry
    assert response.status_code == 200
    assert response.json()["sentiment"]["driver"] == "failed"


def test_analyze_with_nothing_to_do_changes_nothing(fake_sentiment, db, make_client):
    case = failed_case(db, None)
    response = analyze(staff_client(make_client, db, "dana@demo.test"), case["id"])
    assert response.status_code == 200 and fake_sentiment.calls == []


def test_analyze_with_sentiment_off_is_503(db, make_client):
    case = failed_case(db, "Words")
    dana = staff_client(make_client, db, "dana@demo.test")
    assert dana.get(f"/api/exceptions/{case['id']}").json()["permissions"]["can_analyze"] is False
    response = analyze(dana, case["id"])
    assert response.status_code == 503 and response.json()["code"] == "sentiment_off"


def test_analyze_roles_and_unknown_case(fake_sentiment, db, make_client):
    case = failed_case(db, "Words")
    assert analyze(make_client(db), case["id"]).status_code == 401
    assert analyze(staff_client(make_client, db, "driver2@demo.test"), case["id"]).status_code == 403
    assert analyze(staff_client(make_client, db, "jamal@demo.test"), 999999).status_code == 404
