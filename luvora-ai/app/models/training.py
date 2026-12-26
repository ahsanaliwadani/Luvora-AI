"""ORM models for real-time uploaded .txt/.md training knowledge & dialogue files."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import utcnow


class TrainingDocument(Base):
    __tablename__ = "training_documents"
    __table_args__ = (
        Index("ix_training_docs_bot_enabled", "bot_key", "is_enabled"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    title: Mapped[str] = mapped_column(String(140), nullable=False)
    filename: Mapped[str] = mapped_column(String(180), nullable=False)
    bot_key: Mapped[str] = mapped_column(String(32), default="all", index=True)  # all | alina | ryan | support
    category: Mapped[str] = mapped_column(String(32), default="dialogue")  # dialogue | style | knowledge | faq
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    priority: Mapped[int] = mapped_column(Integer, default=5)  # 1-10 boost weight
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    raw_preview: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    chunks: Mapped[list["TrainingChunk"]] = relationship(
        "TrainingChunk", back_populates="document", cascade="all, delete-orphan"
    )


class TrainingChunk(Base):
    __tablename__ = "training_chunks"
    __table_args__ = (
        Index("ix_training_chunks_bot_enabled", "bot_key", "is_enabled"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("training_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    bot_key: Mapped[str] = mapped_column(String(32), default="all", index=True)
    chunk_index: Mapped[int] = mapped_column(Integer, default=0)
    user_prompt: Mapped[str] = mapped_column(Text, default="")
    assistant_reply: Mapped[str] = mapped_column(Text, default="")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    keywords: Mapped[str] = mapped_column(Text, default="")
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    document: Mapped[TrainingDocument] = relationship("TrainingDocument", back_populates="chunks")
