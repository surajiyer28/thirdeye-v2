"""WebSocket connection manager with user_id scoping.

Adapted from ThirdEye/backend/api/websocket.py.
Key change in V2: every connection is keyed by (user_id, channel_type).
Broadcasts are scoped to a single user — a message for user A is never
delivered to a connection belonging to user B.

Channel types used in V2:
  feed        — live camera frames + analysis
  alerts      — real-time alert push
  monitoring  — monitoring task status updates
  system      — generic system messages, command ACKs
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import Any

from fastapi import WebSocket
from loguru import logger

# Internal key: (user_id, channel_type) → set of WebSocket connections
_connections: dict[tuple[str, str], set[WebSocket]] = {}

# Metadata per websocket for stats / cleanup
_meta: dict[WebSocket, dict[str, Any]] = {}

VALID_CHANNELS = {"feed", "alerts", "monitoring", "system"}


# ---------------------------------------------------------------------------
# Connection lifecycle
# ---------------------------------------------------------------------------

async def connect(websocket: WebSocket, user_id: str, channel: str = "system") -> None:
    """Accept a new WebSocket and register it under (user_id, channel)."""
    if channel not in VALID_CHANNELS:
        channel = "system"

    await websocket.accept()

    key = (user_id, channel)
    _connections.setdefault(key, set()).add(websocket)

    _meta[websocket] = {
        "user_id": user_id,
        "channel": channel,
        "connected_at": datetime.utcnow(),
        "messages_sent": 0,
    }

    await _send(websocket, {
        "type": "connection_established",
        "channel": channel,
        "timestamp": datetime.utcnow().isoformat(),
        "message": f"Connected to {channel} stream",
    })
    logger.debug("WS connected: user={} channel={}", user_id, channel)


def disconnect(websocket: WebSocket) -> None:
    """Remove a WebSocket from all registries."""
    meta = _meta.pop(websocket, {})
    user_id = meta.get("user_id")
    channel = meta.get("channel")

    if user_id and channel:
        key = (user_id, channel)
        _connections.get(key, set()).discard(websocket)
        if not _connections.get(key):
            _connections.pop(key, None)

    logger.debug("WS disconnected: user={} channel={}", user_id, channel)


# ---------------------------------------------------------------------------
# Send helpers
# ---------------------------------------------------------------------------

async def _send(websocket: WebSocket, message: dict[str, Any]) -> bool:
    """Send a single message; return False if the connection is dead."""
    try:
        await websocket.send_json(message)
        if websocket in _meta:
            _meta[websocket]["messages_sent"] += 1
        return True
    except Exception:
        disconnect(websocket)
        return False


async def send_personal(
    websocket: WebSocket, message: dict[str, Any]
) -> None:
    """Send a message to a specific connection only."""
    await _send(websocket, message)


async def broadcast(
    user_id: str,
    channel: str,
    message: dict[str, Any],
) -> int:
    """
    Broadcast to all connections for (user_id, channel).
    Returns the number of connections successfully reached.
    """
    key = (user_id, channel)
    sockets = set(_connections.get(key, set()))   # snapshot to avoid mutation during iteration
    if not sockets:
        return 0

    results = await asyncio.gather(
        *[_send(ws, message) for ws in sockets],
        return_exceptions=True,
    )
    return sum(1 for r in results if r is True)


# ---------------------------------------------------------------------------
# Typed broadcast helpers used by monitoring and notification services
# ---------------------------------------------------------------------------

async def broadcast_alert(user_id: str, alert: dict[str, Any]) -> None:
    """Push a new alert to the user's alerts channel."""
    await broadcast(user_id, "alerts", {
        "type": "alert",
        "timestamp": datetime.utcnow().isoformat(),
        "alert": alert,
    })


async def broadcast_feed_frame(
    user_id: str,
    source_id: str,
    frame_b64: str,
    analysis: dict[str, Any],
) -> None:
    """Push a live camera frame + analysis to the user's feed channel."""
    await broadcast(user_id, "feed", {
        "type": "live_feed_update",
        "source_id": source_id,
        "timestamp": datetime.utcnow().isoformat(),
        "frame": frame_b64,
        "analysis": analysis,
    })


async def broadcast_task_status(user_id: str, task_update: dict[str, Any]) -> None:
    """Push a monitoring task status change to the user's monitoring channel."""
    await broadcast(user_id, "monitoring", {
        "type": "task_status",
        "timestamp": datetime.utcnow().isoformat(),
        "task": task_update,
    })


async def broadcast_system(user_id: str, message_type: str, data: dict[str, Any]) -> None:
    """Push a generic system message."""
    await broadcast(user_id, "system", {
        "type": message_type,
        "timestamp": datetime.utcnow().isoformat(),
        "data": data,
    })


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

def get_stats() -> dict[str, Any]:
    total = sum(len(sockets) for sockets in _connections.values())
    by_channel: dict[str, int] = {}
    for (_, channel), sockets in _connections.items():
        by_channel[channel] = by_channel.get(channel, 0) + len(sockets)
    return {"total_connections": total, "by_channel": by_channel}
