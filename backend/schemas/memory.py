"""Pydantic schemas for memory, timeline, and search endpoints."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel


class EntityOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    type: str
    value: str
    resolved_id: Optional[str] = None


class MemoryOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    session_id: str
    user_id: str
    source_id: Optional[str] = None
    source_type: Optional[str] = None
    tier: Optional[int] = None
    transcript: Optional[str] = None
    summary: Optional[str] = None
    image_refs: Optional[dict[str, Any]] = None
    duration_sec: Optional[int] = None
    noise_level: Optional[str] = None
    capture_trigger: Optional[str] = None
    created_at: datetime
    entities: list[EntityOut] = []


class MemoryListOut(BaseModel):
    memories: list[MemoryOut]
    total: int
    page: int
    page_size: int


class TimelineEntry(BaseModel):
    """Lightweight summary for the timeline view."""
    id: str
    summary: Optional[str] = None
    created_at: datetime
    source_type: Optional[str] = None
    tier: Optional[int] = None
    place_name: Optional[str] = None


class TimelineOut(BaseModel):
    date: str           # YYYY-MM-DD
    entries: list[TimelineEntry]


class TimelineStatsOut(BaseModel):
    total_memories: int
    memories_today: int
    memories_this_week: int
    tier_breakdown: dict[str, int]    # {"1": n, "2": n, "3": n}


class SearchResult(BaseModel):
    memory_id: str
    rrf_score: float
    confidence: str    # high | medium | low
    channel_count: int
    sources: list[str]
    vector_distance: float
    memory: Optional[MemoryOut] = None


class SearchOut(BaseModel):
    query: str
    results: list[SearchResult]
    total: int
