from fastapi import APIRouter, Depends, HTTPException, Response

from app.auth import User, current_user, local
from app.config import settings
from app.db import Database, get_db
from app.schemas import LoginRequest, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])


def local_login_only() -> None:
    # With Cloudflare Access, sign-in happens before a request reaches us.
    if settings.auth_mode != "local":
        raise HTTPException(status_code=404, detail="Not found")


@router.post("/login", response_model=UserOut, dependencies=[Depends(local_login_only)])
async def login(body: LoginRequest, response: Response, db: Database = Depends(get_db)):
    user = await local.authenticate(db, body.email, body.password)
    if user is None:
        raise HTTPException(status_code=401, detail="Wrong email or password")
    local.set_session_cookie(response, user)
    return user


@router.post("/logout", dependencies=[Depends(local_login_only)])
def logout(response: Response):
    local.clear_session_cookie(response)
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user
