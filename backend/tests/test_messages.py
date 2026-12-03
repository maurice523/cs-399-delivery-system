"""Customer updates (FR-5, exceptions/messages.py): the templates for every type and
status, salutations, the next step and ETA, and the API: draft -> send, the stale
draft (409, nothing written), validation, roles and the timeline."""

from datetime import datetime, timedelta, timezone

import pytest

from app import repo as real_repo
from app.db import to_iso
from app.exceptions import messages
from app.exceptions.constants import OUTCOMES, TYPES
from tests.test_case_workspace import act, failed_case, history, log_in, page, retype, row, staff, user
from tests.sync import repo, run, sync_db

NOW = datetime(2026, 12, 2, 15, 0, tzinfo=timezone.utc)  # Wednesday, 10:00 AM Eastern


def case(case_type="failed_attempt", status="in_progress", **extra) -> dict:
    """A case row as repo.get_case returns it (only what drafting reads)."""
    row = {
        "type": case_type,
        "status": status,
        "outcome": None,
        "waiting_on": None,
        "customer_name": "Joanna Hudson",
        "segment": "occasional",
        "tracking_number": "TRK-NT5BFX",
        "owner_name": "Dana Whitfield",
        "order_status": "under-review",
        "promised_by": to_iso(NOW - timedelta(hours=2)),
        "delivered_at": None,
        "logged_actions": "opened,assigned",
    }
    return {**row, **extra}


def every_state():
    """(case row, expected template key) for every type in every status, and every outcome."""
    for t in TYPES:
        yield case(t, "open", owner_name=None, logged_actions="opened"), f"{t}.open"
        yield case(t, "in_progress"), f"{t}.in_progress"
        for on in ("customer", "carrier"):
            yield case(t, "waiting", waiting_on=on), f"{t}.waiting.{on}"
        for outcome in OUTCOMES:
            yield case(t, "resolved", outcome=outcome, order_status="completed"), f"{t}.resolved.{outcome}"


STATES = list(every_state())


# --- Templates -------------------------------------------------------------------------------------


@pytest.mark.parametrize("row,key", STATES, ids=[k for _, k in STATES])
def test_every_type_and_status_names_the_customer_the_order_and_what_happens_next(row, key):
    draft = messages.compose(row, NOW)
    body, fields = draft["body"], draft["fields"]
    assert draft["template_key"] == key
    assert body.startswith("Hi Joanna, ")
    assert body.count("TRK-NT5BFX") == 1
    assert "{" not in body and "}" not in body  # every blank filled
    assert len(body) <= messages.MAX_LENGTH
    if row["owner_name"]:
        assert body.endswith(" — Dana, RouteWise Distribution") and fields["owner_first_name"] == "Dana"
    else:
        assert body.endswith(" — RouteWise Distribution") and fields["owner_first_name"] is None
    # The next step: computed for open / in progress, the template's own ask while waiting,
    # the outcome once resolved.
    status = row["status"]
    if status in ("open", "in_progress"):
        assert fields["next_step"] and fields["next_step"] in body
    elif status == "waiting":
        asks = messages.ASK_CUSTOMER if row["waiting_on"] == "customer" else messages.ASK_CARRIER
        assert asks[row["type"]] in body and fields["next_step"] is None
    else:
        assert fields["outcome"] == row["outcome"] and fields["next_step"] is None
    assert (fields["tracking_number"], fields["type"], fields["status"]) == ("TRK-NT5BFX", row["type"], status)


def test_the_table_has_a_template_for_every_type_status_and_outcome():
    expected = {key for _, key in STATES} | {f"{t}.delivered" for t in TYPES if t != "damaged"}
    assert set(messages.TEMPLATES) == expected
    assert len(messages.TEMPLATES) == 7 * 4 + 7 * 7 + 6


