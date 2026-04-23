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
import hashlib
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
from backend.shared.redis_client import get_redis, get_state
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

# Module-level hard refs so fire-and-forget proactive-agent tasks aren't
# garbage-collected before they finish. Tasks self-remove in their
# done-callback (see _memory_arm_worker).
_proactive_tasks: set[asyncio.Task] = set()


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
    """Dispatch one audio chunk through triage + pipeline.

    Fire-and-forget — we do not block on_audio_chunk (and therefore the
    /ws/capture ack) on heavy work like Whisper or Claude calls. Errors
    surface in backend logs only.
    """
    asyncio.create_task(
        _memory_arm_worker(
            user_id=ctx.user_id,
            parent_session_id=ctx.session_id,
            source_id=source_id,
            audio_path=audio_path,
            duration_ms=duration_ms,
            ts=ts,
        )
    )


async def _memory_arm_worker(
    user_id: str,
    parent_session_id: str,
    source_id: str,
    audio_path: Path,
    duration_ms: Optional[int],
    ts: datetime,
) -> None:
    """Background worker that runs the memory arm for one audio chunk.

    Design: each audio chunk becomes its own `CaptureSession` (trigger='vad')
    with one Memory row and four processing_queue jobs (whisper / embedding /
    ner / summarise). This keeps the RecallAI pipeline assumption of
    one-memory-per-session intact without mutating the parent 'live_camera'
    session that the /ws/capture handler owns.

    Image refs are pulled from the FrameBuffer snapshot (per-source, last
    audio-chunk window) and attached before the embeddings are computed so
    the summariser has useful context.
    """
    from backend.database import async_session_factory
    from backend.models.capture_session import CaptureSession
    from backend.models.memory import Memory
    from backend.services.capture import capture_service
    from backend.services.capture.pipeline import run_pipeline
    from backend.agents.triage_graph import run_triage
    from backend.shared.app_state import SourceCapabilities

    window_seconds = max((duration_ms or 0) / 1000.0, 5.0) + 2.0
    frames = get_frames_in_window(user_id, source_id, window_seconds)
    image_refs = _image_refs_from_frames(frames)

    capabilities: SourceCapabilities = {
        "has_audio": True,
        "has_video": bool(frames),
        "is_mobile": False,
        "is_wearable": False,
        "pov": "first_person",
        "fixed_location": None,
    }

    try:
        async with async_session_factory() as db:
            # -------- 1. per-chunk CaptureSession --------
            parent = await db.get(CaptureSession, parent_session_id)
            session = await capture_service.create_session(
                db,
                user_id=user_id,
                trigger="vad",
                status="processing",
                source_id=source_id,
                place_name=parent.place_name if parent else None,
                gps_lat=parent.gps_lat if parent else None,
                gps_lng=parent.gps_lng if parent else None,
                source_device="live_camera",
            )

            # -------- 2. Memory row + queue jobs --------
            await capture_service.create_memory_for_session(
                db,
                session_id=session.id,
                user_id=user_id,
                source_id=source_id,
                source_type="phone",
                capture_trigger="vad",
            )
            if image_refs:
                mem = await _get_session_memory(db, session.id)
                if mem is not None:
                    mem.image_refs = image_refs
                    await db.commit()

            await capture_service.enqueue_jobs(
                db,
                session.id,
                ["whisper", "embedding", "ner", "summarise"],
                payload_path=str(audio_path),
            )

            # -------- 3. Triage gate --------
            raw_content = {
                "type": "audio",
                "path": str(audio_path),
                "duration_ms": duration_ms,
                "source_id": source_id,
                "frame_count": len(frames),
            }
            triage_result = await run_triage(
                session_id=session.id,
                user_id=user_id,
                source_id=source_id,
                source_capabilities=capabilities,
                raw_content=raw_content,
            )
            tier = triage_result.get("tier", 2)
            routing = triage_result.get("routing_decision", "full_pipeline")

            mem = await _get_session_memory(db, session.id)
            if mem is not None:
                mem.tier = tier
                await db.commit()

            if routing == "discard":
                logger.info(
                    "memory_arm: session={} discarded (tier={} reasons={})",
                    session.id, tier, triage_result.get("tier_reasons"),
                )
                session.status = "stored"
                session.ended_at = datetime.now(timezone.utc)
                await db.commit()
                # Remove the disk file for Tier 3 / discarded chunks so we
                # don't hoard silence. Best-effort.
                try:
                    audio_path.unlink(missing_ok=True)
                except Exception:
                    pass
                return

            # -------- 4. Real pipeline --------
            logger.info(
                "memory_arm: running pipeline for session={} tier={} routing={} frames={}",
                session.id, tier, routing, len(frames),
            )
            await run_pipeline(
                db=db,
                session_id=session.id,
                media_type="audio",
                payload_path=str(audio_path),
                user_id=user_id,
                source_id=source_id,
                capabilities=capabilities,
            )

            # -------- 5. Proactive Notification Agent (F8 / W7) --------
            # Fire-and-forget: the proactive agent inspects pending action
            # items + similar past memories and maybe emits a Notification.
            # Never awaited — heavy Claude + hybrid_search work must not
            # block the memory arm's return path.
            mem_final = await _get_session_memory(db, session.id)
            if mem_final is not None and mem_final.tier != 3:
                from backend.services.notification.proactive_agent import (
                    on_new_capture,
                )
                task = asyncio.create_task(
                    on_new_capture(user_id=user_id, memory_id=mem_final.id)
                )
                # Keep a reference so the task isn't GC'd mid-flight.
                _proactive_tasks.add(task)
                task.add_done_callback(_proactive_tasks.discard)

    except Exception as exc:  # pragma: no cover — log-only
        logger.exception(
            "memory_arm: worker crashed user={} parent={} audio={}: {}",
            user_id, parent_session_id, audio_path, exc,
        )


