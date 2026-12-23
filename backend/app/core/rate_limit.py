from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.security import decode_token

limiter = Limiter(key_func=get_remote_address)


def _claim(request, name: str):
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        try:
            return decode_token(auth[7:]).get(name)
        except Exception:  # invalid/expired token -> fall back to the client IP
            return None
    return None


def session_key(request) -> str:
    sid = _claim(request, "sid")
    return f"sid:{sid}" if sid else get_remote_address(request)


def table_key(request) -> str:
    """All guests of one table share this bucket, so fresh sessions cannot dodge it."""
    tid = _claim(request, "table_id")
    return f"table:{tid}" if tid else get_remote_address(request)
