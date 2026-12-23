import asyncio
import logging
from typing import Any

from fastapi import WebSocket

log = logging.getLogger("tabletap.ws")

SEND_TIMEOUT = 2.0  # a stalled kitchen tablet must never slow down guests


class WSManager:
    def __init__(self):
        # ws -> (session jti, staff_id)
        self.connections: dict[WebSocket, tuple[str, int]] = {}

    def attach(self, ws: WebSocket, *, jti: str, staff_id: int):
        self.connections[ws] = (jti, staff_id)

    def disconnect(self, ws: WebSocket):
        self.connections.pop(ws, None)

    async def _send(self, ws: WebSocket, msg: dict[str, Any]):
        try:
            await asyncio.wait_for(ws.send_json(msg), SEND_TIMEOUT)
        except Exception:
            self.disconnect(ws)
            try:
                await ws.close(code=1011)
            except Exception:
                pass

    async def broadcast(self, msg: dict[str, Any]):
        if self.connections:
            await asyncio.gather(*[self._send(ws, msg) for ws in list(self.connections)])

    async def kick(self, *, jti: str | None = None, staff_id: int | None = None,
                   except_jti: str | None = None):
        """Close sockets of revoked sessions (logout, deactivation, password change)."""
        for ws, (j, sid) in list(self.connections.items()):
            if jti is not None and j == jti:
                pass
            elif staff_id is not None and sid == staff_id and j != except_jti:
                pass
            else:
                continue
            self.disconnect(ws)
            try:
                await ws.close(code=4003)
            except Exception:
                pass


ws_manager = WSManager()
