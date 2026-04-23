from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base


class Alert(Base):
    """Unified alert across monitoring and proactive notifications."""

    __tablename__ = "alerts"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    task_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("monitoring_tasks.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    source_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    severity: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # CRITICAL | WARNING | INFO
    title: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    frame_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True, default=None)
    frame_base64: Mapped[Optional[str]] = mapped_column(Text, nullable=True, default=None)
    detected_objects: Mapped[Optional[list]] = mapped_column(
        JSONB, nullable=True, default=None
    )
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    is_dismissed: Mapped[bool] = mapped_column(Boolean, default=False)
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )
