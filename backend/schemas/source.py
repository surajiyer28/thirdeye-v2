from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict


SourceTypeLiteral = Literal["phone", "ip_camera", "webcam", "smart_glasses"]
PovLiteral = Literal["first_person", "fixed", "unknown"]


class FixedLocation(BaseModel):
    lat: float
    lng: float


class SourceCapabilities(BaseModel):
    has_audio: bool = False
    has_video: bool = True
    is_mobile: bool = False
    is_wearable: bool = False
    pov: PovLiteral = "unknown"
    fixed_location: Optional[FixedLocation] = None


class SourceCreate(BaseModel):
    name: str
    source_type: SourceTypeLiteral
    stream_url: Optional[str] = None
    capabilities: SourceCapabilities


class SourceUpdate(BaseModel):
    name: Optional[str] = None
    stream_url: Optional[str] = None
    capabilities: Optional[SourceCapabilities] = None
    is_active: Optional[bool] = None


class SourceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    name: str
    source_type: str
    stream_url: Optional[str] = None
    capabilities: dict
    is_active: bool
    created_at: datetime
