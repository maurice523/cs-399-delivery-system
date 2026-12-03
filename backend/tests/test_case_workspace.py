"""The case workspace API (FR-4): the case page, assign, actions with status
changes, type changes, roles, the version conflict (409 with who and when), the
timeline, and scheduled_redelivery sending the order back to auto-assign."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest

from app import repo as real_repo
from app.auth import User
from app.db import ConflictError, DatabaseConflict, Stmt
from app.exceptions import workspace
from app.exceptions.constants import TRANSITIONS
from tests.conftest import TEST_PASSWORD
from tests.helpers import DEMO_TRACKING
from tests.sync import repo, run, services, sync_db

# --- Helpers ---------------------------------------------------------------------------------------


def log_in(client, email):
    assert client.post("/api/auth/login", json={"email": email, "password": TEST_PASSWORD}).status_code == 200
    return client


def staff(db, email) -> dict:
    return sync_db(db).first("SELECT id, name, email, role FROM staff WHERE email = ?", (email,))


def user(db, email) -> User:
    return User(**staff(db, email))


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def failed_case(db, reason_code="nobody_home", driver_id=1, text=None) -> dict:
    """A driver reports their next delivery Not delivered: a fresh open case on an under-review order."""
    deliveries = repo.open_deliveries(db, driver_id) or services.start_delivery(db, driver_id)
    delivery = deliveries[0]
    services.report_result(db, driver_id, delivery["id"], False, reason=text, reason_code=reason_code)
    return repo.open_case_for_order(db, delivery["order_id"])


def row(db, case_id) -> dict:
    return repo.get_case_row(db, case_id)


def history(db, case_id) -> list[dict]:
    return sync_db(db).all("SELECT * FROM exception_actions WHERE exception_id = ? ORDER BY id", (case_id,))


def page(client, case_id) -> dict:
    response = client.get(f"/api/exceptions/{case_id}")
    assert response.status_code == 200, response.text
    return response.json()


def act(client, case_id, version, **body):
    return client.post(f"/api/exceptions/{case_id}/actions", json={"version": version, **body})


def assign(client, case_id, version, owner_id):
    return client.post(f"/api/exceptions/{case_id}/assign", json={"owner_id": owner_id, "version": version})


def retype(client, case_id, version, new_type, note=None):
    return client.post(f"/api/exceptions/{case_id}/type", json={"type": new_type, "version": version, "note": note})


@pytest.fixture
def client(db, make_client):
    return make_client(db)


@pytest.fixture
def jamal(db, make_client):
    return log_in(make_client(db), "jamal@demo.test")


@pytest.fixture
def dana(db, make_client):
    return log_in(make_client(db), "dana@demo.test")


@pytest.fixture
def marcus(db, make_client):
    return log_in(make_client(db), "marcus@demo.test")


@pytest.fixture
def lena(db, make_client):
    return log_in(make_client(db), "lena@demo.test")


@pytest.fixture
def fresh(db) -> dict:
    return failed_case(db)


# --- Who may do what -------------------------------------------------------------------------------


def workspace_calls(case_id):
    return [
        ("get", f"/api/exceptions/{case_id}", None),
        ("post", f"/api/exceptions/{case_id}/assign", {"owner_id": 2, "version": 1}),
        ("post", f"/api/exceptions/{case_id}/actions", {"action_type": "note", "note": "x", "version": 1}),
        ("post", f"/api/exceptions/{case_id}/type", {"type": "other", "version": 1}),
        ("get", "/api/staff", None),
    ]


def test_the_workspace_needs_a_login(client, fresh):
    for method, path, body in workspace_calls(fresh["id"]):
        assert client.request(method.upper(), path, json=body).status_code == 401, path


def test_drivers_get_403_everywhere(client, db, fresh):
    log_in(client, "driver2@demo.test")
    for method, path, body in workspace_calls(fresh["id"]):
        assert client.request(method.upper(), path, json=body).status_code == 403, path
    assert row(db, fresh["id"])["version"] == 1


def test_customer_service_can_read_and_add_notes(lena, db, fresh):
    body = page(lena, fresh["id"])
    assert body["permissions"] == {"can_assign": False, "can_take": False, "can_change_type": False,
                                   "can_reopen": False, "statuses": [], "action_types": ["note"],
                                   "outcomes": [], "can_analyze": False, "can_send_update": True}
    response = act(lena, fresh["id"], 1, action_type="note", note="Customer called: home after 3 PM.")
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 2
    last = history(db, fresh["id"])[-1]
    assert (last["action_type"], last["staff_id"], last["note"]) == ("note", staff(db, "lena@demo.test")["id"],
                                                                     "Customer called: home after 3 PM.")


def test_the_recommendation_tells_customer_service_who_takes_an_open_case(lena, dana, fresh):
    assert page(dana, fresh["id"])["recommendation"]["why"].endswith("Nobody owns it yet: submitting this takes it.")
    why = page(lena, fresh["id"])["recommendation"]["why"]
    assert why.endswith("Nobody owns it yet: a dispatcher or manager takes it by logging this step.")


@pytest.mark.parametrize(
    "body",
    [
        {"action_type": "called_customer", "note": "x"},
        {"action_type": "note", "note": "x", "status": "in_progress"},
        {"action_type": "note", "status": "resolved", "outcome": "credited"},
        {"action_type": "scheduled_redelivery"},
    ],
)
def test_customer_service_cannot_change_status_or_do_work_actions(lena, db, fresh, body):
    response = act(lena, fresh["id"], 1, **body)
    assert response.status_code == 403
    assert row(db, fresh["id"])["version"] == 1 and len(history(db, fresh["id"])) == 1
    assert repo.get_order(db, fresh["order_id"])["status"] == "under-review"


def test_customer_service_cannot_assign_or_change_type(lena, db, fresh):
    assert assign(lena, fresh["id"], 1, staff(db, "dana@demo.test")["id"]).status_code == 403
    assert retype(lena, fresh["id"], 1, "refused").status_code == 403
    assert row(db, fresh["id"])["version"] == 1


def test_unknown_cases_are_404(dana):
    assert dana.get("/api/exceptions/99999").status_code == 404
    assert act(dana, 99999, 1, action_type="note", note="x").status_code == 404
    assert assign(dana, 99999, 1, 2).status_code == 404
    assert retype(dana, 99999, 1, "other").status_code == 404


# --- Assign ----------------------------------------------------------------------------------------


def test_a_dispatcher_takes_an_open_case(dana, db, fresh):
    me = staff(db, "dana@demo.test")
    body = assign(dana, fresh["id"], 1, me["id"]).json()
    assert (body["status"], body["owner"], body["version"]) == ("in_progress", {"id": me["id"], "name": me["name"]}, 2)
    last = history(db, fresh["id"])[-1]
    assert (last["action_type"], last["from_status"], last["to_status"], last["staff_id"]) == (
        "assigned", "open", "in_progress", me["id"])
    assert last["note"] == "Dana Whitfield took the case"
    assert body["permissions"]["can_take"] is False and body["permissions"]["can_assign"] is True


def test_a_dispatcher_can_hand_on_their_own_case_but_not_take_someone_elses(dana, marcus, db, fresh):
    dana_id, marcus_id = staff(db, "dana@demo.test")["id"], staff(db, "marcus@demo.test")["id"]
    assert assign(marcus, fresh["id"], 1, marcus_id).status_code == 200
    assert page(dana, fresh["id"])["permissions"]["can_assign"] is False
    refused = assign(dana, fresh["id"], 2, dana_id)
    assert refused.status_code == 403 and "manager" in refused.json()["detail"]
    handed = assign(marcus, fresh["id"], 2, dana_id).json()
    assert handed["owner"]["id"] == dana_id and handed["status"] == "in_progress"
    assert history(db, fresh["id"])[-1]["note"] == "Reassigned from Marcus Lee to Dana Whitfield"


def test_a_manager_reassigns_any_case(jamal, marcus, db, fresh):
    assign(marcus, fresh["id"], 1, staff(db, "marcus@demo.test")["id"])
    priya = staff(db, "priya@demo.test")["id"]
    assert assign(jamal, fresh["id"], 2, priya).json()["owner"]["id"] == priya
    last = history(db, fresh["id"])[-1]
    assert last["staff_id"] == staff(db, "jamal@demo.test")["id"] and (last["from_status"], last["to_status"]) == (None, None)


@pytest.mark.parametrize("email", ["lena@demo.test", None])
def test_the_owner_must_be_a_dispatcher_or_manager(jamal, db, fresh, email):
    owner_id = staff(db, email)["id"] if email else 9999
    response = assign(jamal, fresh["id"], 1, owner_id)
    assert response.status_code == 422 and "dispatcher or a manager" in response.json()["detail"]
    assert row(db, fresh["id"])["owner_id"] is None


def test_the_database_also_refuses_a_customer_service_owner(db, fresh):
    with pytest.raises(DatabaseConflict):
        sync_db(db).batch([real_repo.update_case(fresh["id"], "2026-12-01T00:00:00Z",
                                                 owner_id=staff(db, "lena@demo.test")["id"])])


def test_assigning_the_same_owner_or_a_resolved_case_is_refused(jamal, db, fresh):
    me = staff(db, "jamal@demo.test")["id"]
    assign(jamal, fresh["id"], 1, me)
    again = assign(jamal, fresh["id"], 2, me)
    assert again.status_code == 409 and again.json()["code"] == "state"
    act(jamal, fresh["id"], 2, action_type="note", status="resolved", outcome="no_action_needed")
    closed = assign(jamal, fresh["id"], 3, staff(db, "dana@demo.test")["id"])
    assert closed.status_code == 409 and "reopen" in closed.json()["detail"]


# --- Actions and status changes ----------------------------------------------------------------------


def put_in(client, db, case_id, state) -> int:
    """Move a fresh open case into `state` as the manager; returns its version."""
    version = 1
    if state in ("in_progress", "waiting"):
        version = assign(client, case_id, version, staff(db, "jamal@demo.test")["id"]).json()["version"]
    if state == "waiting":
        version = act(client, case_id, version, action_type="called_customer", status="waiting",
                      waiting_on="customer").json()["version"]
    if state == "resolved":
        version = act(client, case_id, version, action_type="note", status="resolved",
                      outcome="no_action_needed").json()["version"]
    assert row(db, case_id)["status"] == state
    return version


STATUS_FIELDS = {"in_progress": {}, "waiting": {"waiting_on": "carrier"}, "resolved": {"outcome": "credited"}}


@pytest.mark.parametrize("target", ["in_progress", "waiting", "resolved"])
@pytest.mark.parametrize("start", ["open", "in_progress", "waiting", "resolved"])
def test_every_status_change_through_the_api(jamal, db, fresh, start, target):
    version = put_in(jamal, db, fresh["id"], start)
    lines = len(history(db, fresh["id"]))
    response = act(jamal, fresh["id"], version, action_type="note", note="Moving it", status=target,
                   **STATUS_FIELDS[target])
    after = row(db, fresh["id"])
    if target in TRANSITIONS[start]:
        assert response.status_code == 200, response.text
        assert (after["status"], after["version"]) == (target, version + 1)
        last = history(db, fresh["id"])[-1]
        assert (last["from_status"], last["to_status"]) == (start, target)
        assert last["action_type"] == ("reopened" if start == "resolved" else "status_changed")
        assert after["waiting_on"] == ("carrier" if target == "waiting" else None)
        assert (after["outcome"], after["resolved_at"] is not None) == (
            ("credited", True) if target == "resolved" else (None, False))
    else:
        assert response.status_code == 409 and response.json()["code"] == "state"
        assert (after["status"], after["version"]) == (start, version)
        assert len(history(db, fresh["id"])) == lines


def test_reopening_is_for_managers_only(dana, jamal, db, fresh):
    version = put_in(jamal, db, fresh["id"], "resolved")
    assert page(dana, fresh["id"])["permissions"]["statuses"] == []
    refused = act(dana, fresh["id"], version, action_type="note", note="Customer says still broken", status="in_progress")
    assert refused.status_code == 403 and row(db, fresh["id"])["status"] == "resolved"
    assert page(jamal, fresh["id"])["permissions"]["can_reopen"] is True
    response = act(jamal, fresh["id"], version, action_type="called_customer", note="Still broken", status="in_progress")
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["outcome"], body["resolved_at"]) == ("in_progress", None, None)
    assert [(a["action_type"], a["from_status"], a["to_status"]) for a in history(db, fresh["id"])[-2:]] == [
        ("reopened", "resolved", "in_progress"), ("called_customer", None, None)]


@pytest.mark.parametrize(
    "body",
    [
        {"action_type": "note", "status": "resolved"},  # no outcome
        {"action_type": "note", "note": "x", "outcome": "credited"},  # outcome without resolving
        {"action_type": "called_customer", "status": "waiting"},  # waiting on whom?
        {"action_type": "called_customer", "waiting_on": "customer"},  # waiting_on without waiting
        {"action_type": "note", "note": "x", "status": "open"},  # nothing goes back to open
        {"action_type": "note", "note": "   "},  # a blank note
        {"action_type": "emailed_customer", "note": "x"},  # not an action type
    ],
)
def test_malformed_actions_are_422(dana, db, fresh, body):
    assert act(dana, fresh["id"], 1, **body).status_code == 422
    assert row(db, fresh["id"])["version"] == 1


def test_a_write_without_a_version_is_422(dana, db, fresh):
    path = f"/api/exceptions/{fresh['id']}"
    assert dana.post(path + "/actions", json={"action_type": "note", "note": "x"}).status_code == 422
    assert dana.post(path + "/assign", json={"owner_id": staff(db, "dana@demo.test")["id"]}).status_code == 422
    assert dana.post(path + "/type", json={"type": "other"}).status_code == 422
    assert row(db, fresh["id"])["version"] == 1


def test_resolving_needs_an_outcome_from_the_list(jamal, db, fresh):
    bad = act(jamal, fresh["id"], 1, action_type="note", status="resolved", outcome="lost")
    assert bad.status_code == 422
    good = act(jamal, fresh["id"], 1, action_type="issued_credit", note="$40 credit", status="resolved", outcome="credited")
    assert good.json()["outcome"] == "credited"
    last = history(db, fresh["id"])[-1]
    assert (last["action_type"], last["note"], last["to_status"]) == (
        "issued_credit", "$40 credit Order closed in dispatch.", "resolved")  # the order was under review


def test_one_submit_takes_the_case_logs_the_work_and_moves_it(dana, db, fresh):
    """A dispatcher working an unowned case owns it: in_progress and waiting need an owner."""
    me = staff(db, "dana@demo.test")
    body = act(dana, fresh["id"], 1, action_type="called_customer", note="Home after 3 PM", status="in_progress").json()
    assert (body["status"], body["owner"]["id"], body["version"]) == ("in_progress", me["id"], 2)
    assert [(a["action_type"], a["from_status"], a["to_status"], a["note"]) for a in history(db, fresh["id"])[1:]] == [
        ("assigned", None, None, "Dana Whitfield took the case"),
        ("called_customer", "open", "in_progress", "Home after 3 PM"),
    ]


def test_a_bare_status_change_gets_a_default_note(jamal, db, fresh):
    act(jamal, fresh["id"], 1, action_type="note", status="resolved", outcome="returned_to_sender")
    assert history(db, fresh["id"])[-1]["note"] == "Resolved: returned to sender. Order closed in dispatch."


def test_a_resolved_case_takes_notes_only(jamal, lena, db, fresh):
    version = put_in(jamal, db, fresh["id"], "resolved")
    refused = act(jamal, fresh["id"], version, action_type="called_customer", note="x")
    assert refused.status_code == 409 and "reopen" in refused.json()["detail"]
    assert act(lena, fresh["id"], version, action_type="note", note="Customer thanked us").status_code == 200
    assert row(db, fresh["id"])["status"] == "resolved"


# --- Type ----------------------------------------------------------------------------------------------


def test_a_dispatcher_changes_the_type(dana, db, fresh):
    body = retype(dana, fresh["id"], 1, "refused", "Customer says they never ordered it").json()
    assert (body["type"], body["version"]) == ("refused", 2)
    assert {f["key"]: f["label"] for f in body["factors"]}["severity"] == "Refused"
    last = history(db, fresh["id"])[-1]
    assert (last["action_type"], last["note"]) == (
        "type_changed", "Type changed from failed_attempt to refused: Customer says they never ordered it")


def test_type_changes_refuse_the_same_type_and_resolved_cases(jamal, db, fresh):
    same = retype(jamal, fresh["id"], 1, "failed_attempt")
    assert same.status_code == 409
    version = put_in(jamal, db, fresh["id"], "resolved")
    assert retype(jamal, fresh["id"], version, "other").status_code == 409
    assert retype(jamal, fresh["id"], version, "lost").status_code == 422


# --- The version conflict ---------------------------------------------------------------------------------


def test_two_dispatchers_editing_the_same_case(dana, marcus, db, fresh):
    loaded = page(dana, fresh["id"])["version"]
    assert page(marcus, fresh["id"])["version"] == loaded
    first = act(dana, fresh["id"], loaded, action_type="called_customer", note="Left a voicemail", status="in_progress")
    assert first.status_code == 200
    before = (row(db, fresh["id"]), history(db, fresh["id"]))

    second = act(marcus, fresh["id"], loaded, action_type="contacted_driver", note="Asked the driver", status="in_progress")
    assert second.status_code == 409
    body = second.json()
    assert body["code"] == "version_conflict"
    assert body["detail"].startswith("Dana updated this case ") and body["detail"].endswith(" ago. Reload to see it.")
    conflict = body["conflict"]
    assert (conflict["your_version"], conflict["current_version"]) == (loaded, loaded + 1)
    assert conflict["updated_by"] == {"kind": "staff", "id": staff(db, "dana@demo.test")["id"],
                                      "name": "Dana Whitfield", "role": "dispatcher"}
    assert conflict["last_action"] == {"action_type": "called_customer", "note": "Left a voicemail"}
    assert conflict["updated_at"] == before[0]["updated_at"] and 0 <= conflict["seconds_ago"] < 60
    assert (row(db, fresh["id"]), history(db, fresh["id"])) == before  # nothing written

    reloaded = page(marcus, fresh["id"])
    assert act(marcus, fresh["id"], reloaded["version"], action_type="contacted_driver", note="x").status_code == 200


def test_every_write_checks_the_version(jamal, db, fresh):
    act(jamal, fresh["id"], 1, action_type="note", note="first")
    stale = [
        assign(jamal, fresh["id"], 1, staff(db, "dana@demo.test")["id"]),
        retype(jamal, fresh["id"], 1, "other"),
        act(jamal, fresh["id"], 1, action_type="note", note="again"),
    ]
    for response in stale:
        assert response.status_code == 409 and response.json()["code"] == "version_conflict"
        assert response.json()["detail"].startswith("You updated this case")
    assert row(db, fresh["id"])["version"] == 2


def test_a_drivers_report_also_moves_the_version(dana, db):
    case = failed_case(db, driver_id=1)
    loaded = page(dana, case["id"])["version"]
    services.requeue_order(db, case["order_id"])  # the order board's Requeue, by the system
    response = act(dana, case["id"], loaded, action_type="note", note="x")
    body = response.json()
    assert response.status_code == 409
    assert body["detail"].startswith("An automatic update updated this case")
    assert body["conflict"]["updated_by"]["kind"] == "system"
    assert body["conflict"]["last_action"]["action_type"] == "scheduled_redelivery"


def test_a_write_racing_past_the_first_check_is_caught_by_the_guard(db, fresh, monkeypatch):
    """Our read saw version 1, but someone wrote version 2 before our batch: the guard rolls it back."""
    old = row(db, fresh["id"])
    run(workspace.act(db, fresh["id"], user(db, "marcus@demo.test"), "note", "Marcus got there first", None,
                      None, None, 1, now()))
    real = real_repo.get_case_row
    calls = []

    async def stale_first(database, case_id):
        calls.append(case_id)
        return old if len(calls) == 1 else await real(database, case_id)

    monkeypatch.setattr(real_repo, "get_case_row", stale_first)
    with pytest.raises(workspace.VersionConflict) as caught:
        run(workspace.act(db, fresh["id"], user(db, "dana@demo.test"), "called_customer", "Dana too", "in_progress",
                          None, None, 1, now()))
    assert caught.value.info["current_version"] == 2
    assert str(caught.value).startswith("Marcus updated this case")
    assert row(db, fresh["id"])["status"] == "open"
    assert [a["note"] for a in history(db, fresh["id"])][-1] == "Marcus got there first"


@pytest.mark.parametrize("attempt", range(3))
def test_two_people_saving_at_the_same_moment(db, fresh, attempt):
    """Both loaded version 1 and submit together: exactly one wins, the other gets the conflict."""
    people = [user(db, "dana@demo.test"), user(db, "marcus@demo.test")]
    barrier = threading.Barrier(2)

    def save(person):
        barrier.wait()
        try:
            run(workspace.act(db, fresh["id"], person, "called_customer", f"{person.name} called", "in_progress",
                              None, None, 1, now()))
            return "saved"
        except workspace.VersionConflict as exc:
            return exc

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(save, people))
    assert results.count("saved") == 1
    conflict = next(r for r in results if r != "saved")
    assert conflict.info["current_version"] == 2
    after = row(db, fresh["id"])
    lines = history(db, fresh["id"])
    winner = next(p for p, r in zip(people, results) if r == "saved")
    assert (after["version"], after["status"], after["owner_id"]) == (2, "in_progress", winner.id)
    assert [(a["action_type"], a["staff_id"]) for a in lines[1:]] == [("assigned", winner.id), ("called_customer", winner.id)]
    assert conflict.info["updated_by"]["id"] == winner.id


# --- scheduled_redelivery: back to dispatch ------------------------------------------------------------------


def test_scheduled_redelivery_puts_the_order_back_into_auto_assign(fleet_db, make_client):
    sync_db(fleet_db).batch([real_repo.insert_staff("Dana", "dana@demo.test", "+1 555", "dispatcher",
                                                    sync_db(fleet_db).first("SELECT password_hash FROM staff")["password_hash"])])
    from tests.helpers import order_fields
    order = services.create_order(fleet_db, order_fields())  # driver 1
    case = failed_case(fleet_db, driver_id=1)
    assert case["order_id"] == order["id"]
    services.finish_delivery(fleet_db, 1)  # driver 1 is free again
    client = log_in(make_client(fleet_db), "dana@demo.test")

    body = act(client, case["id"], 1, action_type="scheduled_redelivery", note="Customer home after 3 PM",
               status="in_progress").json()
    assert body["order"]["status"] == "assigned" and body["order"]["driver"]["id"] == 1  # auto-assign picked it up
    assert body["version"] == 2  # one bump
    lines = [a for a in history(fleet_db, case["id"]) if a["action_type"] == "scheduled_redelivery"]
    assert len(lines) == 1
    assert lines[0]["note"] == "Customer home after 3 PM Order sent back to dispatch for a redelivery."
    assert (lines[0]["from_status"], lines[0]["to_status"]) == ("open", "in_progress")
    assert body["recommendation"]["rule"] == "redelivery_under_way"


def test_scheduled_redelivery_with_every_driver_busy_waits_as_pending(dana, db, fresh):
    body = act(dana, fresh["id"], 1, action_type="scheduled_redelivery", status="in_progress").json()
    assert body["order"]["status"] == "pending"
    assert fresh["order_id"] in [o["id"] for o in repo.pending_orders(db)]  # next in line for auto-assign
    assert [a["action_type"] for a in history(db, fresh["id"])].count("scheduled_redelivery") == 1
    assert history(db, fresh["id"])[-1]["note"] == services.REDELIVERY_NOTE


def test_scheduled_redelivery_on_an_order_not_under_review_only_logs(dana, db):
    """A contract carrier's order (pending until delivered): the redelivery is arranged with the carrier."""
    case = next(r for r in dana.get("/api/exceptions").json()["rows"] if r["type"] == "delay" and r["status"] == "open")
    before = repo.get_order(db, case["order_id"])
    body = act(dana, case["id"], case["version"], action_type="scheduled_redelivery", note="Tri-State rebooked it").json()
    assert repo.get_order(db, case["order_id"]) == before
    assert history(db, case["id"])[-1]["note"] == "Tri-State rebooked it"
    assert body["version"] == case["version"] + 1


