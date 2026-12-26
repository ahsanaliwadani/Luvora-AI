"""Shared UTC timestamp mixin for SQLAlchemy models."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime


def utcnow() -> datetime:
    """Return timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def utc_datetime_column(nullable: bool = False):
    return DateTime(timezone=True), nullable
