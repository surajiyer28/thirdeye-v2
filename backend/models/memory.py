from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


class Memory(Base):
    __tablename__ = "memories"

    session_id: Mapped[str] = mapped_column(
        ForeignKey("capture_sessions.id", ondelete="CASCADE")
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
    )
    tier: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=None)
    source_type: Mapped[Optional[str]] = mapped_column(
        String(30), nullable=True, default=None
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True, default=None)
    transcript: Mapped[Optional[str]] = mapped_column(Text, nullable=True, default=None)
    image_refs: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True, default=None)
    duration_sec: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=None)
    noise_level: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, default=None
    )  # quiet | moderate | loud
    capture_trigger: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True, default=None
    )

    session = relationship("CaptureSession", back_populates="memories")
    entities = relationship(
        "Entity", back_populates="memory", cascade="all, delete-orphan"
    )