def test_the_board_requeue_still_logs_one_line_and_a_loaded_case_sees_it(jamal, dana, db, fresh):
    loaded = page(dana, fresh["id"])["version"]
    assert jamal.post(f"/api/orders/{fresh['order_id']}/requeue").status_code == 200
    lines = [a for a in history(db, fresh["id"]) if a["action_type"] == "scheduled_redelivery"]
    assert len(lines) == 1 and row(db, fresh["id"])["version"] == loaded + 1
    stale = act(dana, fresh["id"], loaded, action_type="scheduled_redelivery")
    assert stale.status_code == 409 and stale.json()["detail"].startswith("Jamal updated this case")


def test_a_redelivery_whose_order_left_review_meanwhile_writes_nothing(db, fresh, monkeypatch):
    """The order guard: the order was requeued (outside the case) between our read and our batch."""
    real = real_repo.get_order
    stale = repo.get_order(db, fresh["order_id"])
    sync_db(db).batch([Stmt("UPDATE orders SET status = 'pending' WHERE id = ?", (fresh["order_id"],))])

    async def stale_order(database, order_id):
        return stale if order_id == fresh["order_id"] else await real(database, order_id)

    monkeypatch.setattr(real_repo, "get_order", stale_order)
    with pytest.raises(ConflictError):
        run(workspace.act(db, fresh["id"], user(db, "dana@demo.test"), "scheduled_redelivery", None, None,
                          None, None, 1, now()))
    assert row(db, fresh["id"])["version"] == 1 and len(history(db, fresh["id"])) == 1


