"""Live conversation WebSocket (/ws/live).

Plan reference: Section 7.4 (WebSocket Message Protocol) and Phase 4 step 6.

Pure asyncio bridge between the browser / phone client and a Gemini Live
session. No threading — a single event loop drives both directions with
two concurrent tasks:

  client_to_gemini  — reads client messages, streams audio / video /
                      text into the Gemini Live session.
  gemini_to_client  — reads Gemini Live responses, forwards audio / text
                      back to the client.

The `switch_on` / `switch_off` flag gates whether Gemini responses are
forwarded to the client — "conversation is live" toggle, per plan §7.4.

Authentication: ?token=<JWT> query param (same pattern as /ws/alerts).
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

import jwt as pyjwt
from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from backend.agents.conversation_graph import run_conversation_graph
from backend.services.auth.auth import decode_token
from backend.services.conversation.live_session import (
    build_system_instruction,
    fetch_memory_context,
    open_live_session,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["live"])


async def _safe_send_json(ws: WebSocket, payload: dict[str, Any]) -> None:
    try:
        await ws.send_text(json.dumps(payload))
    except Exception as e:
        logger.debug("live ws send failed: %s", e)


async def _run_text_chat_fallback(websocket: WebSocket, user_id: str) -> None:
    """Degraded mode when Gemini Live is unavailable.

    Keeps the WebSocket open and accepts `text_query` messages only; routes
    each query through the same conversation graph as POST /api/v1/chat and
    returns a `text_response` frame. Audio, video, and switch_* messages are
    silently dropped in this mode. Exits when the client disconnects.
    """
    conversation_id = str(uuid.uuid4())
    while True:
        raw = await websocket.receive_text()
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            continue

        if msg.get("type") != "text_query":
            continue

        text = (msg.get("text") or "").strip()
        if not text:
            continue

        try:
            result = await run_conversation_graph(
                user_id=user_id,
                conversation_id=conversation_id,
                query=text,
            )
        except Exception as e:
            logger.warning("fallback text chat failed: %s", e)
            await _safe_send_json(
                websocket,
                {"type": "error", "message": "Chat request failed."},
            )
            continue

        for mem in result.get("memories", []):
            await _safe_send_json(
                websocket,
                {
                    "type": "memory_cited",
                    "memory_id": mem.get("id"),
                    "snippet": (mem.get("summary") or "")[:240],
                },
            )

        await _safe_send_json(
            websocket,
            {
                "type": "text_response",
                "text": result.get("answer", ""),
                "sources": [m.get("id") for m in result.get("memories", [])],
            },
        )


@router.websocket("/ws/live")
async def live_ws(
    websocket: WebSocket,
    token: str | None = Query(default=None),
) -> None:
    """Gemini Live bridge. Accepts the client, opens a Gemini Live session,
    then runs two concurrent relay tasks until either side disconnects.
    """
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

    state: dict[str, Any] = {
        "conversation_is_live": False,  # switch_on / switch_off
        "primary_source_id": None,
        "started_at": datetime.now(timezone.utc).isoformat(),
    }

    instr = await build_system_instruction(user_id=user_id)

    await _safe_send_json(
        websocket,
        {
            "type": "session_state",
            "is_live": True,
            "primary_source_id": None,
            "conversation_is_live": False,
            "started_at": state["started_at"],
        },
    )

    try:
        try:
            live_cm = open_live_session(instr)
            session = await live_cm.__aenter__()
        except WebSocketDisconnect:
            raise
        except Exception as e:
            # Gemini Live is unavailable (SDK has no working API-key Live path
            # and Vertex AI Live is blocked on this GCP project). Degrade to
            # text-only chat instead of erroring and closing.
            logger.warning(
                "live session unavailable, entering text-chat fallback: %s", e
            )
            await _safe_send_json(
                websocket,
                {
                    "type": "fallback",
                    "message": "Live session unavailable. Using text chat mode.",
                },
            )
            await _run_text_chat_fallback(websocket, user_id)
            return

        try:
            async def client_to_gemini() -> None:
                while True:
                    raw = await websocket.receive_text()
                    try:
                        msg = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    mtype = msg.get("type")

                    if mtype == "switch_on":
                        state["conversation_is_live"] = True
                        await _safe_send_json(
                            websocket,
                            {
                                "type": "session_state",
                                "is_live": True,
                                "primary_source_id": state["primary_source_id"],
                                "conversation_is_live": True,
                                "started_at": state["started_at"],
                            },
                        )
                        continue

                    if mtype == "switch_off":
                        state["conversation_is_live"] = False
                        await _safe_send_json(
                            websocket,
                            {
                                "type": "session_state",
                                "is_live": True,
                                "primary_source_id": state["primary_source_id"],
                                "conversation_is_live": False,
                                "started_at": state["started_at"],
                            },
                        )
                        continue

                    if mtype == "audio_chunk":
                        data_b64 = msg.get("data", "")
                        src_id = msg.get("source_id")
                        if src_id:
                            state["primary_source_id"] = src_id
                        if not data_b64:
                            continue
                        try:
                            audio_bytes = base64.b64decode(data_b64)
                        except Exception:
                            continue
                        await session.send_realtime_input(
                            audio={
                                "data": audio_bytes,
                                "mime_type": "audio/pcm;rate=16000",
                            }
                        )
                        continue

                    if mtype == "video_frame":
                        data_b64 = msg.get("data", "")
                        src_id = msg.get("source_id")
                        if src_id:
                            state["primary_source_id"] = src_id
                        if not data_b64:
                            continue
                        try:
                            frame_bytes = base64.b64decode(data_b64)
                        except Exception:
                            continue
                        await session.send_realtime_input(
                            video={
                                "data": frame_bytes,
                                "mime_type": "image/jpeg",
                            }
                        )
                        continue

                    if mtype == "text_query":
                        text = (msg.get("text") or "").strip()
                        if not text:
                            continue
                        try:
                            memories = await fetch_memory_context(
                                user_id=user_id, query_text=text
                            )
                        except Exception as e:
                            logger.warning("memory context fetch failed: %s", e)
                            memories = []

                        for mem in memories:
                            await _safe_send_json(
                                websocket,
                                {
                                    "type": "memory_cited",
                                    "memory_id": mem["id"],
                                    "snippet": mem.get("snippet", ""),
                                },
                            )

                        context_block = ""
                        if memories:
                            lines = [
                                f"- [{m.get('created_at','')}] {m.get('snippet','')}"
                                for m in memories
                            ]
                            context_block = (
                                "Relevant memories:\n" + "\n".join(lines) + "\n\n"
                            )

                        combined = context_block + text
                        await session.send_client_content(
                            turns={
                                "role": "user",
                                "parts": [{"text": combined}],
                            },
                            turn_complete=True,
                        )
                        continue

            async def gemini_to_client() -> None:
                async for response in session.receive():
                    if not state["conversation_is_live"]:
                        continue

                    sc = getattr(response, "server_content", None)
                    if sc is None:
                        continue

                    model_turn = getattr(sc, "model_turn", None)
                    if model_turn is None:
                        continue

                    for part in getattr(model_turn, "parts", []) or []:
                        inline = getattr(part, "inline_data", None)
                        if inline is not None and getattr(inline, "data", None):
                            audio_b64 = base64.b64encode(inline.data).decode(
                                "ascii"
                            )
                            await _safe_send_json(
                                websocket,
                                {
                                    "type": "audio_response",
                                    "data": audio_b64,
                                    "transcript": "",
                                },
                            )
                            continue

                        text = getattr(part, "text", None)
                        if text:
                            await _safe_send_json(
                                websocket,
                                {
                                    "type": "text_response",
                                    "text": text,
                                    "sources": [],
                                },
                            )

            c2g = asyncio.create_task(client_to_gemini())
            g2c = asyncio.create_task(gemini_to_client())
            done, pending = await asyncio.wait(
                {c2g, g2c}, return_when=asyncio.FIRST_EXCEPTION
            )
            for task in pending:
                task.cancel()

            for task in done:
                exc = task.exception()
                if exc is not None and not isinstance(exc, WebSocketDisconnect):
                    logger.warning("live ws task error: %s", exc)
        finally:
            # Unwind the manually-opened Gemini Live context manager.
            try:
                await live_cm.__aexit__(None, None, None)
            except Exception as exit_err:
                logger.debug("live cm close error: %s", exit_err)

    except WebSocketDisconnect:
        logger.debug("live ws client disconnected (user=%s)", user_id)
    except Exception as e:
        logger.exception("live ws session failed mid-stream: %s", e)
        await _safe_send_json(
            websocket,
            {"type": "error", "message": "Live session failed."},
        )
    finally:
        try:
            await websocket.close()
        except Exception:
            pass
