from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserCreate(BaseModel):
    email: EmailStr
    password: str
    full_name: Optional[str] = None


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ResendVerificationRequest(BaseModel):
    email: EmailStr


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    full_name: Optional[str] = None
    is_active: bool
    is_verified: bool
    created_at: datetime
    last_login: Optional[datetime] = None


class FcmTokenRegister(BaseModel):
    """Request body for POST /api/v1/auth/fcm-token.

    The single ``users.fcm_token`` column only keeps the most recent token,
    so the client always sends the fresh device-scoped token after granting
    notification permission. Multi-device push is deferred (W8 guardrails).
    """

    token: str = Field(..., min_length=1, max_length=512)
    platform: Literal["web", "ios", "android"]