# --- The case page -----------------------------------------------------------------------------------------------


def test_the_case_page_matches_its_queue_row(dana, db):
    rows = dana.get("/api/exceptions").json()["rows"]
    for queued in rows:
        body = page(dana, queued["id"])
        for key in ("score", "factors", "version", "type", "status", "owner", "route", "next_action", "promised_by"):
            assert body[key] == queued[key], key
        assert body["recommendation"]["rule"] == queued["next_action"]["rule"]
        assert body["order"]["tracking_number"] == queued["tracking_number"]
        assert body["customer"]["name"] == queued["customer"]["name"] and body["customer"]["phone"]


def test_the_case_page_has_order_customer_route_and_owner(dana, db):
    top = dana.get("/api/exceptions").json()["rows"][0]  # Lehigh Valley's crushed supplies (seed)
    body = page(dana, top["id"])
    assert body["route"] == {"code": "PA-3", "carrier": "Keystone Freight", "carrier_kind": "contract"}
    assert body["customer"]["segment"] == "key_account"
    assert body["order"]["status"] == "completed" and body["order"]["delivered_at"]
    assert body["order"]["package_description"] == "Medical supplies"
    assert body["recommendation"]["rule"] == "damaged.first"
    assert body["recommendation"]["prefill"]["status"] == "in_progress"