@pytest.mark.parametrize("outcome,phrase", [
    ("redelivered", "has now been delivered"),
    ("delivered_late", "later than promised"),
    ("address_corrected", "corrected address"),
    ("reshipped", "replacement"),
    ("returned_to_sender", "returned to the sender"),
    ("credited", "credit"),
    ("no_action_needed", "nothing more you need to do"),
])
def test_a_resolved_update_says_how_it_ended(outcome, phrase):
    for t in TYPES:
        body = messages.compose(case(t, "resolved", outcome=outcome), NOW)["body"]
        assert phrase in body, (t, outcome, body)


def test_types_get_their_own_words():
    damaged = messages.compose(case("damaged", "resolved", outcome="reshipped"), NOW)["body"]
    assert "damaged order TRK-NT5BFX" in damaged
    refused = messages.compose(case("refused", "resolved", outcome="returned_to_sender"), NOW)["body"]
    assert refused.startswith("Hi Joanna, as the delivery was refused")
    credited = messages.compose(case("missed_pickup", "resolved", outcome="credited"), NOW)["body"]
    assert "Sorry again for the delay." in credited


# --- Salutations -----------------------------------------------------------------------------------


@pytest.mark.parametrize("name,segment,greeting,kind", [
    ("Joanna Hudson", "occasional", "Hi Joanna,", "person"),
    ("Gregory Wood", "business", "Hi Gregory,", "person"),  # a business customer who is a person
    ("Mr. Chad Brown", "occasional", "Hi Mr. Brown,", "person"),
    ("Heather Vaughn DDS", "business", "Hi Dr. Vaughn,", "person"),
    ("Kevin O'Brien", "occasional", "Hi Kevin,", "person"),
    ("Garden State Hardware", "key_account", "Hello Garden State Hardware team,", "business"),
    ("Metro Dental Lab", "key_account", "Hello Metro Dental Lab team,", "business"),
    ("Riverside Florist", "business", "Hello Riverside Florist team,", "business"),
    ("Shore Surf & Skate", "business", "Hello Shore Surf & Skate team,", "business"),
    ("Allentown Brewing Co.", "business", "Hello Allentown Brewing Co. team,", "business"),
    ("Bayonne Bike Shop", None, "Hello Bayonne Bike Shop team,", "business"),  # a store order: no segment
    ("Test Customer", None, "Hi Test,", "person"),
    (None, None, "Hello,", None),
])
def test_people_and_businesses_are_greeted_differently(name, segment, greeting, kind):
    assert messages.salutation(name, segment) == greeting
    draft = messages.compose(case("delay", customer_name=name, segment=segment), NOW)
    assert draft["body"].startswith(f"{greeting} your order TRK-NT5BFX")
    assert (draft["fields"]["salutation"], draft["fields"]["customer_kind"]) == (greeting, kind)


def test_every_seeded_customer_gets_a_sensible_greeting():
    from app.seed_data import CUSTOMERS

    for customer in CUSTOMERS:
        greeting = messages.salutation(customer["name"], customer["segment"])
        if customer["segment"] == "key_account" or customer["id"] >= 27 and customer["id"] <= 36:
            assert greeting == f"Hello {customer['name']} team,", customer
        else:
            assert greeting.startswith("Hi ") and len(greeting.split()) in (2, 3), customer


# --- Next step and ETA -----------------------------------------------------------------------------


def test_an_order_on_its_way_with_the_deadline_ahead_gives_the_eta():
    promised = datetime(2026, 12, 2, 22, 0, tzinfo=timezone.utc)  # 5:00 PM Eastern today
    draft = messages.compose(case("delay", order_status="out-for-delivery", promised_by=to_iso(promised)), NOW)
    assert "We're working to get it to you by 5:00 PM today" in draft["body"]
    assert draft["fields"]["eta"] == to_iso(promised)

    tomorrow = case("missed_pickup", order_status="pending", promised_by=to_iso(promised + timedelta(days=1)))
    assert "still aim to deliver it by 5:00 PM tomorrow" in messages.compose(tomorrow, NOW)["body"]
    later = case("delay", order_status="assigned", promised_by=to_iso(promised + timedelta(days=2)))
    assert "by 5:00 PM on Friday, Dec 4" in messages.compose(later, NOW)["body"]


