"""Capture router — audio, video, image uploads + VAD record start/stop.

Adapted from recall-ai/recallai/app/api/v1/endpoints/capture.py.
Changes in V2:
  - All endpoints require JWT (get_current_active_user dependency)
  - user_id from JWT threaded into session + memory creation
  - source_id accepted from request body
  - Source capabilities looked up from DB to inform pipeline
  - Triage graph runs as first step of every background task
  - Pipeline routing decision (from triage) determines which stages execute
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import get_db
from backend.models.source import Source
from backend.models.user import User
from backend.schemas.capture import (
    CaptureSessionList,
    CaptureSessionOut,
    ProcessingQueueJobOut,
    RecordStartResponse,
    UploadResponse,
)
from backend.services.auth.dependencies import get_current_active_user
from backend.services.capture import capture_service
from backend.services.capture.pipeline import run_pipeline, _DEFAULT_CAPABILITIES
from backend.agents.triage_graph import run_triage
from backend.shared.app_state import SourceCapabilities
from backend.shared.file_handling import save_upload, save_image_upload

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/capture", tags=["capture"])


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

async def _get_source_capabilities(
    db: AsyncSession, source_id: Optional[str], user_id: str
) -> SourceCapabilities:
    """Load capabilities from DB. Falls back to phone defaults if not found."""
    if not source_id:
        return _DEFAULT_CAPABILITIES

    result = await db.execute(
        select(Source).where(Source.id == source_id, Source.user_id == user_id)
    )
    source = result.scalar_one_or_none()
    if source and source.capabilities:
        return source.capabilities  # type: ignore[return-value]

    return _DEFAULT_CAPABILITIES


async def _run_triage_then_pipeline(
    session_id: str,
    user_id: str,
    source_id: Optional[str],
    media_type: str,
    payload_path: str,
    capabilities: SourceCapabilities,
    raw_content_extra: dict,
) -> None:
    """
    Background task: run triage graph then dispatch to pipeline.
    Triage determines routing_decision; pipeline respects it.
    """
    from backend.database import async_session_factory

    async with async_session_factory() as db:
        try:
            raw_content = {
                "type": media_type,
                "path": payload_path,
                **raw_content_extra,
            }

            triage_result = await run_triage(
                session_id=session_id,
                user_id=user_id,
                source_id=source_id or "",
                source_capabilities=capabilities,
                raw_content=raw_content,
            )

            routing = triage_result.get("routing_decision", "full_pipeline")
            tier = triage_result.get("tier", 2)

            # Update the memory record with triage tier
            from backend.models.memory import Memory
            from sqlalchemy import select as sa_select
            mem_q = await db.execute(
                sa_select(Memory).where(Memory.session_id == session_id).limit(1)
            )
            memory = mem_q.scalar_one_or_none()
            if memory:
                memory.tier = tier
                await db.commit()

            if routing == "discard":
                logger.info(
                    "Triage: discarding session %s (tier %d, reasons: %s)",
                    session_id, tier, triage_result.get("tier_reasons"),
                )
                from backend.services.capture.capture_service import transition_session
                from backend.models.capture_session import CaptureSession
                cs = await db.get(CaptureSession, session_id)
                if cs and cs.status == "processing":
                    cs.status = "stored"
                    from datetime import datetime, timezone
                    cs.ended_at = datetime.now(timezone.utc)
                    await db.commit()
                return

            await run_pipeline(
                db=db,
                session_id=session_id,
                media_type=media_type,
                payload_path=payload_path,
                user_id=user_id,
                source_id=source_id,
                capabilities=capabilities,
            )

        except Exception as e:
            logger.error(
                "Background pipeline failed for session %s: %s", session_id, e
            )


# ---------------------------------------------------------------------------
# Upload endpoints
# ---------------------------------------------------------------------------

@router.post("/upload/audio", response_model=UploadResponse)
async def upload_audio(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    source_id: Optional[str] = Form(None),
    place_name: Optional[str] = Form(None),
    gps_lat: Optional[float] = Form(None),
    gps_lng: Optional[float] = Form(None),
    source_device: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    session = await capture_service.create_session(
        db,
        user_id=current_user.id,
        trigger="manual_upload",
        status="processing",
        source_id=source_id,
        place_name=place_name,
        gps_lat=gps_lat,
        gps_lng=gps_lng,
        source_device=source_device,
    )

    try:
        filepath = await save_upload(file, "audio", session.id)
    except ValueError as e:
        raise HTTPException(status_code=415, detail=str(e))

    source_type = None
    if source_id:
        res = await db.execute(
            select(Source).where(Source.id == source_id, Source.user_id == current_user.id)
        )
        src = res.scalar_one_or_none()
        source_type = src.source_type if src else None

    await capture_service.create_memory_for_session(
        db,
        session_id=session.id,
        user_id=current_user.id,
        source_id=source_id,
        source_type=source_type,
        capture_trigger="manual_upload",
    )

    job_types = ["whisper", "embedding", "ner", "summarise"]
    jobs = await capture_service.enqueue_jobs(
        db, session.id, job_types, payload_path=filepath
    )

    capabilities = await _get_source_capabilities(db, source_id, current_user.id)
    raw_extra = {}
    if gps_lat is not None:
        raw_extra["gps_lat"] = gps_lat
    if gps_lng is not None:
        raw_extra["gps_lng"] = gps_lng

    background_tasks.add_task(
        _run_triage_then_pipeline,
        session.id, current_user.id, source_id,
        "audio", filepath, capabilities, raw_extra,
    )

    return UploadResponse(
        session_id=session.id,
        status="processing",
        message="Audio uploaded. Triage + pipeline started.",
        jobs_queued=[j.job_type for j in jobs],
    )


@router.post("/upload/video", response_model=UploadResponse)
async def upload_video(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    source_id: Optional[str] = Form(None),
    place_name: Optional[str] = Form(None),
    gps_lat: Optional[float] = Form(None),
    gps_lng: Optional[float] = Form(None),
    source_device: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    session = await capture_service.create_session(
        db,
        user_id=current_user.id,
        trigger="manual_upload",
        status="processing",
        source_id=source_id,
        place_name=place_name,
        gps_lat=gps_lat,
        gps_lng=gps_lng,
        source_device=source_device,
    )

    try:
        filepath = await save_upload(file, "video", session.id)
    except ValueError as e:
        raise HTTPException(status_code=415, detail=str(e))

    source_type = None
    if source_id:
        res = await db.execute(
            select(Source).where(Source.id == source_id, Source.user_id == current_user.id)
        )
        src = res.scalar_one_or_none()
        source_type = src.source_type if src else None

    await capture_service.create_memory_for_session(
        db,
        session_id=session.id,
        user_id=current_user.id,
        source_id=source_id,
        source_type=source_type,
        capture_trigger="manual_upload",
    )

    job_types = ["frame_extract", "embedding", "ner", "summarise"]
    jobs = await capture_service.enqueue_jobs(
        db, session.id, job_types, payload_path=filepath
    )

    capabilities = await _get_source_capabilities(db, source_id, current_user.id)
    raw_extra: dict = {}
    if gps_lat is not None:
        raw_extra["gps_lat"] = gps_lat
    if gps_lng is not None:
        raw_extra["gps_lng"] = gps_lng

    background_tasks.add_task(
        _run_triage_then_pipeline,
        session.id, current_user.id, source_id,
        "video", filepath, capabilities, raw_extra,
    )

    return UploadResponse(
        session_id=session.id,
        status="processing",
        message="Video uploaded. Triage + pipeline started.",
        jobs_queued=[j.job_type for j in jobs],
    )


@router.post("/upload/image", response_model=UploadResponse)
async def upload_images(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    source_id: Optional[str] = Form(None),
    place_name: Optional[str] = Form(None),
    gps_lat: Optional[float] = Form(None),
    gps_lng: Optional[float] = Form(None),
    source_device: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    session = await capture_service.create_session(
        db,
        user_id=current_user.id,
        trigger="manual_upload",
        status="processing",
        source_id=source_id,
        place_name=place_name,
        gps_lat=gps_lat,
        gps_lng=gps_lng,
        source_device=source_device,
    )

    saved_paths = []
    for i, f in enumerate(files):
        try:
            path = await save_image_upload(f, session.id, i)
            saved_paths.append(path)
        except ValueError as e:
            raise HTTPException(status_code=415, detail=str(e))

    source_type = None
    if source_id:
        res = await db.execute(
            select(Source).where(Source.id == source_id, Source.user_id == current_user.id)
        )
        src = res.scalar_one_or_none()
        source_type = src.source_type if src else None

    await capture_service.create_memory_for_session(
        db,
        session_id=session.id,
        user_id=current_user.id,
        source_id=source_id,
        source_type=source_type,
        capture_trigger="manual_upload",
        image_refs={"paths": saved_paths},
    )

    job_types = ["ocr", "embedding", "ner"]
    jobs = await capture_service.enqueue_jobs(
        db, session.id, job_types,
        payload_path=saved_paths[0] if saved_paths else None,
    )

    capabilities = await _get_source_capabilities(db, source_id, current_user.id)
    raw_extra: dict = {}
    if gps_lat is not None:
        raw_extra["gps_lat"] = gps_lat
    if gps_lng is not None:
        raw_extra["gps_lng"] = gps_lng

    first_path = saved_paths[0] if saved_paths else ""
    background_tasks.add_task(
        _run_triage_then_pipeline,
        session.id, current_user.id, source_id,
        "image", first_path, capabilities, raw_extra,
    )

    return UploadResponse(
        session_id=session.id,
        status="processing",
        message=f"{len(saved_paths)} image(s) uploaded. Triage + pipeline started.",
        jobs_queued=[j.job_type for j in jobs],
    )


# ---------------------------------------------------------------------------
# VAD record start / stop
# ---------------------------------------------------------------------------

# Per-user active session tracking (lightweight in-memory; Redis in Phase 4)
_active_sessions: dict[str, str] = {}   # user_id → session_id


@router.post("/record/start", response_model=RecordStartResponse)
async def start_recording(
    source_id: Optional[str] = None,
    place_name: Optional[str] = None,
    gps_lat: Optional[float] = None,
    gps_lng: Optional[float] = None,
    source_device: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if current_user.id in _active_sessions:
        raise HTTPException(
            status_code=409,
            detail=f"A recording is already active: {_active_sessions[current_user.id]}",
        )

    session = await capture_service.create_session(
        db,
        user_id=current_user.id,
        trigger="vad",
        status="recording",
        source_id=source_id,
        place_name=place_name,
        gps_lat=gps_lat,
        gps_lng=gps_lng,
        source_device=source_device,
    )
    _active_sessions[current_user.id] = session.id
    return RecordStartResponse(session_id=session.id, status="recording")


@router.post("/record/stop/{session_id}", response_model=UploadResponse)
async def stop_recording(
    session_id: str,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    session = await capture_service.get_session(db, session_id, user_id=current_user.id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.status != "recording":
        raise HTTPException(
            status_code=400, detail=f"Session is '{session.status}', not 'recording'"
        )

    try:
        filepath = await save_upload(file, "audio", session.id)
    except ValueError as e:
        raise HTTPException(status_code=415, detail=str(e))

    await capture_service.transition_session(db, session_id, "processing")
    _active_sessions.pop(current_user.id, None)

    source_type = None
    if session.source_id:
        res = await db.execute(
            select(Source).where(Source.id == session.source_id, Source.user_id == current_user.id)
        )
        src = res.scalar_one_or_none()
        source_type = src.source_type if src else None

    await capture_service.create_memory_for_session(
        db,
        session_id=session.id,
        user_id=current_user.id,
        source_id=session.source_id,
        source_type=source_type,
        capture_trigger="vad",
    )

    job_types = ["whisper", "embedding", "ner", "summarise"]
    jobs = await capture_service.enqueue_jobs(
        db, session.id, job_types, payload_path=filepath
    )

    capabilities = await _get_source_capabilities(db, session.source_id, current_user.id)
    raw_extra: dict = {}
    if session.gps_lat is not None:
        raw_extra["gps_lat"] = session.gps_lat
    if session.gps_lng is not None:
        raw_extra["gps_lng"] = session.gps_lng

    background_tasks.add_task(
        _run_triage_then_pipeline,
        session.id, current_user.id, session.source_id,
        "audio", filepath, capabilities, raw_extra,
    )

    return UploadResponse(
        session_id=session.id,
        status="processing",
        message="Recording stopped. Triage + pipeline started.",
        jobs_queued=[j.job_type for j in jobs],
    )


# ---------------------------------------------------------------------------
# Session list / detail
# ---------------------------------------------------------------------------

@router.get("/sessions", response_model=CaptureSessionList)
async def list_sessions(
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    sessions, total = await capture_service.list_sessions(
        db, user_id=current_user.id, limit=limit, offset=offset
    )
    return CaptureSessionList(
        sessions=[CaptureSessionOut.model_validate(s) for s in sessions],
        total=total,
    )


@router.get("/sessions/{session_id}", response_model=CaptureSessionOut)
async def get_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    session = await capture_service.get_session(db, session_id, user_id=current_user.id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return CaptureSessionOut.model_validate(session)


@router.get("/sessions/{session_id}/jobs", response_model=list[ProcessingQueueJobOut])
async def get_session_jobs(
    session_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    # Verify ownership
    session = await capture_service.get_session(db, session_id, user_id=current_user.id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    jobs = await capture_service.get_queue_jobs(db, session_id=session_id)
    return [ProcessingQueueJobOut.model_validate(j) for j in jobs]
