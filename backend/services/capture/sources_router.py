"""Sources CRUD + start/stop camera workers.

Phase 3 additions:
  POST /api/v1/sources/{id}/start  → launch camera_service worker
  POST /api/v1/sources/{id}/stop   → stop camera_service worker
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import get_db
from backend.models.source import Source
from backend.models.user import User
from backend.schemas.source import SourceCreate, SourceResponse, SourceUpdate
from backend.services.auth.dependencies import get_current_active_user
from backend.services.capture import camera_service

router = APIRouter(prefix="/api/v1/sources", tags=["sources"])


@router.post(
    "",
    response_model=SourceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_source(
    payload: SourceCreate,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Source:
    source = Source(
        user_id=current_user.id,
        name=payload.name,
        source_type=payload.source_type,
        stream_url=payload.stream_url,
        capabilities=payload.capabilities.model_dump(),
        is_active=True,
    )
    db.add(source)
    await db.commit()
    await db.refresh(source)
    return source


@router.get("", response_model=list[SourceResponse])
async def list_sources(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> list[Source]:
    result = await db.execute(
        select(Source).where(Source.user_id == current_user.id).order_by(
            Source.created_at.desc()
        )
    )
    return list(result.scalars().all())


@router.get("/{source_id}", response_model=SourceResponse)
async def get_source(
    source_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Source:
    source = await _get_user_source(db, current_user.id, source_id)
    return source


@router.patch("/{source_id}", response_model=SourceResponse)
async def update_source(
    source_id: str,
    payload: SourceUpdate,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Source:
    source = await _get_user_source(db, current_user.id, source_id)

    if payload.name is not None:
        source.name = payload.name
    if payload.stream_url is not None:
        source.stream_url = payload.stream_url
    if payload.capabilities is not None:
        source.capabilities = payload.capabilities.model_dump()
    if payload.is_active is not None:
        source.is_active = payload.is_active

    await db.commit()
    await db.refresh(source)
    return source


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_source(
    source_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    source = await _get_user_source(db, current_user.id, source_id)
    await db.delete(source)
    await db.commit()


@router.post("/{source_id}/start", response_model=SourceResponse)
async def start_source(
    source_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Source:
    """Launch a background camera worker for this source."""
    source = await _get_user_source(db, current_user.id, source_id)

    if not source.stream_url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Source has no stream_url configured",
        )
    if camera_service.is_camera_active(source_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Camera worker already running for this source",
        )

    started = await camera_service.start_camera(
        source_id=source_id,
        user_id=current_user.id,
        rtsp_url=source.stream_url,
        capabilities=source.capabilities or {},
    )
    if not started:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to start camera worker",
        )

    source.is_active = True
    await db.commit()
    await db.refresh(source)
    return source


@router.post("/{source_id}/stop", response_model=SourceResponse)
async def stop_source(
    source_id: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Source:
    """Stop the background camera worker for this source."""
    source = await _get_user_source(db, current_user.id, source_id)

    await camera_service.stop_camera(source_id)

    source.is_active = False
    await db.commit()
    await db.refresh(source)
    return source


async def _get_user_source(
    db: AsyncSession, user_id: str, source_id: str
) -> Source:
    result = await db.execute(
        select(Source).where(Source.id == source_id, Source.user_id == user_id)
    )
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Source not found"
        )
    return source
