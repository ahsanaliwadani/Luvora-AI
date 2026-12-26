"""ORM models for Subscription Orders, Promo/Redeem Codes, and User Support Tickets."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import utcnow


class SubscriptionOrder(Base):
    __tablename__ = "subscription_orders"
    __table_args__ = (
        Index("ix_sub_orders_status_created", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    bot_key: Mapped[str] = mapped_column(String(32), default="support")
    telegram_chat_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    plan_code: Mapped[str] = mapped_column(String(32), default="premium")
    duration_days: Mapped[int] = mapped_column(Integer, default=30)
    payment_method: Mapped[str] = mapped_column(String(48), default="manual")
    payment_reference: Mapped[str] = mapped_column(String(255), default="")
    proof_image_path: Mapped[str] = mapped_column(String(255), default="")
    amount_label: Mapped[str] = mapped_column(String(64), default="")
    amount_pkr: Mapped[int] = mapped_column(Integer, default=0)
    amount_usd_cents: Mapped[int] = mapped_column(Integer, default=0)
    coupon_code: Mapped[str] = mapped_column(String(48), default="")
    discount_applied: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)  # pending | approved | rejected
    admin_note: Mapped[str] = mapped_column(Text, default="")
    reviewed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PromoCode(Base):
    __tablename__ = "promo_codes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    code: Mapped[str] = mapped_column(String(48), unique=True, nullable=False, index=True)
    reward_type: Mapped[str] = mapped_column(String(24), default="plan_days")  # plan_days | credits | percent | flat_pkr
    discount_type: Mapped[str] = mapped_column(String(24), default="none")  # none | percent | flat_pkr
    discount_value: Mapped[int] = mapped_column(Integer, default=0)
    plan_code: Mapped[str] = mapped_column(String(32), default="premium")
    days: Mapped[int] = mapped_column(Integer, default=30)
    credits_amount: Mapped[int] = mapped_column(Integer, default=0)
    max_uses: Mapped[int] = mapped_column(Integer, default=25)
    used_count: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str] = mapped_column(String(180), default="")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SupportTicket(Base):
    __tablename__ = "support_tickets"
    __table_args__ = (
        Index("ix_support_tickets_status_created", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    bot_key: Mapped[str] = mapped_column(String(32), default="support")
    telegram_chat_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    subject: Mapped[str] = mapped_column(String(120), default="General Support")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="open", index=True)  # open | replied | closed
    admin_reply: Mapped[str] = mapped_column(Text, default="")
    replied_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
