"""Pydantic schemas for alerts and proactive notifications."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel


class AlertOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    user_id: str
    task_id: Optional[str] = None
    source_id: Optional[str] = None
    severity: str               # CRITICAL | WARNING | INFO
    title: str
    message: str
    frame_url: Optional[str] = None
    frame_base64: Optional[str] = None
    detected_objects: Optional[list[str]] = None
    is_read: bool
    is_dismissed: bool
    acknowledged_at: Optional[datetime] = None
    created_at: datetime


class AlertListOut(BaseModel):
    alerts: list[AlertOut]
    total: int


class UnreadCountOut(BaseModel):
    unread: int


class AcknowledgeResponse(BaseModel):
    alert_id: str
    acknowledged_at: datetime


class NotificationOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    user_id: str
    trigger_event: str
    message: str
    memory_ids: Optional[list[str]] = None
    is_read: bool
    delivered: bool = False
    created_at: datetime


class NotificationListOut(BaseModel):
    notifications: list[NotificationOut]
    total: int
