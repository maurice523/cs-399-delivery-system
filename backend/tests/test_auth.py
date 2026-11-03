from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app import repo
from app.auth import User, current_user, local, require_driver, require_manager
from app.config import settings
from app.db import get_db
from app.routers import auth as auth_router
from tests.conftest import TEST_PASSWORD

JAMAL = "jamal@demo.test"
DRIVER = "driver1@demo.test"


@pytest.fixture
def client(db):
    """The auth routes plus one route per role check, on the seeded test database."""
    app = FastAPI()
    app.include_router(auth_router.router)

    @app.get("/any")
    def any_user(user: User = Depends(current_user)):
        return {"role": user.role}

    @app.get("/manager-only")
    def manager_only(user: User = Depends(require_manager)):
        return {"id": user.id}

    @app.get("/driver-only")
    def driver_only(user: User = Depends(require_driver)):
        return {"id": user.id}

    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


def log_in(client, email=JAMAL, password=TEST_PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


# --- Login ---------------------------------------------------------------------


def test_manager_can_log_in(client):
    response = log_in(client)
    assert response.status_code == 200
    assert response.json() == {"role": "manager", "id": 1, "name": "Jamal", "email": JAMAL}


def test_driver_can_log_in(client):
    body = log_in(client, DRIVER).json()
    assert body["role"] == "driver" and body["email"] == DRIVER


def test_email_is_case_and_space_insensitive(client):
    assert log_in(client, "  JAMAL@Demo.Test ").status_code == 200


def test_wrong_password_and_unknown_email_look_the_same(client):
    wrong = log_in(client, JAMAL, "nope")
    unknown = log_in(client, "nobody@demo.test", TEST_PASSWORD)
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Wrong email or password"}
    assert "session" not in wrong.cookies


def test_login_needs_both_fields(client):
    assert client.post("/api/auth/login", json={"email": JAMAL}).status_code == 422
    assert client.post("/api/auth/login", json={"email": JAMAL, "password": ""}).status_code == 422


def test_response_never_includes_the_password_hash(client):
    assert "password" not in log_in(client).text


def test_session_cookie_flags(client):
    cookie = log_in(client).headers["set-cookie"].lower()
    assert "session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert "secure" not in cookie
    assert f"max-age={settings.session_hours * 3600}" in cookie


def test_cookie_is_secure_when_configured(client, monkeypatch):
    monkeypatch.setattr(settings, "cookie_secure", True)
    assert "secure" in log_in(client).headers["set-cookie"].lower()


# --- Who am I ------------------------------------------------------------------


def test_me_needs_a_login(client):
    assert client.get("/api/auth/me").status_code == 401


def test_me_after_login_and_logout(client):
    log_in(client, DRIVER)
    assert client.get("/api/auth/me").json()["email"] == DRIVER
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_logging_in_as_someone_else_switches_user(client):
    log_in(client, JAMAL)
    log_in(client, DRIVER)
    assert client.get("/api/auth/me").json()["role"] == "driver"


# --- Tokens that must not work -------------------------------------------------


def token(sub="manager:1", key=None, expires_in=timedelta(hours=1), **extra):
    now = datetime.now(timezone.utc)
    claims = {"sub": sub, "iat": now, "exp": now + expires_in, **extra}
    return jwt.encode(claims, key or settings.secret_key, algorithm="HS256")


@pytest.mark.parametrize(
    "bad_token",
    [
        "garbage",
        token(key="a-different-secret-that-is-long-enough-for-hs256"),  # signed by someone else
        token(expires_in=timedelta(hours=-1)),  # expired
        token(sub="manager:999"),  # user no longer exists
        token(sub="admin:1"),  # unknown role
        token(sub="manager"),  # malformed subject
        token(sub="manager:abc"),
        jwt.encode({"sub": "manager:1"}, settings.secret_key, algorithm="HS256"),  # no expiry
        jwt.encode({"sub": "manager:1", "exp": 4102444800}, "", algorithm="none"),  # unsigned
    ],
)
def test_bad_tokens_are_refused(client, bad_token):
    client.cookies.set("session", bad_token)
    assert client.get("/api/auth/me").status_code == 401


def test_a_good_hand_made_token_works(client):
    # Guards the test above: the helper really does build a token the app accepts.
    client.cookies.set("session", token())
    assert client.get("/api/auth/me").json()["role"] == "manager"


def test_removing_a_user_ends_their_session(client, db):
    log_in(client, DRIVER)
    assert client.get("/api/auth/me").status_code == 200
    db.batch(repo.delete_everything())
    assert client.get("/api/auth/me").status_code == 401


# --- Roles ---------------------------------------------------------------------


def test_routes_refuse_anonymous_visitors(client):
    for path in ("/any", "/manager-only", "/driver-only"):
        assert client.get(path).status_code == 401


def test_manager_passes_manager_check_only(client):
    log_in(client, JAMAL)
    assert client.get("/manager-only").status_code == 200
    assert client.get("/driver-only").status_code == 403
    assert client.get("/any").status_code == 200


def test_driver_passes_driver_check_only(client):
    log_in(client, DRIVER)
    assert client.get("/driver-only").status_code == 200
    assert client.get("/manager-only").status_code == 403
    assert client.get("/any").status_code == 200


def test_a_driver_id_is_never_taken_as_a_manager_id(client):
    # Driver 1 and manager 1 share the id 1; the role in the token keeps them apart.
    client.cookies.set("session", token(sub="driver:1"))
    assert client.get("/manager-only").status_code == 403
    assert client.get("/driver-only").json() == {"id": 1}


# --- Cloudflare Access mode ----------------------------------------------------


def test_password_login_is_off_in_cloudflare_mode(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "cloudflare_access")
    assert log_in(client).status_code == 404
    assert client.post("/api/auth/logout").status_code == 404


def test_cloudflare_mode_refuses_everything_until_it_is_built(client, monkeypatch):
    log_in(client)  # a valid local cookie must not get anyone in
    monkeypatch.setattr(settings, "auth_mode", "cloudflare_access")
    assert client.get("/api/auth/me").status_code == 501
    assert client.get("/manager-only").status_code == 501


def test_local_helpers_agree_on_passwords():
    stored = local.hash_password("secret")
    assert local.verify_password("secret", stored)
    assert not local.verify_password("other", stored)
    assert not local.verify_password("secret", None)
