"""Cloudflare Access login (AUTH_MODE=cloudflare_access).

Access signs people in before a request reaches us and adds a signed token in
the Cf-Access-Jwt-Assertion header. We check that token against the team's
public keys, read the email from it, and look that email up in the managers
and drivers tables. Access proves who someone is; our database decides their role.
"""

import time

import jwt
from fastapi import HTTPException, Request

from app import repo
from app.auth.user import User
from app.config import settings
from app.db import Database

HEADER = "Cf-Access-Jwt-Assertion"
KEY_CACHE_SECONDS = 3600

_cache: dict = {"keys": None, "fetched_at": 0.0}


async def fetch_keys(team_domain: str) -> list[dict]:
    """The team's public signing keys (a JWKS). Separate so tests can replace it."""
    try:
        from workers import fetch  # inside the Cloudflare Worker
    except ImportError:  # pragma: no cover - local runs only
        import httpx

        async with httpx.AsyncClient() as client:
            response = await client.get(f"https://{team_domain}/cdn-cgi/access/certs", timeout=10)
            return response.json()["keys"]
    response = await fetch(f"https://{team_domain}/cdn-cgi/access/certs")
    data = await response.json()
    data = data.to_py() if hasattr(data, "to_py") else data
    return data["keys"]


async def _keys(team_domain: str, force: bool = False) -> list[dict]:
    fresh = _cache["keys"] is not None and time.time() - _cache["fetched_at"] < KEY_CACHE_SECONDS
    if force or not fresh:
        _cache["keys"] = await fetch_keys(team_domain)
        _cache["fetched_at"] = time.time()
    return _cache["keys"]


def _unauthorized(detail: str = "Not logged in") -> HTTPException:
    return HTTPException(status_code=401, detail=detail)


async def _verify(token: str) -> dict:
    team, aud = settings.cf_access_team_domain, settings.cf_access_aud
    if not team or not aud:
        raise HTTPException(status_code=500, detail="Cloudflare Access is not configured")
    try:
        kid = jwt.get_unverified_header(token).get("kid")
    except jwt.InvalidTokenError:
        raise _unauthorized()
    # Keys rotate: if the token's key isn't in our cached copy, fetch once more.
    key = next((k for k in await _keys(team) if k.get("kid") == kid), None)
    if key is None:
        key = next((k for k in await _keys(team, force=True) if k.get("kid") == kid), None)
    if key is None:
        raise _unauthorized()
    try:
        return jwt.decode(
            token,
            jwt.PyJWK(key).key,
            algorithms=["RS256"],
            audience=aud,
            issuer=f"https://{team}",
            options={"require": ["exp", "iss", "aud"]},
        )
    except jwt.InvalidTokenError:
        raise _unauthorized()


async def user_from_request(request: Request, db: Database) -> User:
    token = request.headers.get(HEADER)
    if not token:
        raise _unauthorized()
    email = str((await _verify(token)).get("email", "")).strip()
    row = await repo.find_user_by_email(db, email) if email else None
    if row is None:
        raise HTTPException(status_code=403, detail="This email isn't set up for Routewise. Ask the manager to add you.")
    return User(role=row["role"], id=row["id"], name=row["name"], email=row["email"])