def test_the_recommended_prefill_submits_as_is(dana, db, fresh):
    advice = page(dana, fresh["id"])["recommendation"]
    assert advice["rule"] == "failed_attempt.first"
    body = act(dana, fresh["id"], 1, **advice["prefill"]).json()
    assert body["status"] == "in_progress" and body["owner"]["name"] == "Dana Whitfield"
    assert body["recommendation"]["rule"] == "failed_attempt.next"  # the call is logged: schedule the redelivery
    nxt = body["recommendation"]["prefill"]
    assert act(dana, fresh["id"], body["version"], **nxt).json()["order"]["status"] == "pending"


def test_waiting_on_the_customer_over_4h_escalates_on_the_page(dana, db, fresh):
    version = act(dana, fresh["id"], 1, action_type="called_customer", status="in_progress").json()["version"]
    version = act(dana, fresh["id"], version, action_type="note", status="waiting", waiting_on="customer").json()["version"]
    assert page(dana, fresh["id"])["recommendation"]["rule"] == "waiting_on_customer"
    # Push the waiting line 5h into the past (the history is append-only, so lift that rule in this test db).
    sync_db(db).batch([
        Stmt("DROP TRIGGER trg_exception_actions_append_only"),
        Stmt("UPDATE exception_actions SET created_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-5 hours')"
             " WHERE exception_id = ? AND to_status = 'waiting'", (fresh["id"],)),
    ])
    body = page(dana, fresh["id"])
    assert body["waiting_since"] and body["recommendation"]["rule"] == "failed_attempt.waiting_on_customer_over_4h"
    assert body["recommendation"]["prefill"]["action_type"] == "scheduled_redelivery"


