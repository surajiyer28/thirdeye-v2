"""/ws/capture — client-to-server live capture stream.

Message protocol (JSON text frames):

  Client → Server:
    {type:"session_start", source_id:str, primary:bool?, place_name?, gps_lat?, gps_lng?}
      → opens a CaptureSession for this user (trigger='live_camera').
        If one is already open, it is closed ('stored') first.
    {type:"session_stop"}
      → closes the active CaptureSession.
    {type:"video_frame", data:<base64 jpeg>, source_id:str, ts?:ISO8601}
    {type:"audio_chunk", data:<base64 audio>, source_id:str,
     mime?:str, duration_ms?:int, ts?:ISO8601}
    {type:"ping"}

  Server → Client:
    {type:"capture_ready", session_id, user_id}
    {type:"ack", echo_type, ok:bool, detail?:str}
    {type:"error", message}
    {type:"session_closed", session_id}
    {type:"pong"}

Auth is via the usual ?token=<JWT> query param — same pattern as
/ws/alerts, /ws/feed, and /ws/monitoring.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import jwt as pyjwt
from fastapi import WebSocket, WebSocketDisconnect
from loguru import logger

from backend.services.auth.auth import decode_token
from backend.services.capture import capture_session_manager as csm


def _parse_iso(ts: Any) -> datetime:
    if isinstance(ts, str):
        try:
            return datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            pass
    return datetime.now(timezone.utc)


async def _send_json(ws: WebSocket, payload: dict[str, Any]) -> None:
    try:
        await ws.send_text(json.dumps(payload))
    except Exception as exc:
        logger.debug("capture_ws send failed: {}", exc)


async def capture_ws_handler(websocket: WebSocket, token: str | None = None) -> None:
    """Entry point registered on the FastAPI app as /ws/capture."""
    if not token:
        await websocket.close(code=4001)
        return
    try:
        payload = decode_token(token)
        user_id: str = payload["sub"]
    except (pyjwt.PyJWTError, KeyError):
        await websocket.close(code=4001)
        return

    await websocket.accept()
    logger.info("capture_ws: connected user={}", user_id)

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await _send_json(websocket, {"type": "error", "message": "invalid json"})
                continue

            mtype = msg.get("type")

            if mtype == "ping":
                await _send_json(websocket, {"type": "pong"})
                continue

            if mtype == "session_start":
                source_id = msg.get("source_id")
                if not source_id:
                    await _send_json(
                        websocket,
                        {"type": "error", "message": "session_start requires source_id"},
                    )
                    continue
                ctx = await csm.open_context(
                    user_id=user_id,
                    primary_source_id=source_id,
                    trigger="live_camera",
                    place_name=msg.get("place_name"),
                    gps_lat=msg.get("gps_lat"),
                    gps_lng=msg.get("gps_lng"),
                )
                await _send_json(
                    websocket,
                    {
                        "type": "capture_ready",
                        "session_id": ctx.session_id,
                        "user_id": user_id,
                    },
                )
                continue

            if mtype == "session_stop":
                await csm.close_context(user_id, status="stored")
                await _send_json(
                    websocket,
                    {"type": "session_closed", "session_id": None},
                )
                continue

            if mtype == "video_frame":
                source_id = msg.get("source_id")
                data = msg.get("data")
                if not source_id or not data:
                    await _send_json(
                        websocket,
                        {"type": "error",
                         "message": "video_frame requires source_id + data"},
                    )
                    continue
                await csm.on_video_frame(
                    user_id=user_id,
                    source_id=source_id,
                    frame_b64=data,
                    ts=_parse_iso(msg.get("ts")),
                )
                await _send_json(
                    websocket, {"type": "ack", "echo_type": "video_frame", "ok": True}
                )
                continue

            if mtype == "audio_chunk":
                source_id = msg.get("source_id")
                data = msg.get("data")
                if not source_id or not data:
                    await _send_json(
                        websocket,
                        {"type": "error",
                         "message": "audio_chunk requires source_id + data"},
                    )
                    continue
                path = await csm.on_audio_chunk(
                    user_id=user_id,
                    source_id=source_id,
                    audio_b64=data,
                    duration_ms=msg.get("duration_ms"),
                    mime_type=msg.get("mime", "audio/webm"),
                    ts=_parse_iso(msg.get("ts")),
                )
                await _send_json(
                    websocket,
                    {
                        "type": "ack",
                        "echo_type": "audio_chunk",
                        "ok": path is not None,
                    },
                )
                continue

            await _send_json(
                websocket,
                {"type": "error", "message": f"unknown type: {mtype!r}"},
            )

    except WebSocketDisconnect:
        logger.info("capture_ws: client disconnected user={}", user_id)
    except Exception as exc:
        logger.exception("capture_ws: unexpected error for user={}: {}", user_id, exc)
    finally:
        # If the client drops without sending session_stop, close the session
        # cleanly so we don't leave a 'recording' row orphaned.
        await csm.close_context(user_id, status="stored")
        try:
            await websocket.close()
        except Exception:
            pass
