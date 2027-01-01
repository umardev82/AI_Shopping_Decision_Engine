import hashlib
import hmac
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, Request, Response
from itsdangerous import BadSignature, URLSafeSerializer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import AppError
from app.models import SearchSession, User

COOKIE = "visitor"
Db = Annotated[AsyncSession, Depends(get_db)]


def _signer():
    return URLSafeSerializer(get_settings().secret_key, salt="visitor")


async def current_user(request: Request, response: Response, db: Db) -> User:
    """Anonymous visitor. The cookie is signed, httpOnly and SameSite=Lax."""
    raw = request.cookies.get(COOKIE)
    if raw:
        try:
            u = await db.get(User, uuid.UUID(_signer().loads(raw)))
            if u:
                return u
        except (BadSignature, ValueError):
            pass
    u = User(id=uuid.uuid4(), consent_flags={}, locale="en")
    db.add(u)
    await db.commit()
    response.set_cookie(COOKIE, _signer().dumps(str(u.id)), max_age=180 * 86400, httponly=True, samesite="lax",
                        secure=get_settings().environment == "production", path="/")
    return u


CurrentUser = Annotated[User, Depends(current_user)]


def client_key(request: Request) -> str:
    """Hashed client address for rate limits. The raw IP is never stored."""
    ip = request.client.host if request.client else "?"
    if get_settings().trust_proxy and (f := request.headers.get("x-forwarded-for")):
        ip = f.split(",")[-1].strip()
    return hmac.new(get_settings().secret_key.encode(), f"{ip}|{datetime.now(UTC):%Y-%m-%d}".encode(), hashlib.sha256).hexdigest()[:24]


async def require_admin(x_admin_token: Annotated[str, Header()] = "") -> None:
    if not hmac.compare_digest(x_admin_token.encode(), get_settings().admin_token.encode()):
        raise AppError("forbidden", "A valid admin token is needed.", 403)


async def own_session(db: AsyncSession, user: User, sid: uuid.UUID) -> SearchSession:
    s = await db.get(SearchSession, sid)
    if not s or s.user_id != user.id:
        raise AppError("not_found", "Search not found.", 404)
    return s
