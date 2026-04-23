"""Capture service — session and memory lifecycle helpers.

Adapted from recall-ai/recallai/app/services/capture_service.py.
Changes in V2:
  - user_id and source_id added to create_session and create_memory_for_session
  - list_sessions scoped to user_id
  - Import paths updated to backend.*
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.capture_session import CaptureSession
from backend.models.memory import Memory
from backend.models.processing_queue import ProcessingQueueJob

VALID_TRANSITIONS = {
    # Streaming design (V2): per-chunk pipeline work happens during recording,
    # so Stop Live goes straight to 'stored'. The 'processing' intermediate
    # stays valid for the upload-file endpoints which do the work after the
    # session closes.
    "recording": {"processing", "stored", "failed"},
    "processing": {"stored", "failed"},
    "stored": set(),
    "failed": {"processing"},
}


async def create_session(
    db: AsyncSession,
    user_id: str,
    trigger: str,
    status: str = "recording",
    source_id: Optional[str] = None,
    place_name: Optional[str] = None,
    gps_lat: Optional[float] = None,
    gps_lng: Optional[float] = None,
    source_device: Optional[str] = None,
) -> CaptureSession:
    session = CaptureSession(
        user_id=user_id,
        source_id=source_id,
        trigger=trigger,
        status=status,
        place_name=place_name,
        gps_lat=gps_lat,
        gps_lng=gps_lng,
        source_device=source_device,
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


async def transition_session(
    db: AsyncSession, session_id: str, new_status: str
) -> CaptureSession:
    session = await db.get(CaptureSession, session_id)
    if session is None:
        raise ValueError(f"Session {session_id} not found")

    allowed = VALID_TRANSITIONS.get(session.status, set())
    if new_status not in allowed:
        raise ValueError(
            f"Cannot transition from '{session.status}' to '{new_status}'"
        )

    session.status = new_status
    if new_status in ("stored", "failed"):
        session.ended_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(session)
    return session


async def get_session(
    db: AsyncSession, session_id: str, user_id: Optional[str] = None
) -> Optional[CaptureSession]:
    """Fetch a session. If user_id is provided, enforces ownership check."""
    session = await db.get(CaptureSession, session_id)
    if session is None:
        return None
    if user_id and session.user_id != user_id:
        return None
    return session


async def list_sessions(
    db: AsyncSession,
    user_id: str,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[CaptureSession], int]:
    """List sessions scoped to user_id."""
    total_q = await db.execute(
        select(func.count(CaptureSession.id)).where(CaptureSession.user_id == user_id)
    )
    total = total_q.scalar_one()

    result = await db.execute(
        select(CaptureSession)
        .where(CaptureSession.user_id == user_id)
        .order_by(CaptureSession.started_at.desc())
        .limit(limit)
        .offset(offset)
    )
    sessions = list(result.scalars().all())
    return sessions, total


async def create_memory_for_session(
    db: AsyncSession,
    session_id: str,
    user_id: str,
    capture_trigger: str,
    source_id: Optional[str] = None,
    source_type: Optional[str] = None,
    image_refs: Optional[dict] = None,
    tier: Optional[int] = None,
) -> Memory:
    memory = Memory(
        session_id=session_id,
        user_id=user_id,
        source_id=source_id,
        source_type=source_type,
        capture_trigger=capture_trigger,
        image_refs=image_refs,
        tier=tier,
    )
    db.add(memory)
    await db.commit()
    await db.refresh(memory)
    return memory


async def enqueue_jobs(
    db: AsyncSession,
    session_id: str,
    job_types: list[str],
    payload_path: Optional[str] = None,
) -> list[ProcessingQueueJob]:
    jobs = []
    for job_type in job_types:
        job = ProcessingQueueJob(
            session_id=session_id,
            job_type=job_type,
            payload_path=payload_path,
        )
        db.add(job)
        jobs.append(job)
    await db.commit()
    for job in jobs:
        await db.refresh(job)
    return jobs


async def get_queue_jobs(
    db: AsyncSession,
    session_id: Optional[str] = None,
    status: Optional[str] = None,
) -> list[ProcessingQueueJob]:
    query = select(ProcessingQueueJob).order_by(ProcessingQueueJob.created_at)
    if session_id:
        query = query.where(ProcessingQueueJob.session_id == session_id)
    if status:
        query = query.where(ProcessingQueueJob.status == status)
    result = await db.execute(query)
    return list(result.scalars().all())
