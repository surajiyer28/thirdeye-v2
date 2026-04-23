from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, Float, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


class CaptureSession(Base):
    __tablename__ = "capture_sessions"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL"), nullable=True, default=None
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )
    ended_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    trigger: Mapped[str] = mapped_column(String(20))  # vad | manual_upload | live_camera
    status: Mapped[str] = mapped_column(
        String(20), default="recording"
    )  # recording | processing | stored | failed
    place_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True, default=None)
    gps_lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True, default=None)
    gps_lng: Mapped[Optional[float]] = mapped_column(Float, nullable=True, default=None)
    source_device: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, default=None
    )

    memories = relationship(
        "Memory", back_populates="session", cascade="all, delete-orphan"
    )
    queue_jobs = relationship(
        "ProcessingQueueJob", back_populates="session", cascade="all, delete-orphan"
    )
