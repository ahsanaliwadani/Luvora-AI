"""Multi-character definition model."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import utcnow


class Character(Base):
    __tablename__ = "characters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    slug: Mapped[str] = mapped_column(String(48), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    gender: Mapped[str] = mapped_column(String(16), default="female")  # female | male | other
    tagline: Mapped[str] = mapped_column(String(140), default="")
    avatar_url: Mapped[str] = mapped_column(String(255), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    personality: Mapped[str] = mapped_column(Text, default="")
    speaking_style: Mapped[str] = mapped_column(Text, default="")
    backstory: Mapped[str] = mapped_column(Text, default="")
    affection_style: Mapped[str] = mapped_column(String(200), default="warm, attentive & playfully teasing")
    default_dynamic: Mapped[str] = mapped_column(String(24), default="romantic")  # romantic | friendly | playful | deep
    mood_tags: Mapped[str] = mapped_column(String(255), default="warm, affectionate, teasing, caring")
    interests: Mapped[str] = mapped_column(Text, default="")  # comma-separated or JSON string
    language_preferences: Mapped[str] = mapped_column(String(120), default="en,ur,roman_ur")
    system_instructions: Mapped[str] = mapped_column(Text, nullable=False)
    welcome_message: Mapped[str] = mapped_column(Text, nullable=False)
    example_conversations: Mapped[str] = mapped_column(Text, default="[]")  # JSON array of {user, assistant}
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    tier: Mapped[str] = mapped_column(String(16), default="free", index=True)  # free | premium
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
