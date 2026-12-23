import asyncio
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.config import settings
from app.core.security import decode_token
from app.db.session import SessionLocal
from app.models.staff_session import StaffSession
from app.models.staff_user import StaffUser
from app.services.ws_manager import ws_manager

router = APIRouter(tags=["ws"])


@router.websocket("/ws/kitchen")
async def kitchen_ws(ws: WebSocket):
    await ws.accept()
    try:
        try:
            msg = await asyncio.wait_for(ws.receive_json(), timeout=5.0)
        except (asyncio.TimeoutError, ValueError):
            await ws.close(code=4001); return
        if not isinstance(msg, dict) or msg.get("type") != "auth" or not msg.get("token"):
            await ws.close(code=4001); return
        try:
            payload = decode_token(msg["token"])
            jti, staff_id = payload["jti"], int(payload["sub"])
        except Exception:
            await ws.close(code=4001); return
        if payload.get("typ") != "staff" or "exp" not in payload:
            await ws.close(code=4001); return
        async with SessionLocal() as db:
            sess = await db.get(StaffSession, jti)
            user = await db.get(StaffUser, staff_id) if sess else None
            idle_cutoff = datetime.now(timezone.utc) - timedelta(days=settings.STAFF_SESSION_IDLE_DAYS)
            if (not sess or sess.staff_id != staff_id or sess.last_seen_at < idle_cutoff
                    or not user or not user.is_active or user.role not in ("admin", "kitchen", "waiter")):
                await ws.close(code=4003); return
        ws_manager.attach(ws, jti=jti, staff_id=staff_id)
        await ws.send_json({"type": "auth_ok"})
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        ws_manager.disconnect(ws)
