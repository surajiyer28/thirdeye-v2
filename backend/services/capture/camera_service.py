"""Camera Service — manages IP-camera / webcam connections for V2.

Adapted from ThirdEye/backend/services/camera_service.py.

CRITICAL V2 design rule for _camera_worker:
  The worker loop does EXACTLY three things per frame:
    1. Capture frame from OpenCV
    2. Write frame to Redis StreamState (stream:{source_id})
    3. Invoke monitoring_graph for each active task in scope

  ALL surveillance logic (object detection, alerting, baseline tracking, etc.)
  lives inside the monitoring_graph, NOT in this worker.
"""
from __future__ import annotations

import asyncio
import base64
import json
from datetime import datetime, timezone
from io import BytesIO
from typing import Any

import cv2
import numpy as np
from loguru import logger
from PIL import Image

from backend.agents.monitoring_graph import run_monitoring_graph
from backend.config import settings
from backend.database import async_session_factory
from backend.shared.app_state import (
    KEY_MONITORING_TASKS,
    KEY_STREAM,
    TTL_STREAM,
    StreamState,
)
from backend.shared.redis_client import get_redis, get_state, set_state
from backend.shared.websocket_manager import broadcast as ws_broadcast


# ---------------------------------------------------------------------------
# Per-process registry of active camera workers
# ---------------------------------------------------------------------------
# { source_id: { "task": asyncio.Task, "stop_event": asyncio.Event, "cap": cv2.VideoCapture } }
_active_workers: dict[str, dict[str, Any]] = {}


# ---------------------------------------------------------------------------
# Frame encoding helper
# ---------------------------------------------------------------------------

def _frame_to_b64(frame: np.ndarray, quality: int = 75) -> str:
    """Encode an OpenCV BGR frame to a Base64 JPEG string."""
    frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    pil_img = Image.fromarray(frame_rgb)
    buf = BytesIO()
    pil_img.save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode("utf-8")


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------

async def _camera_worker(
    source_id: str,
    user_id: str,
    rtsp_url: str,
    capabilities: dict[str, Any],
    stop_event: asyncio.Event,
) -> None:
    """
    Main camera capture loop.  Three responsibilities only:
      1. Capture frame
      2. Write StreamState to Redis
      3. Invoke monitoring_graph per active task
    """
    # Open OpenCV capture in a thread to avoid blocking the event loop
    def _open_cap() -> cv2.VideoCapture | None:
        src: Any = rtsp_url
        if isinstance(src, str) and src.strip().lstrip("-").isdigit():
            src = int(src)
        cap = cv2.VideoCapture(src)
        if not cap.isOpened():
            return None
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        return cap

    cap: cv2.VideoCapture | None = await asyncio.to_thread(_open_cap)
    if cap is None:
        logger.error("camera_worker: failed to open source={}", source_id)
        return

    _active_workers[source_id]["cap"] = cap

    frame_interval = 1.0 / max(settings.camera_fps, 0.5)
    redis = get_redis()

    logger.info("camera_worker: started source={} user={}", source_id, user_id)

    try:
        while not stop_event.is_set():
            loop_start = asyncio.get_event_loop().time()

            # ------------------------------------------------------------------
            # Step 1 — Capture frame (blocking OpenCV call → offload to thread)
            # ------------------------------------------------------------------
            def _read() -> tuple[bool, np.ndarray | None]:
                ret, f = cap.read()
                return ret, f if ret else None

            ret, frame = await asyncio.to_thread(_read)

            if not ret or frame is None:
                logger.warning("camera_worker: read failed for source={} — retrying", source_id)
                await asyncio.sleep(1.0)
                continue

            frame_b64 = _frame_to_b64(frame)
            now_iso = datetime.now(timezone.utc).isoformat()

            # ------------------------------------------------------------------
            # Step 2 — Write StreamState to Redis (TTL 5 min)
            # ------------------------------------------------------------------
            stream_state: StreamState = {
                "source_id": source_id,
                "last_frame_b64": frame_b64,
                "last_analysis": None,          # VisionNode fills this inside the graph
                "last_significant_at": None,
                "observation_history": [],
            }
            await redis.setex(
                f"{KEY_STREAM}:{source_id}",
                TTL_STREAM,
                json.dumps(stream_state),
            )

            # ------------------------------------------------------------------
            # Step 2b — Broadcast the frame to the user's /ws/feed channel so
            # the frontend live view can render it.  Analysis is attached by
            # monitoring_graph to Redis; we forward whatever's currently known.
            # ------------------------------------------------------------------
            try:
                await ws_broadcast(
                    user_id,
                    "feed",
                    {
                        "type": "live_feed_update",
                        "camera_id": source_id,
                        "frame_b64": frame_b64,
                        "analysis": stream_state.get("last_analysis"),
                        "timestamp": now_iso,
                    },
                )
            except Exception as exc:
                logger.debug("camera_worker: feed broadcast failed for {}: {}", source_id, exc)

            # ------------------------------------------------------------------
            # Step 3 — Invoke monitoring_graph for each active task in scope.
            # Each graph invocation gets its OWN AsyncSession — AsyncSession
            # is not safe to share across concurrent coroutines.
            # ------------------------------------------------------------------
            active_task_ids = await _get_active_task_ids_for_source(user_id, source_id)
            if active_task_ids:
                async def _run_one(tid: str) -> None:
                    async with async_session_factory() as db:
                        await run_monitoring_graph(
                            task_id=tid,
                            user_id=user_id,
                            source_id=source_id,
                            source_capabilities=capabilities,
                            frame_b64=frame_b64,
                            db=db,
                        )

                await asyncio.gather(
                    *[_run_one(tid) for tid in active_task_ids],
                    return_exceptions=True,
                )

            # Maintain target FPS
            elapsed = asyncio.get_event_loop().time() - loop_start
            sleep_for = max(0.0, frame_interval - elapsed)
            await asyncio.sleep(sleep_for)

    except asyncio.CancelledError:
        logger.info("camera_worker: cancelled for source={}", source_id)
    except Exception as exc:
        logger.error("camera_worker: unhandled error for source={}: {}", source_id, exc)
    finally:
        cap.release()
        _active_workers.pop(source_id, None)
        logger.info("camera_worker: stopped source={}", source_id)


