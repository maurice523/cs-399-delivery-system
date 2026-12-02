"""Who is calling? Routes depend on current_user, require_manager, require_driver,
require_staff or require_roles(...).

AUTH_MODE picks how the user is found (local cookie now, Cloudflare Access
later); nothing outside this package needs to know which one is active.
"""

from fastapi import Depends, HTTPException, Request

from app.auth import cf_access, local
from app.auth.user import User
from app.config import settings
from app.db import Database, get_db
from app.exceptions.constants import STAFF_ROLES

__all__ = ["User", "current_user", "require_manager", "require_driver", "require_staff", "require_roles"]


async def current_user(request: Request, db: Database = Depends(get_db)) -> User:
    if settings.auth_mode == "cloudflare_access":
        return await cf_access.user_from_request(request, db)
    return await local.user_from_request(request, db)


def require_manager(user: User = Depends(current_user)) -> User:
    if user.role != "manager":
        raise HTTPException(status_code=403, detail="Managers only")
    return user


def require_driver(user: User = Depends(current_user)) -> User:
    if user.role != "driver":
        raise HTTPException(status_code=403, detail="Drivers only")
    return user


def require_roles(*roles: str):
    """A dependency that lets in only these roles, e.g. Depends(require_roles("manager", "dispatcher"))."""

    def check(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="You don't have access to this")
        return user

    return check


require_staff = require_roles(*STAFF_ROLES)
