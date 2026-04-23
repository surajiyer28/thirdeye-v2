"""Privacy router — privacy zones, quiet hours, retention, data export/delete.

Adapted from recall-ai/recallai/app/api/v1/endpoints/privacy.py.
Changes in V2:
  - All endpoints require JWT (get_current_active_user dependency)
  - Every DB query scoped to current_user.id
  - Quiet-hours settings stored per-user in Redis instead of global module var
  - Retention settings stored per-user in Redis
  - delete_all_data scoped to current user only — does not touch other users' data
  - RecallAI-specific models (Person, PersonHighlight, Task) removed
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import get_db
from backend.models.alert import Alert
from backend.models.capture_session import CaptureSession
from backend.models.entity import Entity
from backend.models.knowledge_graph import EntityRelationship
from backend.models.memory import Memory
from backend.models.monitoring_task import MonitoringTask
from backend.models.notification import Notification
from backend.models.privacy_zone import PrivacyZone
from backend.models.processing_queue import ProcessingQueueJob
from backend.models.user import User
from backend.schemas.privacy import (
    DataExport,
    PrivacyZoneCreate,
    PrivacyZoneOut,
    QuietHoursSettings,
    RetentionPolicy,
)
from backend.services.auth.dependencies import get_current_active_user
from backend.shared.redis_client import delete_state, get_state, set_state
from backend.shared.vector_store import delete_memory_vectors

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/privacy", tags=["privacy"])

_QUIET_HOURS_NS = "quiet_hours"
_RETENTION_NS = "retention"


# ---------------------------------------------------------------------------
# Privacy zones
# ---------------------------------------------------------------------------

@router.post("/zones", response_model=PrivacyZoneOut)
async def create_privacy_zone(
    zone: PrivacyZoneCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    db_zone = PrivacyZone(
        user_id=current_user.id,
        name=zone.name,
        gps_lat=zone.gps_lat,
        gps_lng=zone.gps_lng,
        radius_metres=zone.radius_metres,
    )
    db.add(db_zone)
    await db.commit()
    await db.refresh(db_zone)

    # Invalidate the Redis cache of zones so triage picks up the change
    await _refresh_zone_cache(db, current_user.id)

    return PrivacyZoneOut.model_validate(db_zone)


@router.get("/zones", response_model=list[PrivacyZoneOut])
async def list_privacy_zones(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    result = await db.execute(
        select(PrivacyZone).where(PrivacyZone.user_id == current_user.id)
    )
    return [PrivacyZoneOut.model_validate(z) for z in result.scalars().all()]


@router.delete("/zones/{zone_id}")
async def delete_privacy_zone(
    zone_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    result = await db.execute(
        select(PrivacyZone).where(
            PrivacyZone.id == zone_id, PrivacyZone.user_id == current_user.id
        )
    )
    zone = result.scalar_one_or_none()
    if zone is None:
        raise HTTPException(status_code=404, detail="Privacy zone not found")
    await db.delete(zone)
    await db.commit()
    await _refresh_zone_cache(db, current_user.id)
    return {"status": "deleted", "zone_id": zone_id}


async def _refresh_zone_cache(db: AsyncSession, user_id: str) -> None:
    """Write current zones to Redis so triage_graph.py can read them without a DB hit."""
    from backend.shared.redis_client import get_redis
    result = await db.execute(
        select(PrivacyZone).where(PrivacyZone.user_id == user_id)
    )
    zones = [
        {
            "id": z.id,
            "name": z.name,
            "gps_lat": z.gps_lat,
            "gps_lng": z.gps_lng,
            "radius_metres": z.radius_metres,
        }
        for z in result.scalars().all()
    ]
    redis = get_redis()
    await redis.set(f"privacy_zones:{user_id}", json.dumps(zones))


# ---------------------------------------------------------------------------
# Quiet hours
# ---------------------------------------------------------------------------

@router.post("/quiet-hours", response_model=QuietHoursSettings)
async def set_quiet_hours(
    settings: QuietHoursSettings,
    current_user: User = Depends(get_current_active_user),
):
    await set_state(_QUIET_HOURS_NS, current_user.id, settings.model_dump())
    # Also write to the triage-specific key
    from backend.shared.redis_client import get_redis
    redis = get_redis()
    await redis.set(f"quiet_hours:{current_user.id}", json.dumps(settings.model_dump()))
    return settings


@router.get("/quiet-hours", response_model=QuietHoursSettings | None)
async def get_quiet_hours(
    current_user: User = Depends(get_current_active_user),
):
    data = await get_state(_QUIET_HOURS_NS, current_user.id)
    if data is None:
        return None
    return QuietHoursSettings(**data)


# ---------------------------------------------------------------------------
# Retention policy
# ---------------------------------------------------------------------------

@router.post("/retention", response_model=RetentionPolicy)
async def set_retention(
    policy: RetentionPolicy,
    current_user: User = Depends(get_current_active_user),
):
    await set_state(_RETENTION_NS, current_user.id, policy.model_dump())
    return policy


@router.get("/retention", response_model=RetentionPolicy)
async def get_retention(
    current_user: User = Depends(get_current_active_user),
):
    data = await get_state(_RETENTION_NS, current_user.id)
    if data is None:
        return RetentionPolicy()
    return RetentionPolicy(**data)


@router.post("/retention/sweep")
async def sweep_expired_memories(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Delete Tier 3 memories older than casual_days for this user."""
    data = await get_state(_RETENTION_NS, current_user.id)
    policy = RetentionPolicy(**(data or {}))
    cutoff = datetime.now(timezone.utc) - timedelta(days=policy.casual_days)

    old_memories = await db.execute(
        select(Memory).where(
            Memory.user_id == current_user.id,
            Memory.created_at < cutoff,
            Memory.tier == 3,
        )
    )
    deleted_count = 0
    for memory in old_memories.scalars().all():
        delete_memory_vectors(memory.id, user_id=current_user.id)
        await db.delete(memory)
        deleted_count += 1

    await db.commit()
    return {"swept": deleted_count, "cutoff_date": cutoff.isoformat()}