def test_no_eta_once_the_deadline_has_passed_or_the_order_is_held():
    past = messages.compose(case("delay", order_status="out-for-delivery"), NOW)
    assert past["fields"]["eta"] is None
    assert "We'll send you a new delivery time as soon as we have it." in past["body"]
    held = case("failed_attempt", order_status="under-review", promised_by=to_iso(NOW + timedelta(hours=3)))
    assert messages.compose(held, NOW)["fields"]["eta"] is None


def test_the_next_step_follows_the_case_history():
    reship = messages.compose(case("damaged", logged_actions="opened,requested_reship"), NOW)
    assert "We've arranged a replacement" in reship["body"]
    assert "We're arranging a replacement" in messages.compose(case("damaged"), NOW)["body"]
    confirmed = messages.compose(case("wrong_address", logged_actions="confirmed_address"), NOW)
    assert "Thanks for confirming your address." in confirmed["body"]
    promised = to_iso(NOW + timedelta(hours=7))
    redelivery = messages.compose(case("failed_attempt", order_status="assigned", promised_by=promised,
                                       logged_actions="opened,scheduled_redelivery"), NOW)
    assert "We've scheduled another delivery and expect to have it with you by 5:00 PM today." in redelivery["body"]
    assert redelivery["fields"]["eta"] == promised
    readdressed = messages.compose(case("wrong_address", order_status="pending",
                                        logged_actions="confirmed_address,scheduled_redelivery"), NOW)
    assert "another delivery to the corrected address and will confirm the time" in readdressed["body"]


def test_goods_that_arrived_get_the_delivered_update_except_damaged_ones():
    arrived = {"order_status": "completed", "delivered_at": to_iso(NOW - timedelta(hours=1))}
    delay = messages.compose(case("delay", **arrived), NOW)
    assert delay["template_key"] == "delay.delivered"
    assert delay["body"] == ("Hi Joanna, your order TRK-NT5BFX has now been delivered. Thanks for bearing with us."
                             " — Dana, RouteWise Distribution")
    assert messages.compose(case("damaged", **arrived), NOW)["template_key"] == "damaged.in_progress"


def test_the_plan_example_reads_as_expected():
    """The plan's example: damaged, in progress, the reship requested."""
    draft = messages.compose(case("damaged", logged_actions="requested_reship"), NOW)
    assert draft["body"] == (
        "Hi Joanna, your order TRK-NT5BFX was damaged on its way to you, and we're sorry. We've arranged a"
        " replacement and will send you its delivery time shortly. — Dana, RouteWise Distribution")


# --- The API -----------------------------------------------------------------------------------------


@pytest.fixture
def fresh(db) -> dict:
    return failed_case(db)


@pytest.fixture
def dana(db, make_client):
    return log_in(make_client(db), "dana@demo.test")


@pytest.fixture
def lena(db, make_client):
    return log_in(make_client(db), "lena@demo.test")


@pytest.fixture
def jamal(db, make_client):
    return log_in(make_client(db), "jamal@demo.test")


def get_draft(client, case_id):
    return client.get(f"/api/exceptions/{case_id}/draft")


def send(client, case_id, body, version):
    return client.post(f"/api/exceptions/{case_id}/messages", json={"body": body, "version": version})


def sent(db, case_id) -> list[dict]:
    return sync_db(db).all("SELECT * FROM customer_messages WHERE exception_id = ? ORDER BY id", (case_id,))


def test_the_draft_is_built_from_the_case_in_the_database(dana, db, fresh):
    full = repo.get_case(db, fresh["id"])
    response = get_draft(dana, fresh["id"])
    assert response.status_code == 200, response.text
    draft = response.json()
    assert (draft["exception_id"], draft["version"], draft["template_key"]) == (fresh["id"], 1, "failed_attempt.open")
    greeting = messages.salutation(full["customer_name"], full["segment"])
    assert draft["body"].startswith(f"{greeting} we tried to deliver your order {full['tracking_number']}")
    assert "Please reply with a day and time that suit you" in draft["body"]  # held after the failed attempt
    assert draft["body"].endswith(" — RouteWise Distribution")  # nobody owns it yet
    assert draft["fields"]["customer_name"] == full["customer_name"]
    assert draft["max_length"] == messages.MAX_LENGTH
    assert row(db, fresh["id"])["version"] == 1  # a draft writes nothing


