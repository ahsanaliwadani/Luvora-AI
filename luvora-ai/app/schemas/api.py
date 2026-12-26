"""Pydantic v2 request and response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=8, max_length=128)


class BootstrapAdminRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    email: str = Field(default="", max_length=160)
    password: str = Field(min_length=10, max_length=128)


class CharacterCreateRequest(BaseModel):
    slug: str = Field(min_length=2, max_length=48, pattern=r"^[a-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=80)
    gender: Literal["female", "male", "other"] = "female"
    tagline: str = Field(default="", max_length=140)
    description: str = Field(default="", max_length=1200)
    personality: str = Field(default="", max_length=1500)
    speaking_style: str = Field(default="", max_length=1000)
    backstory: str = Field(default="", max_length=2000)
    affection_style: str = Field(default="warm, attentive & playfully teasing", max_length=200)
    default_dynamic: Literal["romantic", "friendly", "playful", "deep"] = "romantic"
    mood_tags: str = Field(default="warm, affectionate, teasing, caring", max_length=255)
    interests: str = Field(default="", max_length=500)
    language_preferences: str = Field(default="en,ur,roman_ur", max_length=120)
    system_instructions: str = Field(min_length=10, max_length=4000)
    welcome_message: str = Field(min_length=5, max_length=1200)
    example_conversations: list[dict[str, str]] = Field(default_factory=list)
    is_enabled: bool = True
    tier: Literal["free", "premium"] = "free"
    sort_order: int = Field(default=0, ge=0, le=999)


class CharacterUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    gender: Literal["female", "male", "other"] | None = None
    tagline: str | None = Field(default=None, max_length=140)
    description: str | None = Field(default=None, max_length=1200)
    personality: str | None = Field(default=None, max_length=1500)
    speaking_style: str | None = Field(default=None, max_length=1000)
    backstory: str | None = Field(default=None, max_length=2000)
    affection_style: str | None = Field(default=None, max_length=200)
    default_dynamic: Literal["romantic", "friendly", "playful", "deep"] | None = None
    mood_tags: str | None = Field(default=None, max_length=255)
    interests: str | None = Field(default=None, max_length=500)
    language_preferences: str | None = Field(default=None, max_length=120)
    system_instructions: str | None = Field(default=None, min_length=10, max_length=4000)
    welcome_message: str | None = Field(default=None, min_length=5, max_length=1200)
    example_conversations: list[dict[str, str]] | None = None
    is_enabled: bool | None = None
    tier: Literal["free", "premium"] | None = None
    sort_order: int | None = Field(default=None, ge=0, le=999)


class UserStatusUpdateRequest(BaseModel):
    status: Literal["active", "suspended", "blocked"]
    reason: str = Field(default="", max_length=255)


class CreditAdjustmentRequest(BaseModel):
    amount: int = Field(ge=-100000, le=100000)
    reason: str = Field(min_length=3, max_length=255)
    tx_type: Literal["admin_adjust", "grant", "bonus", "refund"] = "admin_adjust"


class PlanAssignRequest(BaseModel):
    plan_code: Literal["free", "premium", "admin"]
    days: int = Field(default=30, ge=1, le=3650)


class AISettingsUpdateRequest(BaseModel):
    primary_model: str | None = Field(default=None, min_length=2, max_length=120)
    fallback_model: str | None = Field(default=None, min_length=2, max_length=120)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    top_p: float | None = Field(default=None, ge=0.1, le=1.0)
    max_tokens: int | None = Field(default=None, ge=64, le=1024)
    num_ctx: int | None = Field(default=None, ge=512, le=8192)
    concurrency_limit: int | None = Field(default=None, ge=1, le=4)
    queue_max_size: int | None = Field(default=None, ge=1, le=100)
    rate_limit_per_user_per_minute: int | None = Field(default=None, ge=1, le=120)


class ModerationAccessRequest(BaseModel):
    reason: str = Field(min_length=10, max_length=300)


class SystemSettingsUpdateRequest(BaseModel):
    values: dict[str, Any]


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    database: str
    ollama_reachable: bool
    active_model: str
    telegram_mode: str
    timestamp: datetime
