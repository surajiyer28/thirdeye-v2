"""Pydantic schemas for capture and processing-queue endpoints."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel


# ---------------------------------------------------------------------------
# Upload / record responses
# ---------------------------------------------------------------------------

class UploadResponse(BaseModel):
    session_id: str
    status: str
    message: str
    jobs_queued: list[str]
    triage_tier: Optional[int] = None
    routing_decision: Optional[str] = None


class RecordStartResponse(BaseModel):
    session_id: str
    status: str


# ---------------------------------------------------------------------------
# Session schemas
# ---------------------------------------------------------------------------

class CaptureSessionOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    user_id: str
    source_id: Optional[str] = None
    trigger: str
    status: str
    started_at: datetime
    ended_at: Optional[datetime] = None
    place_name: Optional[str] = None
    gps_lat: Optional[float] = None
    gps_lng: Optional[float] = None
    source_device: Optional[str] = None


class CaptureSessionList(BaseModel):
    sessions: list[CaptureSessionOut]
    total: int


# ---------------------------------------------------------------------------
# Processing queue job schema
# ---------------------------------------------------------------------------

class ProcessingQueueJobOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    session_id: str
    job_type: str
    status: str
    payload_path: Optional[str] = None
    retry_count: int
    created_at: datetime
    last_attempted: Optional[datetime] = None
