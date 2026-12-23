from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import SessionLocal
from app.core.security import decode_token
from app.core.errors import AppException
from app.core.config import settings
from app.models.staff_user import StaffUser
from app.models.staff_session import StaffSession
from app.models.table import Table
from app.services.table_session_service import get_open_session

bearer = HTTPBearer(auto_error=False)


# ----------------------------------------------------------------- DB
async def get_db():
    async with SessionLocal() as session:
        yield session


# ----------------------------------------------------------------- Staff
@dataclass
class StaffContext:
    user: StaffUser
    jti: str


async def _resolve_staff(
    cred: HTTPAuthorizationCredentials | None,
    db: AsyncSession,
) -> StaffContext:
    if not cred:
        raise AppException(401, "INVALID_TOKEN", "Missing token")
    try:
        payload = decode_token(cred.credentials)
    except Exception:
        raise AppException(401, "INVALID_TOKEN", "Bad token")
    if payload.get("typ") != "staff" or "exp" not in payload:
        raise AppException(401, "INVALID_TOKEN", "Wrong token type")

    jti = payload.get("jti")
    try:
        staff_id = int(payload["sub"])
    except (KeyError, ValueError, TypeError):
        raise AppException(401, "INVALID_TOKEN", "Bad token")
    if not jti:
        raise AppException(401, "INVALID_TOKEN", "Bad token")
    sess = await db.get(StaffSession, jti)
    if not sess or sess.staff_id != staff_id:
        raise AppException(401, "INVALID_TOKEN", "Session expired or revoked")

    idle_cutoff = datetime.now(timezone.utc) - timedelta(days=settings.STAFF_SESSION_IDLE_DAYS)
    if sess.last_seen_at < idle_cutoff:
        raise AppException(401, "INVALID_TOKEN", "Session idle")

    user = await db.get(StaffUser, staff_id)
    if not user or not user.is_active:
        raise AppException(401, "INVALID_TOKEN", "User inactive")

    now = datetime.now(timezone.utc)
    if now - sess.last_seen_at > timedelta(minutes=10):
        sess.last_seen_at = now
        await db.commit()

    return StaffContext(user=user, jti=jti)


async def get_current_staff(
    cred: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> StaffUser:
    ctx = await _resolve_staff(cred, db)
    return ctx.user


async def get_staff_context(
    cred: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> StaffContext:
    return await _resolve_staff(cred, db)


def require_role(*roles: str):
    async def _checker(user: StaffUser = Depends(get_current_staff)):
        if user.role not in roles:
            raise AppException(403, "FORBIDDEN", "Not allowed for your role")
        return user
    return _checker


# ----------------------------------------------------------------- Customer
async def get_current_customer(
    cred: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if not cred:
        raise AppException(401, "INVALID_TOKEN", "Missing token")
    try:
        payload = decode_token(cred.credentials)
    except Exception:
        raise AppException(401, "TOKEN_EXPIRED", "Token expired or invalid")
    if payload.get("role") != "customer":
        raise AppException(401, "INVALID_TOKEN", "Wrong token type")

    if not payload.get("sid") or "table_id" not in payload:
        raise AppException(401, "INVALID_TOKEN", "Bad token")
    table = await db.get(Table, payload["table_id"])
    if not table or not table.is_active:
        raise AppException(401, "INVALID_QR", "Table no longer valid")

    # Defensive: ensure tz-aware before comparing with iat
    rotated_at = table.sig_rotated_at
    if rotated_at.tzinfo is None:
        rotated_at = rotated_at.replace(tzinfo=timezone.utc)

    if payload["iat"] < int(rotated_at.timestamp()):
        raise AppException(401, "INVALID_QR", "QR regenerated; please rescan")

    ts = await get_open_session(db, table.id)
    if not ts or ts.id != payload.get("ts"):
        raise AppException(401, "TABLE_CLOSED", "This table session has ended. Please ask the staff.")

    payload["_table"] = table
    payload["_table_session_id"] = ts.id
    return payload