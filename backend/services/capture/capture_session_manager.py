"""Capture session coordinator for the client-driven live stream.

The manager is the single point where a client's video frames and audio
chunks fan out to the two downstream arms:

  Memory arm (RecallAI-style):
      audio_chunk → CaptureSession (trigger='vad') → triage graph → pipeline
      → Memory row. Recent frames from the surrounding window get attached
      as image_refs on the resulting Memory.

  Monitoring arm (ThirdEye-style):
      video_frame → StreamState in Redis + /ws/feed broadcast → for each
      active monitoring task in scope, run monitoring_graph → maybe alert.

In this W2 commit, the two arms are stubbed (log-only). W4 wires the
memory arm; W5 wires the monitoring arm. Everything else — session
lifecycle, frame buffering, audio persistence, live-feed broadcast — is
real here so we can verify end-to-end transport first.

State is kept in-process (per backend container) keyed by user_id. For
multi-instance deployment we'd move this into Redis, but a single
Cloud Run instance is fine for the target workload.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import os
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from loguru import logger

from backend.config import settings
from backend.database import async_session_factory
from backend.models.capture_session import CaptureSession
from backend.services.capture import capture_service
from backend.shared.app_state import KEY_STREAM, TTL_STREAM, StreamState
from backend.shared.redis_client import get_redis
from backend.shared.websocket_manager import broadcast as ws_broadcast


# Default tuning — mirrors docs/functional_plan.md §2.
FRAME_BUFFER_WINDOW_SECONDS = 30          # trim frames older than this
FRAME_BUFFER_MAX_FRAMES = 60              # hard cap (~30s at 2fps)
LIVE_FEED_CHANNEL = "feed"                # websocket_manager channel name


# ---------------------------------------------------------------------------
# Per-source frame buffer — short rolling window used to attach image_refs
# to Memory rows created from audio chunks that arrived during the window.
# ---------------------------------------------------------------------------

@dataclass
class BufferedFrame:
    frame_b64: str
    ts: datetime


@dataclass
class FrameBuffer:
    source_id: str
    frames: deque[BufferedFrame] = field(default_factory=deque)

    def add(self, frame_b64: str, ts: datetime) -> None:
        self.frames.append(BufferedFrame(frame_b64=frame_b64, ts=ts))
        # Trim by count first (cheap), then by age.
        while len(self.frames) > FRAME_BUFFER_MAX_FRAMES:
            self.frames.popleft()
        cutoff = ts.timestamp() - FRAME_BUFFER_WINDOW_SECONDS
        while self.frames and self.frames[0].ts.timestamp() < cutoff:
            self.frames.popleft()

    def snapshot(self, window_seconds: float) -> list[BufferedFrame]:
        if not self.frames:
            return []
        latest_ts = self.frames[-1].ts.timestamp()
        cutoff = latest_ts - window_seconds
        return [f for f in self.frames if f.ts.timestamp() >= cutoff]


# ---------------------------------------------------------------------------
# Per-user capture context — one active CaptureSession + per-source buffers
# ---------------------------------------------------------------------------

@dataclass
class CaptureContext:
    user_id: str
    session_id: str
    started_at: datetime
    primary_source_id: Optional[str] = None
    buffers: dict[str, FrameBuffer] = field(default_factory=dict)

    def buffer_for(self, source_id: str) -> FrameBuffer:
        buf = self.buffers.get(source_id)
        if buf is None:
            buf = FrameBuffer(source_id=source_id)
            self.buffers[source_id] = buf
        return buf


# In-process registry of open capture contexts, keyed by user_id.
_contexts: dict[str, CaptureContext] = {}
_contexts_lock = asyncio.Lock()


# ---------------------------------------------------------------------------
# Audio persistence
# ---------------------------------------------------------------------------

def _audio_dir_for_session(session_id: str) -> Path:
    base = Path(settings.upload_dir) / "audio" / session_id
    base.mkdir(parents=True, exist_ok=True)
    return base


def _audio_path(session_id: str, ts: datetime, ext: str = "webm") -> Path:
    safe_ts = ts.strftime("%Y%m%dT%H%M%S_%f")
    return _audio_dir_for_session(session_id) / f"{safe_ts}.{ext}"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def open_context(
    user_id: str,
    primary_source_id: Optional[str] = None,
    trigger: str = "live_camera",
    place_name: Optional[str] = None,
    gps_lat: Optional[float] = None,
    gps_lng: Optional[float] = None,
) -> CaptureContext:
    """Open (or replace) the per-user live capture context.

    Creates a CaptureSession DB row with trigger='live_camera' by default
    (see docs/functional_plan.md §2 — one CaptureSession per Go Live press).
    If a context already exists for this user, it is closed first so we
    never have two live sessions for the same user.
    """
    async with _contexts_lock:
        existing = _contexts.get(user_id)
        if existing is not None:
            await _close_context_locked(existing, status="stored")

        async with async_session_factory() as db:
            session = await capture_service.create_session(
                db,
                user_id=user_id,
                trigger=trigger,
                status="recording",
                source_id=primary_source_id,
                place_name=place_name,
                gps_lat=gps_lat,
                gps_lng=gps_lng,
            )

        ctx = CaptureContext(
            user_id=user_id,
            session_id=session.id,
            started_at=datetime.now(timezone.utc),
            primary_source_id=primary_source_id,
        )
        _contexts[user_id] = ctx
        logger.info(
            "capture_session_manager.open_context user={} session={} source={}",
            user_id, ctx.session_id, primary_source_id,
        )
        return ctx


async def close_context(user_id: str, *, status: str = "stored") -> None:
    async with _contexts_lock:
        ctx = _contexts.pop(user_id, None)
        if ctx is None:
            return
        await _close_context_locked(ctx, status=status)


async def _close_context_locked(ctx: CaptureContext, *, status: str) -> None:
    try:
        async with async_session_factory() as db:
            await capture_service.transition_session(db, ctx.session_id, status)
    except Exception as exc:
        logger.warning(
            "capture_session_manager: failed to transition session {} to {}: {}",
            ctx.session_id, status, exc,
        )
    logger.info(
        "capture_session_manager.close_context user={} session={} status={}",
        ctx.user_id, ctx.session_id, status,
    )


def get_context(user_id: str) -> Optional[CaptureContext]:
    return _contexts.get(user_id)


def get_frames_in_window(
    user_id: str, source_id: str, window_seconds: float
) -> list[BufferedFrame]:
    """Return frames from the per-source buffer within the last N seconds.

    Used by the memory arm (W4) to attach image_refs to a Memory built
    from an audio chunk that arrived during that window.
    """
    ctx = _contexts.get(user_id)
    if ctx is None:
        return []
    buf = ctx.buffers.get(source_id)
    if buf is None:
        return []
    return buf.snapshot(window_seconds)


# ---------------------------------------------------------------------------
# Inbound handlers — called by /ws/capture for every routed message
# ---------------------------------------------------------------------------

async def on_video_frame(
    user_id: str,
    source_id: str,
    frame_b64: str,
    ts: Optional[datetime] = None,
) -> None:
    ctx = _contexts.get(user_id)
    if ctx is None:
        logger.debug(
            "capture_session_manager.on_video_frame dropped: no active context user={}",
            user_id,
        )
        return
    now = ts or datetime.now(timezone.utc)

    # 1. Buffer the frame so the memory arm can attach it later.
    ctx.buffer_for(source_id).add(frame_b64, now)

    # 2. Write StreamState to Redis (TTL 5 min) and broadcast to /ws/feed.
    try:
        redis = get_redis()
        stream_state: StreamState = {
            "source_id": source_id,
            "last_frame_b64": frame_b64,
            "last_analysis": None,
            "last_significant_at": None,
            "observation_history": [],
        }
        await redis.setex(
            f"{KEY_STREAM}:{source_id}",
            TTL_STREAM,
            json.dumps(stream_state),
        )
    except Exception as exc:
        logger.debug("capture_session_manager: redis stream write failed: {}", exc)

    try:
        await ws_broadcast(
            user_id,
            LIVE_FEED_CHANNEL,
            {
                "type": "live_feed_update",
                "camera_id": source_id,
                "source_id": source_id,
                "frame_b64": frame_b64,
                "analysis": None,
                "timestamp": now.isoformat(),
            },
        )
    except Exception as exc:
        logger.debug("capture_session_manager: ws feed broadcast failed: {}", exc)

    # 3. Monitoring arm — W5 wires the real monitoring_graph invocation.
    await _invoke_monitoring_arm_stub(ctx, source_id, frame_b64, now)


async def on_audio_chunk(
    user_id: str,
    source_id: str,
    audio_b64: str,
    duration_ms: Optional[int] = None,
    mime_type: str = "audio/webm",
    ts: Optional[datetime] = None,
) -> Optional[Path]:
    """Persist an audio chunk to disk and dispatch to the memory arm.

    Returns the file path the audio was written to (useful for tests).
    """
    ctx = _contexts.get(user_id)
    if ctx is None:
        logger.debug(
            "capture_session_manager.on_audio_chunk dropped: no active context user={}",
            user_id,
        )
        return None

    try:
        audio_bytes = base64.b64decode(audio_b64, validate=True)
    except (ValueError, binascii.Error) as exc:
        logger.warning("capture_session_manager: bad base64 audio_chunk: {}", exc)
        return None

    now = ts or datetime.now(timezone.utc)
    ext = _ext_for_mime(mime_type)
    path = _audio_path(ctx.session_id, now, ext)
    try:
        await asyncio.to_thread(_write_bytes, path, audio_bytes)
    except OSError as exc:
        logger.error(
            "capture_session_manager: failed to write audio chunk: {}", exc
        )
        return None

    logger.info(
        "capture_session_manager.on_audio_chunk user={} session={} source={} bytes={} duration_ms={} path={}",
        user_id, ctx.session_id, source_id, len(audio_bytes), duration_ms, path,
    )

    # Memory arm — W4 replaces this stub with the real triage + pipeline call.
    await _invoke_memory_arm_stub(
        ctx, source_id, path, duration_ms=duration_ms, ts=now
    )
    return path


def _write_bytes(path: Path, data: bytes) -> None:
    with open(path, "wb") as f:
        f.write(data)


_MIME_EXT = {
    "audio/webm": "webm",
    "audio/webm;codecs=opus": "webm",
    "audio/ogg": "ogg",
    "audio/ogg;codecs=opus": "ogg",
    "audio/mp4": "m4a",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/pcm": "pcm",
}


def _ext_for_mime(mime: str) -> str:
    base = (mime or "").lower().strip()
    if base in _MIME_EXT:
        return _MIME_EXT[base]
    # tolerate "audio/webm;codecs=..." style
    head = base.split(";")[0].strip()
    return _MIME_EXT.get(head, "bin")


# ---------------------------------------------------------------------------
# Stubs — replaced in later W-steps
# ---------------------------------------------------------------------------

async def _invoke_memory_arm_stub(
    ctx: CaptureContext,
    source_id: str,
    audio_path: Path,
    duration_ms: Optional[int],
    ts: datetime,
) -> None:
    # W4 will:
    #   - run triage_graph on (audio_path, window frames from buffer)
    #   - if tier in {1, 2}: pipeline.process_audio(audio_path) with source_id
    #   - create Memory row under ctx.session_id, attach image_refs
    #   - fire proactive_agent.on_new_capture (W7/F8)
    logger.debug(
        "memory_arm[STUB] user={} session={} source={} audio={} window_frames={}",
        ctx.user_id, ctx.session_id, source_id, audio_path,
        len(get_frames_in_window(ctx.user_id, source_id, 15.0)),
    )


async def _invoke_monitoring_arm_stub(
    ctx: CaptureContext,
    source_id: str,
    frame_b64: str,
    ts: datetime,
) -> None:
    # W5 will:
    #   - look up active monitoring tasks whose scope includes source_id
    #   - invoke monitoring_graph per task with this frame
    #   - share vision-analysis across tasks via a per-frame cache
    logger.debug(
        "monitoring_arm[STUB] user={} source={} frame_len={}",
        ctx.user_id, source_id, len(frame_b64),
    )