def test_draft_edit_send(dana, db, fresh):
    draft = get_draft(dana, fresh["id"]).json()
    edited = draft["body"].replace("Please reply", "Just reply") + "  "
    response = send(dana, fresh["id"], edited, draft["version"])
    assert response.status_code == 201, response.text
    body = response.json()
    message, case_page = body["message"], body["case"]
    dana_id = staff(db, "dana@demo.test")["id"]
    assert message["body"] == edited.strip() and message["staff"] == {"id": dana_id, "name": "Dana Whitfield"}
    assert case_page["version"] == 2 and case_page["status"] == "open"  # sending changes nothing else

    rows = sent(db, fresh["id"])
    assert [(m["id"], m["body"], m["staff_id"]) for m in rows] == [(message["id"], edited.strip(), dana_id)]
    last = history(db, fresh["id"])[-1]
    assert (last["action_type"], last["staff_id"], last["note"]) == ("message_sent", dana_id, "Customer update sent")
    assert row(db, fresh["id"])["version"] == 2

    # On the timeline as the message (its history line is folded into it).
    entries = case_page["timeline"]
    entry = entries[-1]
    assert (entry["source"], entry["kind"], entry["note"]) == ("message", "customer_update", edited.strip())
    assert entry["id"] == f"message:{message['id']}" and entry["actor"]["name"] == "Dana Whitfield"
    assert all(e["kind"] != "message_sent" for e in entries)
    assert page(dana, fresh["id"])["timeline"] == entries


def test_a_stale_draft_gets_the_conflict_and_writes_nothing(dana, jamal, db, fresh):
    draft = get_draft(dana, fresh["id"]).json()
    assert act(jamal, fresh["id"], 1, action_type="called_customer", note="Left a voicemail.",
               status="in_progress").status_code == 200
    before = history(db, fresh["id"])
    response = send(dana, fresh["id"], draft["body"], draft["version"])
    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "version_conflict"
    assert body["detail"].startswith("Jamal updated this case")
    assert (body["conflict"]["your_version"], body["conflict"]["current_version"]) == (1, 2)
    assert body["conflict"]["last_action"]["action_type"] == "called_customer"
    assert sent(db, fresh["id"]) == [] and history(db, fresh["id"]) == before
    assert row(db, fresh["id"])["version"] == 2

    # Regenerated: now owned by Jamal, in progress, and sendable.
    again = get_draft(dana, fresh["id"]).json()
    assert again["version"] == 2 and again["template_key"] == "failed_attempt.in_progress"
    assert again["body"].endswith(" — Jamal, RouteWise Distribution")
    assert send(dana, fresh["id"], again["body"], 2).status_code == 201


def test_a_send_racing_past_the_first_check_is_caught_by_the_guard(db, fresh, monkeypatch):
    """Our read saw version 1, but someone wrote version 2 before our batch: the guard rolls it back."""
    old = row(db, fresh["id"])
    from app.exceptions import workspace

    run(workspace.act(db, fresh["id"], user(db, "marcus@demo.test"), "note", "Marcus got there first", None,
                      None, None, 1, NOW))
    real = real_repo.get_case_row
    calls = []

    async def stale_first(database, case_id):
        calls.append(case_id)
        return old if len(calls) == 1 else await real(database, case_id)

    monkeypatch.setattr(real_repo, "get_case_row", stale_first)
    with pytest.raises(workspace.VersionConflict) as caught:
        run(messages.send(db, fresh["id"], user(db, "dana@demo.test"), "Hello", 1, NOW))
    assert caught.value.info["current_version"] == 2
    assert str(caught.value).startswith("Marcus updated this case")
    assert sent(db, fresh["id"]) == []
    assert history(db, fresh["id"])[-1]["note"] == "Marcus got there first"


