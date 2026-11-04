"""Local login (AUTH_MODE=local): email + password, then a signed cookie.

The cookie holds a JWT that says only "role:id" and when it expires. Every
request looks the user up again, so removing a user ends their session.
"""

from datetime import datetime, timedelta, timezone

import jwt
from fastapi import HTTPException, Request, Response

from app import repo
from app.auth.user import User
from app.config import settings
from app.db import Database

BCRYPT_ROUNDS = 12
COOKIE_NAME = "session"
ALGORITHM = "HS256"

# Checked when the email is unknown, so "no such user" takes as long as "wrong password".
_DUMMY_HASH = "$2b$12$B0RyDEiEZIjvgkzI14X6.eMucwvRlbNRNjJP4yk5oT9BMHudvesIa"


def hash_password(password: str) -> str:
    import bcrypt  # local login only; not installed in the Worker

    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(BCRYPT_ROUNDS)).decode()


def verify_password(password: str, password_hash: str | None) -> bool:
    if not password_hash:
        return False
    import bcrypt

    return bcrypt.checkpw(password.encode(), password_hash.encode())


async def authenticate(db: Database, email: str, password: str) -> User | None:
    row = await repo.find_user_by_email(db, email.strip())
    if row is None:
        verify_password(password, _DUMMY_HASH)
        return None
    if not verify_password(password, row["password_hash"]):
        return None
    return User(role=row["role"], id=row["id"], name=row["name"], email=row["email"])


def create_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    claims = {
        "sub": f"{user.role}:{user.id}",
        "iat": now,
        "exp": now + timedelta(hours=settings.session_hours),
    }
    return jwt.encode(claims, settings.secret_key, algorithm=ALGORITHM)


def read_token(token: str) -> tuple[str, int] | None:
    """The (role, id) inside a valid, unexpired token, or None."""
    try:
        claims = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM], options={"require": ["exp", "sub"]})
        role, _, raw_id = str(claims["sub"]).partition(":")
        return role, int(raw_id)
    except (jwt.InvalidTokenError, ValueError):
        return None


def set_session_cookie(response: Response, user: User) -> None:
    response.set_cookie(
        COOKIE_NAME,
        create_token(user),
        max_age=settings.session_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="lax", secure=settings.cookie_secure)


async def user_from_request(request: Request, db: Database) -> User:
    token = request.cookies.get(COOKIE_NAME)
    identity = read_token(token) if token else None
    row = await repo.get_user(db, *identity) if identity else None
    if row is None:
        raise HTTPException(status_code=401, detail="Not logged in")
    return User(role=row["role"], id=row["id"], name=row["name"], email=row["email"])
