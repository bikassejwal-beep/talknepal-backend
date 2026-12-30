import json
from typing import Dict, Set

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self):
        # one user can have several sockets (home screen + chat screen)
        self.active_connections: Dict[str, Set[WebSocket]] = {}

    def add(self, user_id: str, websocket: WebSocket):
        self.active_connections.setdefault(user_id, set()).add(websocket)

    def disconnect(self, user_id: str, websocket: WebSocket):
        sockets = self.active_connections.get(user_id, set())
        sockets.discard(websocket)
        if not sockets:
            self.active_connections.pop(user_id, None)

    async def send_to_user(self, user_id: str, message: str):
        for ws in list(self.active_connections.get(user_id, ())):
            try:
                await ws.send_text(message)
            except Exception:
                self.disconnect(user_id, ws)
