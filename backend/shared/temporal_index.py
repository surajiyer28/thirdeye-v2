"""Temporal index — time-range queries on memories.

Adapted from recall-ai/recallai/app/services/storage/temporal_index.py.
Changes in V2:
  - Import paths updated from app.* to backend.*
  - All queries scoped to user_id.
"""
from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.memory import Memory

logger = logging.getLogger(__name__)


async def search_by_time_range(
    db: AsyncSession,
    start: datetime,
    end: datetime,
    user_id: str,
    limit: int = 50,
) -> list[str]:
    """Return memory IDs within a time range for a user, most recent first."""
    result = await db.execute(
        select(Memory.id)
        .where(
            Memory.user_id == user_id,
            Memory.created_at >= start,
            Memory.created_at <= end,
        )
        .order_by(Memory.created_at.desc())
        .limit(limit)
    )
    return [row[0] for row in result.all()]


async def get_recent_memories(
    db: AsyncSession,
    user_id: str,
    limit: int = 20,
) -> list[str]:
    """Return the most recent memory IDs for a user."""
    result = await db.execute(
        select(Memory.id)
        .where(Memory.user_id == user_id)
        .order_by(Memory.created_at.desc())
        .limit(limit)
    )
    return [row[0] for row in result.all()]
