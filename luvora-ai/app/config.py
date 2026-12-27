"""Centralized, validated application configuration for Luvora AI."""

from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Luvora AI"
    app_env: Literal["development", "staging", "production", "testing"] = "production"
    app_debug: bool = False
    app_host: str = "127.0.0.1"
    app_port: int = Field(default=8000, ge=1, le=65535)
    public_base_url: str = ""
    allowed_hosts: str = "127.0.0.1,localhost"
    log_level: str = "INFO"

    # Secrets (ephemeral random fallback only for local/test; production sets SECRET_KEY)
    secret_key: str = Field(default_factory=lambda: secrets.token_hex(32))
    webhook_secret_token: str = ""

    # Database
    database_url: str = "sqlite+aiosqlite:///./data/luvora.db"
    sync_database_url: str = "sqlite:///./data/luvora.db"

    # Telegram (Dual Independent Bots: Alina & Ryan + optional legacy fallback)
    alina_bot_token: str = ""
    alina_bot_username: str = ""
    alina_webhook_path: str = "/api/telegram/webhook/alina"
    alina_webhook_secret_token: str = ""
    ryan_bot_token: str = ""
    ryan_bot_username: str = ""
    ryan_webhook_path: str = "/api/telegram/webhook/ryan"
    ryan_webhook_secret_token: str = ""
    support_bot_token: str = ""
    support_bot_username: str = ""
    support_webhook_path: str = "/api/telegram/webhook/support"
    support_webhook_secret_token: str = ""
    telegram_bot_token: str = ""
    telegram_bot_username: str = ""
    telegram_mode: Literal["polling", "webhook"] = "polling"
    telegram_webhook_path: str = "/api/telegram/webhook"
    telegram_max_message_length: int = Field(default=4096, ge=256, le=4096)
    telegram_request_timeout: int = Field(default=20, ge=5, le=60)
    support_contact: str = "@luvora_support"
    admin_telegram_ids: str = ""  # comma-separated numeric Telegram chat IDs for payment approvals & /human alerts

    # Cloud AI Engine (Groq 5-Key Round-Robin + Dual-Model Waterfall)
    ai_provider_mode: Literal["groq_first", "groq_only", "ollama_only"] = "groq_only"
    groq_api_keys: str = ""  # comma- or newline-separated gsk_... keys
    groq_primary_model: str = "qwen/qwen3.8-27b"
    groq_fast_model: str = "openai/gpt-oss-120b"
    groq_timeout_seconds: float = Field(default=8.0, ge=2.0, le=30.0)

    # Local AI Engine (Ollama) — offline fallback & local-only runtime
    ollama_host: str = "http://127.0.0.1:11434"
    ollama_primary_model: str = "qwen2.5:1.5b-instruct-q4_K_M"
    ollama_fallback_model: str = "qwen2.5:3b-instruct-q4_K_M"
    ollama_timeout_seconds: int = Field(default=60, ge=5, le=300)
    ollama_max_retries: int = Field(default=1, ge=0, le=3)
    ollama_concurrency_limit: int = Field(default=1, ge=1, le=4)
    ollama_queue_max_size: int = Field(default=10, ge=1, le=100)
    ollama_num_ctx: int = Field(default=768, ge=256, le=8192)
    ollama_num_threads: int = Field(default=0, ge=0, le=16)  # 0 = auto-detect host CPUs
    ollama_temperature: float = Field(default=0.55, ge=0.0, le=2.0)
    ollama_top_p: float = Field(default=0.9, ge=0.1, le=1.0)
    ollama_max_tokens: int = Field(default=55, ge=32, le=1024)
    ollama_ram_warn_percent: int = Field(default=90, ge=50, le=98)
    ollama_keep_alive: str = "-1"

    # Self-hosted WhatsApp Channel (WAHA — NOWEB engine, ~120MB RAM)
    whatsapp_enabled: bool = False
    waha_base_url: str = "http://127.0.0.1:3000"
    waha_session: str = "default"
    waha_api_key: str = ""
    waha_webhook_secret: str = ""
    waha_rate_limit_per_user_per_minute: int = Field(default=12, ge=1, le=60)
    waha_global_rate_limit_per_minute: int = Field(default=30, ge=1, le=180)

    # Context & Memory
    context_max_messages: int = Field(default=10, ge=2, le=40)
    summary_trigger_messages: int = Field(default=18, ge=6, le=80)
    memory_max_items_per_user: int = Field(default=40, ge=5, le=200)
    memory_auto_extract: bool = True

    # Admin auth
    initial_admin_username: str = "admin"
    initial_admin_email: str = ""
    initial_admin_password: str = ""
    admin_session_ttl_minutes: int = Field(default=480, ge=15, le=1440)
    admin_login_max_attempts: int = Field(default=5, ge=3, le=20)
    admin_login_lockout_minutes: int = Field(default=15, ge=1, le=120)
    admin_cookie_secure: bool = True

    # Rate limits
    rate_limit_per_user_per_minute: int = Field(default=12, ge=1, le=120)
    rate_limit_global_per_minute: int = Field(default=120, ge=10, le=2000)

    # Storage paths
    upload_dir: str = "./data/uploads"
    backup_dir: str = "./backups"
    log_dir: str = "./data/logs"
    max_avatar_size_mb: int = Field(default=2, ge=1, le=10)
    backup_retention_days: int = Field(default=14, ge=1, le=365)

    @field_validator("secret_key", mode="before")
    @classmethod
    def empty_secret_uses_random(cls, value: str | None) -> str:
        if not value or not str(value).strip():
            return secrets.token_hex(32)
        return str(value).strip()

    @field_validator("public_base_url", mode="before")
    @classmethod
    def strip_trailing_slash(cls, value: str | None) -> str:
        if not value:
            return ""
        return str(value).strip().rstrip("/")

    @field_validator("ollama_host", "waha_base_url", mode="before")
    @classmethod
    def clean_ollama_host(cls, value: str | None) -> str:
        return (value or "").strip().rstrip("/")

    @property
    def allowed_hosts_list(self) -> list[str]:
        return [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]

    def admin_telegram_id_set(self) -> set[int]:
        out: set[int] = set()
        for part in (self.admin_telegram_ids or "").replace(";", ",").split(","):
            raw = part.strip()
            if not raw:
                continue
            try:
                out.add(int(raw))
            except ValueError:
                continue
        return out

    def bot_token_for(self, bot_key: str) -> str:
        key = (bot_key or "").strip().lower()
        if key == "alina":
            return self.alina_bot_token.strip()
        if key == "ryan":
            return self.ryan_bot_token.strip()
        if key == "support":
            return self.support_bot_token.strip()
        return self.telegram_bot_token.strip()

    def bot_username_for(self, bot_key: str) -> str:
        key = (bot_key or "").strip().lower()
        if key == "alina":
            return self.alina_bot_username.strip().lstrip("@")
        if key == "ryan":
            return self.ryan_bot_username.strip().lstrip("@")
        if key == "support":
            return self.support_bot_username.strip().lstrip("@")
        return self.telegram_bot_username.strip().lstrip("@")

    def webhook_path_for(self, bot_key: str) -> str:
        key = (bot_key or "").strip().lower()
        if key == "alina":
            path = self.alina_webhook_path or "/api/telegram/webhook/alina"
        elif key == "ryan":
            path = self.ryan_webhook_path or "/api/telegram/webhook/ryan"
        elif key == "support":
            path = self.support_webhook_path or "/api/telegram/webhook/support"
        else:
            path = self.telegram_webhook_path or "/api/telegram/webhook"
        return path if path.startswith("/") else f"/{path}"

    def webhook_full_url_for(self, bot_key: str) -> str:
        if not self.public_base_url:
            return ""
        return f"{self.public_base_url}{self.webhook_path_for(bot_key)}"

    def webhook_secret_for(self, bot_key: str) -> str:
        key = (bot_key or "").strip().lower()
        if key == "alina" and self.alina_webhook_secret_token.strip():
            return self.alina_webhook_secret_token.strip()
        if key == "ryan" and self.ryan_webhook_secret_token.strip():
            return self.ryan_webhook_secret_token.strip()
        if key == "support" and self.support_webhook_secret_token.strip():
            return self.support_webhook_secret_token.strip()
        return self.webhook_secret_token.strip()

    def configured_bot_keys(self) -> list[str]:
        keys: list[str] = []
        if self.alina_bot_token.strip():
            keys.append("alina")
        if self.ryan_bot_token.strip():
            keys.append("ryan")
        if self.support_bot_token.strip():
            keys.append("support")
        if not keys and self.telegram_bot_token.strip():
            keys.append("default")
        return keys

    @property
    def any_telegram_configured(self) -> bool:
        return bool(
            self.alina_bot_token.strip()
            or self.ryan_bot_token.strip()
            or self.support_bot_token.strip()
            or self.telegram_bot_token.strip()
        )

    @property
    def webhook_full_url(self) -> str:
        return self.webhook_full_url_for("default")

    @property
    def effective_telegram_mode(self) -> Literal["polling", "webhook"]:
        if self.telegram_mode == "webhook" and self.public_base_url.startswith("https://"):
            return "webhook"
        return "polling"

    def ensure_directories(self) -> None:
        for path_str in (self.upload_dir, self.backup_dir, self.log_dir, "./data"):
            Path(path_str).mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