def _image_refs_from_frames(frames: list[BufferedFrame]) -> Optional[dict]:
    """Compact snapshot of buffered frames suitable to drop into memory.image_refs.

    We keep the count and the earliest/latest timestamps plus the base64 of
    the first and last frames. The middle frames are dropped to keep the
    JSON column small — ~60 KiB ceiling per Memory row.
    """
    if not frames:
        return None
    sampled: list[dict] = []
    for idx in sorted({0, len(frames) - 1}):
        f = frames[idx]
        sampled.append({
            "ts": f.ts.isoformat(),
            "frame_b64": f.frame_b64,
        })
    return {
        "count": len(frames),
        "first_ts": frames[0].ts.isoformat(),
        "last_ts": frames[-1].ts.isoformat(),
        "samples": sampled,
    }


async def _get_session_memory(db, session_id: str):
    """Return the first Memory attached to a session (there is only ever one)."""
    from sqlalchemy import select
    from backend.models.memory import Memory

    result = await db.execute(
        select(Memory).where(Memory.session_id == session_id).limit(1)
    )
    return result.scalar_one_or_none()


async def _invoke_monitoring_arm_stub(
    ctx: CaptureContext,
    source_id: str,
    frame_b64: str,
    ts: datetime,
) -> None:
    """Dispatch one frame through the monitoring graph for each active task.

    Fire-and-forget so that /ws/capture acks stay fast. All heavy lifting
    (Gemini vision, Claude reasoning, alert dispatch) runs here in the
    background worker.
    """
    logger.info(
        "monitoring_arm: dispatch user={} source={} frame_len={}",
        ctx.user_id, source_id, len(frame_b64),
    )
    task = asyncio.create_task(
        _monitoring_arm_worker(
            user_id=ctx.user_id,
            source_id=source_id,
            frame_b64=frame_b64,
            capabilities=_source_caps_hint(ctx, source_id),
            ts=ts,
        )
    )
    # Keep a reference so the task isn't garbage-collected mid-run.
    ctx.buffers.setdefault("__pending", FrameBuffer(source_id="__pending"))
    ctx._pending_tasks = getattr(ctx, "_pending_tasks", set())  # type: ignore[attr-defined]
    ctx._pending_tasks.add(task)  # type: ignore[attr-defined]
    task.add_done_callback(ctx._pending_tasks.discard)  # type: ignore[attr-defined]


def _source_caps_hint(ctx: CaptureContext, source_id: str) -> dict:
    """Best-effort capability dict for monitoring_graph.

    The live browser source has audio + video + first-person POV; we don't
    need DB access for the hint since monitoring_graph only reads has_video.
    """
    return {
        "has_audio": True,
        "has_video": True,
        "is_mobile": False,
        "is_wearable": False,
        "pov": "first_person",
        "fixed_location": None,
    }