# ---------------------------------------------------------------------------
# Data export
# ---------------------------------------------------------------------------

@router.get("/export", response_model=DataExport)
async def export_all_data(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Export all data for this user as JSON."""
    memories_result = await db.execute(
        select(Memory).where(Memory.user_id == current_user.id)
    )
    memories = memories_result.scalars().all()

    entities_result = await db.execute(
        select(Entity)
        .join(Memory, Entity.memory_id == Memory.id)
        .where(Memory.user_id == current_user.id)
    )
    entities = entities_result.scalars().all()

    sessions_result = await db.execute(
        select(CaptureSession).where(CaptureSession.user_id == current_user.id)
    )
    sessions = sessions_result.scalars().all()

    export_data = {
        "memories": [
            {
                "id": m.id,
                "created_at": m.created_at.isoformat() if m.created_at else None,
                "summary": m.summary,
                "transcript": m.transcript,
                "tier": m.tier,
                "source_type": m.source_type,
                "image_refs": m.image_refs,
            }
            for m in memories
        ],
        "entities": [
            {"id": e.id, "type": e.type, "value": e.value, "memory_id": e.memory_id}
            for e in entities
        ],
        "sessions": [
            {
                "id": s.id,
                "started_at": s.started_at.isoformat() if s.started_at else None,
                "trigger": s.trigger,
                "status": s.status,
                "place_name": s.place_name,
            }
            for s in sessions
        ],
    }

    return DataExport(
        memories_count=len(memories),
        entities_count=len(entities),
        sessions_count=len(sessions),
        export_data=export_data,
    )


# ---------------------------------------------------------------------------
# Delete all data (nuclear — scoped to current user only)
# ---------------------------------------------------------------------------

@router.delete("/all-data")
async def delete_all_data(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Delete all data for the current user from every store."""
    # Delete vectors from ChromaDB first (need memory IDs)
    memories_result = await db.execute(
        select(Memory.id).where(Memory.user_id == current_user.id)
    )
    for (memory_id,) in memories_result.all():
        delete_memory_vectors(memory_id, user_id=current_user.id)

    # Delete all relational data (cascade handles child rows)
    await db.execute(
        delete(Alert).where(Alert.user_id == current_user.id)
    )
    await db.execute(
        delete(MonitoringTask).where(MonitoringTask.user_id == current_user.id)
    )
    await db.execute(
        delete(Notification).where(Notification.user_id == current_user.id)
    )

    # EntityRelationship and Entity cascade-delete from Memory
    # ProcessingQueueJob cascades from CaptureSession
    await db.execute(
        delete(Memory).where(Memory.user_id == current_user.id)
    )
    await db.execute(
        delete(CaptureSession).where(CaptureSession.user_id == current_user.id)
    )
    await db.execute(
        delete(PrivacyZone).where(PrivacyZone.user_id == current_user.id)
    )
    await db.commit()

    # Clear Redis state for this user
    await delete_state("session", current_user.id)
    await delete_state("sources", current_user.id)
    await delete_state("monitoring_tasks", current_user.id)
    await delete_state("memory_context", current_user.id)
    await delete_state("dedup_cache", current_user.id)

    return {"status": "all_data_deleted", "user_id": current_user.id}