# --- The timeline ----------------------------------------------------------------------------------------------------


def test_the_timeline_merges_every_source_in_time_order(dana, db):
    """The seeded resolved case with a sent update; and the seeded delay case with a ticket."""
    # The hand-written case resolved 2 hours ago (seed_data.RECENT_CASES). Found directly, because
    # just after midnight Eastern it is no longer in the "Resolved today" view.
    resolved = sync_db(db).first(
        "SELECT id FROM exceptions WHERE type = 'damaged' AND outcome = 'reshipped' ORDER BY resolved_at DESC LIMIT 1"
    )
    entries = page(dana, resolved["id"])["timeline"]
    assert [e["at"] for e in entries] == sorted(e["at"] for e in entries)
    assert {e["source"] for e in entries} == {"event", "action", "message"}
    message = next(e for e in entries if e["source"] == "message")
    assert message["actor"]["name"] == "Priya Raman" and "TRK-" in message["note"]
    assert all(e["kind"] not in ("ticket_added", "message_sent") for e in entries)  # shown as the ticket / message
    carrier = next(e for e in entries if e["origin"] == "carrier_portal")
    assert carrier["actor"] == {"kind": "carrier", "id": None, "name": "Keystone Freight", "role": None}
    resolved_line = next(e for e in entries if e["to_status"] == "resolved")
    assert resolved_line["actor"]["role"] == "dispatcher" and resolved_line["from_status"] == "in_progress"

    delay = next(r for r in dana.get("/api/exceptions").json()["rows"] if r["type"] == "delay" and r["status"] == "open")
    entries = page(dana, delay["id"])["timeline"]
    ticket = next(e for e in entries if e["source"] == "ticket")
    assert ticket["title"] == "Customer ticket: delay" and ticket["actor"]["role"] == "customer_service"
    assert ticket["note"].startswith("Third time asking")
    store = entries[0]
    assert (store["kind"], store["actor"]["kind"]) == ("order_placed", "store")
    assert len({e["id"] for e in entries}) == len(entries)


