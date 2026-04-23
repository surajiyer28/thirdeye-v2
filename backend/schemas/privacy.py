"""Pydantic schemas for privacy zone and settings endpoints."""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel


class PrivacyZoneCreate(BaseModel):
    name: str
    gps_lat: float
    gps_lng: float
    radius_metres: float = 50.0


class PrivacyZoneOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    user_id: str
    name: str
    gps_lat: float
    gps_lng: float
    radius_metres: float


class QuietHoursSettings(BaseModel):
    enabled: bool = False
    start: str = "22:00"   # HH:MM UTC
    end: str = "07:00"     # HH:MM UTC


class RetentionPolicy(BaseModel):
    casual_days: int = 90      # Tier 3 memories deleted after N days
    important_days: int = 365  # Tier 1/2 memories deleted after N days
    never_delete_tier1: bool = True


class DataExport(BaseModel):
    memories_count: int
    entities_count: int
    sessions_count: int
    export_data: dict[str, Any]
