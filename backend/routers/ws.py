"""
WebSocket endpoint — real-time data bridge between frontend and IBKR.

The flow:
  1. Frontend connects to our /ws endpoint
  2. We relay market data from the IBKR WebSocket to all connected frontends
  3. Frontend can send subscribe/unsubscribe commands

This is a FastAPI-native WebSocket broadcaster (no Socket.IO needed).
"""

import json
import logging
import math
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from routers.product_ws import product_ws

log = logging.getLogger("parallax.ws")

router = APIRouter()

# Connected frontend clients
_clients: set[WebSocket] = set()


# ── Broadcast function (injected into IBKRService) ───────────


async def broadcast(payload: dict[str, Any]) -> None:
    """
    Send a message to all connected frontend WebSocket clients.
    Cleans NaN values before serializing (IBKR sometimes sends them).
    """
    if not isinstance(payload, dict):
        return

    cleaned = _clean_nan(payload)
    text = json.dumps(cleaned)

    dead: list[WebSocket] = []
    for ws in _clients:
        try:
            await ws.send_text(text)
        except (WebSocketDisconnect, RuntimeError):
            dead.append(ws)

    for ws in dead:
        _clients.discard(ws)


def _clean_nan(obj: Any) -> Any:
    """Recursively replace NaN/Inf float values with None."""
    if isinstance(obj, dict):
        return {k: _clean_nan(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean_nan(v) for v in obj]
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
        return None
    return obj


# ── WebSocket endpoint ───────────────────────────────────────


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await product_ws(ws, ws.app.state.tws_adapter, _clients)