def test_the_timeline_of_a_live_case_names_the_driver_and_staff(dana, db):
    case = failed_case(db, "damaged", driver_id=2, text="Box is soaked through")
    act(dana, case["id"], 1, action_type="called_customer", note="Apologised", status="in_progress")
    entries = page(dana, case["id"])["timeline"]
    kinds = [(e["source"], e["kind"]) for e in entries]
    assert kinds[-5:] == [("event", "out_for_delivery"), ("event", "not_delivered"), ("action", "opened"),
                          ("action", "assigned"), ("action", "called_customer")]
    report = entries[-4]
    assert report["note"] == "Box is soaked through" and report["origin"] == "driver_app"
    driver = sync_db(db).first("SELECT name FROM drivers WHERE id = 2")["name"]
    assert report["actor"] == {"kind": "driver", "id": 2, "name": driver, "role": None}
    assert entries[-3]["actor"]["kind"] == "system" and entries[-3]["at"] == report["at"]  # same second: event first
    assert entries[-1]["actor"] == {"kind": "staff", "id": staff(db, "dana@demo.test")["id"],
                                    "name": "Dana Whitfield", "role": "dispatcher"}


def test_other_cases_on_the_order_are_listed(jamal, db, fresh):
    act(jamal, fresh["id"], 1, action_type="note", status="resolved", outcome="no_action_needed")
    sync_db(db).batch(real_repo.open_case(fresh["order_id"], "other", "staff:1", "Opened by hand", "2026-12-01T00:00:00Z"))
    second = repo.open_case_for_order(db, fresh["order_id"])
    body = page(jamal, second["id"])
    assert [(c["id"], c["status"], c["outcome"]) for c in body["other_cases"]] == [
        (fresh["id"], "resolved", "no_action_needed")]


# --- Staff ---------------------------------------------------------------------------------------------------------------


def test_the_staff_list_fills_an_owner_picker(lena, db):
    everyone = lena.get("/api/staff").json()
    assert {s["role"] for s in everyone} == {"manager", "dispatcher", "customer_service"}
    assert all(s["can_own"] == (s["role"] != "customer_service") for s in everyone)
    owners = lena.get("/api/staff", params={"can_own": "true"}).json()
    assert {s["email"] for s in owners} == {"jamal@demo.test", "dana@demo.test", "marcus@demo.test", "priya@demo.test"}
    dana_row = next(s for s in owners if s["email"] == "dana@demo.test")
    open_owned = sync_db(db).first("SELECT COUNT(*) AS n FROM exceptions WHERE owner_id = ? AND status != 'resolved'",
                                   (dana_row["id"],))["n"]
    assert dana_row["open_cases"] == open_owned == 2


def test_live_demo_orders_are_unaffected(db):
    """Reading cases changes nothing in the dispatch data."""
    assert len([o for o in repo.list_orders(db) if o["tracking_number"] in DEMO_TRACKING]) == 20
