import asyncio
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import settings

_hasher = PasswordHasher()
# A *valid* hash computed once at startup. Verifying against it for unknown users makes
# "unknown user" cost the same as "wrong password" (the old hard-coded string was invalid
# and returned instantly, which leaked which usernames exist).
_DUMMY_HASH = _hasher.hash("tabletap-dummy-password")


def hash_password(p: str) -> str:
    return _hasher.hash(p)


def verify_password(p: str, h: str) -> bool:
    try:
        return _hasher.verify(h, p)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def verify_password_or_dummy(p: str, h: str | None) -> bool:
    """Constant-work verification: always runs a real argon2 verify."""
    ok = verify_password(p, h or _DUMMY_HASH)
    return ok and h is not None


# argon2 is deliberately slow (~100 ms). Run it in a worker thread so it never blocks
# the event loop (which also serves WebSockets and guest orders).
async def ahash_password(p: str) -> str:
    return await asyncio.to_thread(hash_password, p)


async def averify_password(p: str, h: str | None) -> bool:
    return await asyncio.to_thread(verify_password_or_dummy, p, h)


def create_customer_token(*, table_id: int, table_no: int, sid: str, ts: int) -> tuple[str, int]:
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=settings.CUSTOMER_TOKEN_MINUTES)
    payload = {
        "role": "customer", "table_id": table_id, "table_no": table_no, "sid": sid, "ts": ts,
        "iat": int(now.timestamp()), "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALG), settings.CUSTOMER_TOKEN_MINUTES * 60


def create_staff_token(*, staff_id: int, role: str, jti: str) -> str:
    now = datetime.now(timezone.utc)
    exp = now + timedelta(hours=settings.STAFF_TOKEN_HOURS)
    return jwt.encode(
        {"typ": "staff", "sub": str(staff_id), "role": role, "jti": jti,
         "iat": int(now.timestamp()), "exp": int(exp.timestamp())},
        settings.JWT_SECRET, algorithm=settings.JWT_ALG,
    )


def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALG])


def decode_token_allow_expired(token: str, grace: timedelta) -> dict:
    """Decode a signed token whose `exp` may be in the past by at most `grace`."""
    payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALG],
                         options={"verify_exp": False})
    exp = payload.get("exp")
    if exp is None or datetime.now(timezone.utc).timestamp() > exp + grace.total_seconds():
        raise jwt.ExpiredSignatureError("refresh window passed")
    return payload