@pytest.mark.parametrize("body", ["", "   ", "x" * (messages.MAX_LENGTH + 1)])
def test_the_body_must_be_non_empty_and_within_the_limit(dana, db, fresh, body):
    response = send(dana, fresh["id"], body, 1)
    assert response.status_code == 422
    assert sent(db, fresh["id"]) == [] and row(db, fresh["id"])["version"] == 1


def test_the_body_may_be_exactly_the_limit(dana, db, fresh):
    assert send(dana, fresh["id"], "x" * messages.MAX_LENGTH, 1).status_code == 201


def test_malformed_requests_are_422(dana, db, fresh):
    url = f"/api/exceptions/{fresh['id']}/messages"
    assert dana.post(url, json={"body": "Hi"}).status_code == 422  # no version
    assert dana.post(url, json={"body": "Hi", "version": 0}).status_code == 422
    assert dana.post(url, json={"body": "Hi", "version": 1, "channel": "sms"}).status_code == 422
    assert sent(db, fresh["id"]) == []


def test_an_unknown_case_is_404(dana):
    assert get_draft(dana, 999999).status_code == 404
    assert send(dana, 999999, "Hello", 1).status_code == 404


# --- Roles ---------------------------------------------------------------------------------------------


def test_drivers_get_403_and_nobody_signed_out_gets_in(db, fresh, make_client):
    client = make_client(db)
    assert get_draft(client, fresh["id"]).status_code == 401
    assert send(client, fresh["id"], "Hello", 1).status_code == 401
    log_in(client, "driver2@demo.test")
    assert get_draft(client, fresh["id"]).status_code == 403
    assert send(client, fresh["id"], "Hello", 1).status_code == 403
    assert sent(db, fresh["id"]) == [] and row(db, fresh["id"])["version"] == 1


@pytest.mark.parametrize("email", ["jamal@demo.test", "dana@demo.test", "lena@demo.test"])
def test_every_staff_role_can_draft_and_send(db, fresh, make_client, email):
    client = log_in(make_client(db), email)
    assert page(client, fresh["id"])["permissions"]["can_send_update"] is True
    draft = get_draft(client, fresh["id"]).json()
    response = send(client, fresh["id"], draft["body"], draft["version"])
    assert response.status_code == 201, response.text
    assert sent(db, fresh["id"])[0]["staff_id"] == staff(db, email)["id"]


def test_customer_service_can_send_the_closing_update_on_a_resolved_case(jamal, lena, db, fresh):
    resolved = act(jamal, fresh["id"], 1, action_type="note", status="resolved", outcome="returned_to_sender")
    assert resolved.status_code == 200, resolved.text
    draft = get_draft(lena, fresh["id"]).json()
    assert draft["template_key"] == "failed_attempt.resolved.returned_to_sender"
    assert "is being returned to the sender" in draft["body"]
    assert draft["body"].endswith(" — Jamal, RouteWise Distribution")
    response = send(lena, fresh["id"], draft["body"], draft["version"])
    assert response.status_code == 201, response.text
    assert response.json()["case"]["status"] == "resolved"


# --- With the recommendation ---------------------------------------------------------------------------


def test_a_recommended_update_is_one_draft_and_one_send_away(dana, db, fresh):
    """A delay case's first step is the customer update; sending it completes that step."""
    assert retype(dana, fresh["id"], 1, "delay").status_code == 200
    before = page(dana, fresh["id"])
    assert before["recommendation"]["rule"] == "delay.first" and before["recommendation"]["customer_update"] is True
    draft = get_draft(dana, fresh["id"]).json()
    assert draft["template_key"] == "delay.open" and draft["version"] == before["version"]
    after = send(dana, fresh["id"], draft["body"], draft["version"]).json()["case"]
    assert after["recommendation"]["rule"] == "delay.next"
