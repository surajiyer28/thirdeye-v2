"""Memory service router — memories CRUD, timeline, and search.

Written from scratch per Section 8.2 and Section 7.5 of the plan.
All queries are scoped to current_user.id — no cross-user data returned.
"""
from __future__ import annotations

import logging
from datetime import datetime, date, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.database import get_db
from backend.models.capture_session import CaptureSession
from backend.models.entity import Entity
from backend.models.memory import Memory
from backend.models.user import User
from backend.schemas.memory import (
    MemoryListOut,
    MemoryOut,
    SearchOut,
    SearchResult,
    TimelineEntry,
    TimelineOut,
    TimelineStatsOut,
)
from backend.services.auth.dependencies import get_current_active_user
from backend.services.memory.hybrid_search import hybrid_search
from backend.services.memory.fusion_ranker import reciprocal_rank_fusion
from backend.shared.vector_store import delete_memory_vectors

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["memory"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _load_memory(
    db: AsyncSession, memory_id: str, user_id: str
) -> Memory:
    """Fetch a memory with entities, enforcing user_id ownership."""
    result = await db.execute(
        select(Memory)
        .options(selectinload(Memory.entities))
        .where(Memory.id == memory_id, Memory.user_id == user_id)
    )
    memory = result.scalar_one_or_none()
    if memory is None:
        raise HTTPException(status_code=404, detail="Memory not found")
    return memory


def _memory_place_name(memory: Memory, session: CaptureSession | None) -> str | None:
    return session.place_name if session else None


# ---------------------------------------------------------------------------
# Memories CRUD
# ---------------------------------------------------------------------------

@router.get("/memories", response_model=MemoryListOut)
async def list_memories(
    page: int = 1,
    page_size: int = 20,
    source_type: Optional[str] = Query(None),
    tier: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    page = max(1, page)
    page_size = min(100, max(1, page_size))
    offset = (page - 1) * page_size

    base_query = select(Memory).where(Memory.user_id == current_user.id)
    if source_type:
        base_query = base_query.where(Memory.source_type == source_type)
    if tier is not None:
        base_query = base_query.where(Memory.tier == tier)

    total_q = await db.execute(
        select(func.count()).select_from(base_query.subquery())
    )
    total = total_q.scalar_one()

    result = await db.execute(
        base_query
        .options(selectinload(Memory.entities))
        .order_by(Memory.created_at.desc())
        .limit(page_size)
        .offset(offset)
    )
    memories = result.scalars().all()

    return MemoryListOut(
        memories=[MemoryOut.model_validate(m) for m in memories],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/memories/{memory_id}", response_model=MemoryOut)
async def get_memory(
    memory_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    memory = await _load_memory(db, memory_id, current_user.id)
    return MemoryOut.model_validate(memory)


@router.delete("/memories/{memory_id}")
async def delete_memory(
    memory_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    memory = await _load_memory(db, memory_id, current_user.id)
    delete_memory_vectors(memory.id, user_id=current_user.id)
    await db.delete(memory)
    await db.commit()
    return {"status": "deleted", "memory_id": memory_id}


# ---------------------------------------------------------------------------
# Timeline
# ---------------------------------------------------------------------------

@router.get("/timeline", response_model=list[TimelineOut])
async def get_timeline(
    days: int = Query(7, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Return memories grouped by date for the last N days, newest date first."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    result = await db.execute(
        select(Memory, CaptureSession)
        .outerjoin(CaptureSession, Memory.session_id == CaptureSession.id)
        .where(Memory.user_id == current_user.id, Memory.created_at >= cutoff)
        .order_by(Memory.created_at.desc())
    )
    rows = result.all()

    grouped: dict[str, list[TimelineEntry]] = {}
    for memory, session in rows:
        day_key = memory.created_at.strftime("%Y-%m-%d")
        entry = TimelineEntry(
            id=memory.id,
            summary=memory.summary,
            created_at=memory.created_at,
            source_type=memory.source_type,
            tier=memory.tier,
            place_name=session.place_name if session else None,
        )
        grouped.setdefault(day_key, []).append(entry)

    return [
        TimelineOut(date=day, entries=entries)
        for day, entries in sorted(grouped.items(), reverse=True)
    ]


@router.get("/timeline/stats", response_model=TimelineStatsOut)
async def get_timeline_stats(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Aggregated memory counts for the current user."""
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = today_start - timedelta(days=7)

    total_q = await db.execute(
        select(func.count(Memory.id)).where(Memory.user_id == current_user.id)
    )
    total = total_q.scalar_one()

    today_q = await db.execute(
        select(func.count(Memory.id)).where(
            Memory.user_id == current_user.id, Memory.created_at >= today_start
        )
    )
    memories_today = today_q.scalar_one()

    week_q = await db.execute(
        select(func.count(Memory.id)).where(
            Memory.user_id == current_user.id, Memory.created_at >= week_start
        )
    )
    memories_this_week = week_q.scalar_one()

    # Tier breakdown
    tier_breakdown: dict[str, int] = {"1": 0, "2": 0, "3": 0}
    for tier_val in (1, 2, 3):
        q = await db.execute(
            select(func.count(Memory.id)).where(
                Memory.user_id == current_user.id, Memory.tier == tier_val
            )
        )
        tier_breakdown[str(tier_val)] = q.scalar_one()

    return TimelineStatsOut(
        total_memories=total,
        memories_today=memories_today,
        memories_this_week=memories_this_week,
        tier_breakdown=tier_breakdown,
    )


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

@router.get("/search", response_model=SearchOut)
async def search_memories(
    q: str = Query(..., min_length=1),
    top_k: int = Query(10, ge=1, le=50),
    time_start: Optional[datetime] = Query(None),
    time_end: Optional[datetime] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Hybrid search: vector + knowledge graph + temporal, merged with RRF.
    All results scoped to current user.
    """
    # Quick entity extraction from the query string
    from backend.services.capture.ner_service import extract_entities
    extracted = extract_entities(q)
    entity_values = [e["value"] for e in extracted]

    raw_results = await hybrid_search(
        db=db,
        query_text=q,
        user_id=current_user.id,
        entities=entity_values,
        time_start=time_start,
        time_end=time_end,
        top_k=top_k * 3,   # over-fetch then re-rank
    )

    ranked = reciprocal_rank_fusion(raw_results)[:top_k]

    # Hydrate with memory objects
    search_results: list[SearchResult] = []
    for item in ranked:
        try:
            memory = await _load_memory(db, item["memory_id"], current_user.id)
            memory_out = MemoryOut.model_validate(memory)
        except HTTPException:
            memory_out = None

        search_results.append(
            SearchResult(
                memory_id=item["memory_id"],
                rrf_score=item["rrf_score"],
                confidence=item["confidence"],
                channel_count=item["channel_count"],
                sources=item["sources"],
                vector_distance=item["vector_distance"],
                memory=memory_out,
            )
        )

    return SearchOut(query=q, results=search_results, total=len(search_results))