async def _get_active_task_ids_for_source(user_id: str, source_id: str) -> list[str]:
    """Return IDs of all active monitoring tasks whose scope includes source_id."""
    raw_tasks: dict[str, Any] | None = await get_state(KEY_MONITORING_TASKS, user_id)
    if not raw_tasks:
        return []

    result: list[str] = []
    for tid, task in raw_tasks.items():
        if task.get("status") != "active":
            continue
        scope = task.get("scope") or {}
        scope_type = scope.get("type", "all")
        if scope_type == "all":
            result.append(tid)
        elif scope_type == "specific":
            if source_id in (scope.get("source_ids") or []):
                result.append(tid)
        # "conditional" — treat as "all" for now; could be refined per task_type
        elif scope_type == "conditional":
            result.append(tid)

    return result


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def start_camera(
    source_id: str,
    user_id: str,
    rtsp_url: str,
    capabilities: dict[str, Any],
) -> bool:
    """Start a background camera worker for the given source."""
    if source_id in _active_workers:
        logger.warning("start_camera: worker already running for source={}", source_id)
        return False

    stop_event = asyncio.Event()
    task = asyncio.create_task(
        _camera_worker(source_id, user_id, rtsp_url, capabilities, stop_event),
        name=f"camera_worker_{source_id}",
    )
    _active_workers[source_id] = {"task": task, "stop_event": stop_event, "cap": None}
    logger.info("start_camera: launched worker for source={}", source_id)
    return True


async def stop_camera(source_id: str) -> bool:
    """Stop the background camera worker for the given source."""
    entry = _active_workers.get(source_id)
    if not entry:
        return False

    entry["stop_event"].set()
    try:
        await asyncio.wait_for(entry["task"], timeout=5.0)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        entry["task"].cancel()

    _active_workers.pop(source_id, None)
    logger.info("stop_camera: stopped source={}", source_id)
    return True


async def stop_all_cameras() -> None:
    """Stop all active camera workers (called on app shutdown)."""
    source_ids = list(_active_workers.keys())
    await asyncio.gather(*[stop_camera(sid) for sid in source_ids], return_exceptions=True)


def is_camera_active(source_id: str) -> bool:
    return source_id in _active_workers


def get_active_source_ids() -> list[str]:
    return list(_active_workers.keys())


async def test_source(rtsp_url: str) -> bool:
    """Test whether an RTSP/webcam URL can be opened."""
    def _try_open() -> bool:
        src: Any = rtsp_url
        if isinstance(src, str) and src.strip().lstrip("-").isdigit():
            src = int(src)
        cap = cv2.VideoCapture(src)
        ok = cap.isOpened()
        cap.release()
        return ok

    return await asyncio.to_thread(_try_open)
