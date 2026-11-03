"""Cloudflare Access login (AUTH_MODE=cloudflare_access). Not built yet.

Later this will check the Cf-Access-Jwt-Assertion header against the team's
public keys, read the email from it, and look that email up in the managers
and drivers tables (repo.find_user_by_email). See "Future: Cloudflare
deployment" in PLAN.md. Until then it refuses every request.
"""

from fastapi import HTTPException, Request

from app.auth.user import User
from app.db import Database


def user_from_request(request: Request, db: Database) -> User:
    raise HTTPException(status_code=501, detail="Cloudflare Access login is not implemented yet")
