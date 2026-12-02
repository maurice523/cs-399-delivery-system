"""Customer-service tickets (POST /api/tickets): roles, opening a case or joining the
order's open one, two tickets at once, the most negative ticket counting for the
case, and the ticket's sentiment (scored after the ticket is saved)."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import repo as real_repo
from app.auth import User
from app.exceptions import tickets as ticket_module
from tests.conftest import TEST_PASSWORD
from tests.helpers import DEMO_TRACKING
from tests.sync import repo, run, services, sync_db


def log_in(client, email):
    assert client.post("/api/auth/login", json={"email": email, "password": TEST_PASSWORD}).status_code == 200
    return client


@pytest.fixture
def lena(db, make_client):
    return log_in(make_client(db), "lena@demo.test")


@pytest.fixture
def dana(db, make_client):
    return log_in(make_client(db), "dana@demo.test")


def free_order(db) -> dict:
    """A live demo order with no case at all."""
    marks = ", ".join("?" * len(DEMO_TRACKING))
    return sync_db(db).first(
        f"SELECT * FROM orders o WHERE tracking_number IN ({marks})"
        " AND NOT EXISTS (SELECT 1 FROM exceptions e WHERE e.order_id = o.id) ORDER BY id LIMIT 1",
        DEMO_TRACKING,
    )


def failed_case(db) -> dict:
    delivery = services.start_delivery(db, 1)[0]
    services.report_result(db, 1, delivery["id"], False, reason_code="nobody_home")
    return repo.open_case_for_order(db, delivery["order_id"])


def tracking_of(db, order_id) -> str:
    return repo.get_order(db, order_id)["tracking_number"]


def post_ticket(client, tracking, category="delay", text="Where is my parcel?"):
    return client.post("/api/tickets", json={"tracking_number": tracking, "category": category, "customer_text": text})


def history(db, case_id):
    return sync_db(db).all("SELECT * FROM exception_actions WHERE exception_id = ? ORDER BY id", (case_id,))


def factor(case, key):
    return next(f for f in case["factors"] if f["key"] == key)


# --- Who may log a ticket ------------------------------------------------------------------------


@pytest.mark.parametrize("email,status", [
    ("lena@demo.test", 201),  # customer service
    ("jamal@demo.test", 201),  # manager
    ("dana@demo.test", 403),  # dispatchers work cases; the plan gives tickets to CS and managers
    ("driver1@demo.test", 403),
])
def test_who_may_log_a_ticket(db, make_client, email, status):
    order = free_order(db)
    response = post_ticket(log_in(make_client(db), email), order["tracking_number"])
    assert response.status_code == status, response.text
    assert bool(sync_db(db).all("SELECT 1 FROM tickets WHERE order_id = ?", (order["id"],))) == (status == 201)


def test_a_ticket_needs_a_login(db, make_client):
    assert post_ticket(make_client(db), free_order(db)["tracking_number"]).status_code == 401


def test_an_unknown_tracking_number_is_404(lena):
    response = post_ticket(lena, "TRK-NOPE99")
    assert response.status_code == 404 and "TRK-NOPE99" in response.json()["detail"]


@pytest.mark.parametrize("body", [
    {"category": "refused"},  # not a ticket category
    {"customer_text": "   "},
    {"customer_text": "x" * 2001},
    {"tracking_number": ""},
    {"extra": 1},
])
def test_a_malformed_ticket_is_422(lena, db, body):
    good = {"tracking_number": free_order(db)["tracking_number"], "category": "delay", "customer_text": "Late"}
    assert lena.post("/api/tickets", json={**good, **body}).status_code == 422


def test_the_tracking_number_is_case_insensitive(lena, db):
    order = free_order(db)
    assert post_ticket(lena, f"  {order['tracking_number'].lower()} ").status_code == 201


# --- Opening a case, or joining the open one ------------------------------------------------------


def test_a_ticket_on_an_order_without_a_case_opens_one(lena, db):
    order = free_order(db)
    response = post_ticket(lena, order["tracking_number"], "damaged", "The box arrived crushed.")
    body = response.json()
    case, ticket = body["case"], body["ticket"]
    me = sync_db(db).first("SELECT id, name FROM staff WHERE email = 'lena@demo.test'")
    assert body["opened_case"] is True
    assert (case["order_id"], case["type"], case["status"], case["detected_by"], case["version"]) == (
        order["id"], "damaged", "open", "customer_ticket", 1)
    assert (ticket["exception_id"], ticket["category"], ticket["customer_text"], ticket["staff"]) == (
        case["id"], "damaged", "The box arrived crushed.", me)
    assert [(a["action_type"], a["staff_id"]) for a in history(db, case["id"])] == [("opened", None), ("ticket_added", me["id"])]
    entry = next(e for e in case["timeline"] if e["source"] == "ticket")
    assert (entry["note"], entry["actor"]["name"], entry["sentiment"]["status"]) == (
        "The box arrived crushed.", me["name"], "none")
    assert not any(e["kind"] == "ticket_added" for e in case["timeline"])  # shown as the ticket itself
    assert case["permissions"]["can_assign"] is False  # the reply is the CS person's own case page


def test_a_ticket_joins_the_open_case(lena, dana, db):
    case = failed_case(db)
    body = post_ticket(lena, tracking_of(db, case["order_id"]), "damaged", "Nobody even knocked!").json()
    assert body["opened_case"] is False
    assert (body["case"]["id"], body["case"]["type"], body["case"]["version"]) == (case["id"], "failed_attempt", 2)
    assert sync_db(db).first("SELECT COUNT(*) AS n FROM exceptions WHERE order_id = ?", (case["order_id"],))["n"] == 1
    assert history(db, case["id"])[-1]["action_type"] == "ticket_added"
    # Someone who loaded the case before the ticket gets the 409, naming who changed it.
    stale = dana.post(f"/api/exceptions/{case['id']}/actions",
                      json={"action_type": "called_customer", "note": "x", "version": 1})
    assert stale.status_code == 409 and stale.json()["detail"].startswith("Lena")


def test_a_delay_case_takes_the_tickets_more_specific_type(lena, db):
    case = sync_db(db).first("SELECT * FROM exceptions WHERE type = 'delay' AND status != 'resolved' LIMIT 1")
    body = post_ticket(lena, tracking_of(db, case["order_id"]), "damaged", "It came crushed").json()
    assert body["case"]["type"] == "damaged" and body["case"]["version"] == case["version"] + 1
    lines = history(db, case["id"])[-2:]
    assert [(a["action_type"], a["staff_id"] is None) for a in lines] == [("type_changed", True), ("ticket_added", False)]


def test_a_ticket_after_the_case_was_resolved_opens_a_new_one(lena, db):
    resolved = sync_db(db).first(
        "SELECT e.* FROM exceptions e WHERE e.status = 'resolved'"
        " AND NOT EXISTS (SELECT 1 FROM exceptions o WHERE o.order_id = e.order_id AND o.status != 'resolved') LIMIT 1")
    body = post_ticket(lena, tracking_of(db, resolved["order_id"]), "other", "Never got my refund").json()
    assert body["opened_case"] is True and body["case"]["id"] != resolved["id"]
    assert resolved["id"] in [c["id"] for c in body["case"]["other_cases"]]


def lena_user(db) -> User:
    return User(**sync_db(db).first("SELECT id, name, email, role FROM staff WHERE email = 'lena@demo.test'"))


@pytest.mark.parametrize("attempt", range(3))
def test_two_tickets_at_once_give_one_case(db, attempt):
    order, person = free_order(db), lena_user(db)
    barrier = threading.Barrier(2)

    def log(text):
        barrier.wait()
        return run(ticket_module.log_ticket(db, person, order["tracking_number"], "delay", text, "2026-12-01T12:00:00Z"))

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(log, ["First call", "Second call"]))
    cases = sync_db(db).all("SELECT * FROM exceptions WHERE order_id = ?", (order["id"],))
    assert len(cases) == 1
    assert {r[0] for r in results} == {cases[0]["id"]} and sorted(r[2] for r in results) == [False, True]
    assert sync_db(db).first("SELECT COUNT(*) AS n FROM tickets WHERE exception_id = ?", (cases[0]["id"],))["n"] == 2


def test_a_stale_read_retries_and_joins_the_case(db, monkeypatch):
    """Forced: the first read misses the case another ticket just opened; the guard
    rolls our batch back, the second read finds the case, and the ticket joins it."""
    order, person = free_order(db), lena_user(db)
    run(ticket_module.log_ticket(db, person, order["tracking_number"], "delay", "First", "2026-12-01T12:00:00Z"))
    real, reads = real_repo.open_case_for_order, []

    async def first_read_misses(database, order_id):
        reads.append(order_id)
        return None if len(reads) == 1 else await real(database, order_id)

    monkeypatch.setattr(real_repo, "open_case_for_order", first_read_misses)
    case_id, _, opened = run(ticket_module.log_ticket(db, person, order["tracking_number"], "damaged", "Second",
                                                      "2026-12-01T12:01:00Z"))
    assert (len(reads), opened) == (2, False)
    assert sync_db(db).first("SELECT COUNT(*) AS n FROM tickets WHERE exception_id = ?", (case_id,))["n"] == 2


# --- Sentiment --------------------------------------------------------------------------------------


def test_an_angry_ticket_raises_the_score(fake_sentiment, lena, db):
    case = failed_case(db)
    before = lena.get(f"/api/exceptions/{case['id']}").json()
    fake_sentiment.negativity["Third time asking, this is unacceptable!!"] = 0.91
    body = post_ticket(lena, tracking_of(db, case["order_id"]), "failed_attempt",
                       "Third time asking, this is unacceptable!!").json()
    cs = factor(body["case"], "cs_sentiment")
    assert (cs["label"], cs["points"], cs["status"], cs["text"]) == (
        "Customer: negative 91%", 9, "analyzed", "Third time asking, this is unacceptable!!")
    assert set(cs["scores"]) == {"negative", "neutral", "positive"}
    assert factor(before, "cs_sentiment")["points"] == 0
    assert body["case"]["score"] == sum(f["points"] for f in body["case"]["factors"])
    assert body["ticket"]["sentiment"] == {"status": "analyzed", "negativity": 0.91, "label": "negative",
                                           "scores": cs["scores"], "points": 9}
    assert body["case"]["version"] == 2  # the ticket bumped it; the sentiment didn't


def test_the_most_negative_ticket_counts(fake_sentiment, lena, db):
    tracking = free_order(db)["tracking_number"]
    fake_sentiment.negativity.update({"Fairly annoyed": 0.6, "Thanks, all fine now": 0.02, "FURIOUS": 0.95})

    def customer(text):
        return factor(post_ticket(lena, tracking, "delay", text).json()["case"], "cs_sentiment")

    assert (customer("Fairly annoyed")["text"], customer("Fairly annoyed")["points"]) == ("Fairly annoyed", 6)
    calmer = customer("Thanks, all fine now")
    assert (calmer["text"], calmer["points"]) == ("Fairly annoyed", 6)  # a calmer later ticket doesn't lower it
    angrier = customer("FURIOUS")
    assert (angrier["text"], angrier["points"]) == ("FURIOUS", 10)
    fake_sentiment.behaviour = "timeout"
    after_failure = post_ticket(lena, tracking, "delay", "Hello?").json()
    assert factor(after_failure["case"], "cs_sentiment")["text"] == "FURIOUS"  # a failed one doesn't wipe it
    assert after_failure["ticket"]["sentiment"]["status"] == "failed"
    assert after_failure["case"]["sentiment"]["tickets"] == {"analyzed": 4, "failed": 1, "none": 0}
    assert after_failure["case"]["permissions"]["can_analyze"] is True


def test_the_case_keeps_the_most_negative_whatever_order_they_finish_in(fake_sentiment, db):
    """Scored out of order (the angrier ticket finishes first): the case still holds it."""
    from app.exceptions import analysis

    person, order = lena_user(db), free_order(db)
    log = ticket_module.log_ticket
    case_id, angry, _ = run(log(db, person, order["tracking_number"], "delay", "Angry", "2026-12-01T12:00:00Z"))
    _, calm, _ = run(log(db, person, order["tracking_number"], "delay", "Calm", "2026-12-01T12:01:00Z"))
    fake_sentiment.negativity.update({"Angry": 0.8, "Calm": 0.1})
    run(analysis.score_ticket(db, angry))
    run(analysis.score_ticket(db, calm))
    case = repo.get_case_row(db, case_id)
    assert (case["cs_text"], case["cs_sentiment"], case["cs_sentiment_status"]) == ("Angry", 0.8, "analyzed")


def test_a_failed_ticket_is_saved_and_can_be_analyzed_again(fake_sentiment, lena, db):
    fake_sentiment.behaviour = "error"
    body = post_ticket(lena, free_order(db)["tracking_number"], "delay", "Where is it").json()
    case = body["case"]
    assert body["ticket"]["sentiment"]["status"] == "failed"
    assert (case["sentiment"]["customer"], factor(case, "cs_sentiment")["label"]) == ("failed", "Customer: not analyzed")
    fake_sentiment.behaviour = None
    fake_sentiment.negativity["Where is it"] = 0.5
    retried = lena.post(f"/api/exceptions/{case['id']}/analyze").json()
    assert (retried["sentiment"]["customer"], factor(retried, "cs_sentiment")["points"]) == ("analyzed", 5)
    assert retried["version"] == case["version"]
    entry = next(e for e in retried["timeline"] if e["source"] == "ticket")
    assert entry["sentiment"]["status"] == "analyzed" and entry["sentiment"]["points"] == 5


def test_with_sentiment_off_tickets_still_work(lena, db):
    body = post_ticket(lena, free_order(db)["tracking_number"], "wrong_address", "Wrong street").json()
    case = body["case"]
    assert body["ticket"]["sentiment"] == {"status": "none", "negativity": None, "label": None, "scores": None,
                                           "points": 0}
    cs = factor(case, "cs_sentiment")
    assert (cs["label"], cs["points"], cs["status"], cs["text"]) == ("Customer: not analyzed", 0, "none", "Wrong street")
    assert case["sentiment"] == {"enabled": False, "driver": None, "customer": "none",
                                 "tickets": {"analyzed": 0, "failed": 0, "none": 1}}
    assert case["permissions"]["can_analyze"] is False