async def _monitoring_arm_worker(
    user_id: str,
    source_id: str,
    frame_b64: str,
    capabilities: dict,
    ts: datetime,
) -> None:
    """Run the monitoring graph for every active task covering this source.

    Cost control (plan §2): call Gemini ONCE per frame and share the
    analysis across all task graphs so N active tasks cost 1× Gemini,
    not N×. Identical-frame deduplication happens at the outer layer
    (we don't analyse if the same hash ran within the last 30s).
    """
    from backend.database import async_session_factory
    from backend.services.capture.camera_service import (
        _get_active_task_ids_for_source,
    )
    from backend.agents.monitoring_graph import run_monitoring_graph
    from backend.agents.nodes.vision_node import vision_node
    from backend.shared.app_state import MonitoringState

    try:
        task_ids = await _get_active_task_ids_for_source(user_id, source_id)
        logger.info(
            "monitoring_arm: worker started user={} source={} active_tasks={}",
            user_id, source_id, len(task_ids),
        )
        if not task_ids:
            return

        # Gather target strings from each active task so the shared Gemini
        # call knows what to look for. Without this the prompt is a generic
        # scene analysis and query_match stays False.
        from backend.shared.app_state import KEY_MONITORING_TASKS
        raw_tasks_all = await get_state(KEY_MONITORING_TASKS, user_id) or {}
        targets: list[str] = []
        for tid in task_ids:
            pt = (raw_tasks_all.get(tid) or {}).get("parsed_task") or {}
            target = pt.get("target")
            if target and target not in targets:
                targets.append(target)
        user_query_combined = " or ".join(targets) if targets else None

        # -------- Frame-level dedup: skip if same hash analysed recently. --------
        frame_hash = hashlib.sha256(frame_b64.encode()).hexdigest()[:16]
        cache_key = f"vision_cache:{source_id}:{frame_hash}"
        redis = get_redis()
        cached = await redis.get(cache_key)
        shared_analysis: dict | None = None
        if cached:
            try:
                shared_analysis = json.loads(cached)
            except Exception:
                shared_analysis = None

        # -------- One Gemini call for the frame, shared across tasks. --------
        if shared_analysis is None:
            try:
                seed_state: MonitoringState = {  # type: ignore[typeddict-item]
                    "task_id": "_shared_",
                    "user_id": user_id,
                    "source_id": source_id,
                    "source_capabilities": capabilities,  # type: ignore[typeddict-item]
                    "frame_b64": frame_b64,
                    "skip": False,
                    "current_analysis": None,
                    # Synthesised so vision_node has a target to ask about.
                    "task_state": {  # type: ignore[typeddict-item]
                        "parsed_task": {"target": user_query_combined},
                    },
                }
                logger.info(
                    "monitoring_arm: calling Gemini vision user={} source={} hash={}",
                    user_id, source_id, frame_hash,
                )
                out = await vision_node(seed_state)
                shared_analysis = out.get("current_analysis")
                logger.info(
                    "monitoring_arm: vision result user={} source={} "
                    "query_match={} query_confidence={} detections={}",
                    user_id, source_id,
                    (shared_analysis or {}).get("query_match"),
                    (shared_analysis or {}).get("query_confidence"),
                    len((shared_analysis or {}).get("detections", [])),
                )
                if shared_analysis:
                    await redis.setex(cache_key, 30, json.dumps(shared_analysis))
            except Exception as exc:
                logger.exception("monitoring_arm: shared vision failed: {}", exc)

        # -------- Fan out per active task. --------
        async def _run_one(task_id: str) -> None:
            async with async_session_factory() as db:
                # Pre-seed current_analysis so vision_node inside the graph
                # short-circuits instead of re-calling Gemini.
                await run_monitoring_graph(
                    task_id=task_id,
                    user_id=user_id,
                    source_id=source_id,
                    source_capabilities=capabilities,
                    frame_b64=frame_b64,
                    db=db,
                    shared_analysis=shared_analysis,
                )

        results = await asyncio.gather(
            *[_run_one(tid) for tid in task_ids],
            return_exceptions=True,
        )
        for tid, result in zip(task_ids, results):
            if isinstance(result, Exception):
                logger.warning(
                    "monitoring_arm: task {} graph failed: {!r}", tid, result
                )
        logger.info(
            "monitoring_arm: finished user={} source={} tasks={} analysis_keys={}",
            user_id, source_id, len(task_ids),
            list(shared_analysis.keys()) if shared_analysis else None,
        )

    except Exception as exc:  # pragma: no cover — log-only
        logger.exception(
            "monitoring_arm: worker crashed user={} source={}: {}",
            user_id, source_id, exc,
        )
