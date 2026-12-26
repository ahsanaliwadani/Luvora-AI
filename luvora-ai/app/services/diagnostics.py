"""Automated self-diagnostics reporting DB integrity, resources, security posture, and AI status."""

from __future__ import annotations

import os
import platform
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.admin import AdminUser, AuditLog
from app.models.character import Character
from app.models.conversation import Conversation, MemoryRecord, Message
from app.models.user import User
from app.services.ai_engine import ai_engine
from app.services.backup_service import list_backups


async def run_diagnostics(db: Session) -> dict[str, Any]:
    settings = get_settings()
    integrity_raw = db.execute(text("PRAGMA integrity_check")).scalar()
    journal_mode = db.execute(text("PRAGMA journal_mode")).scalar()
    foreign_keys = db.execute(text("PRAGMA foreign_keys")).scalar()

    counts = {
        "users": db.scalar(select(func.count(User.id))) or 0,
        "characters": db.scalar(select(func.count(Character.id))) or 0,
        "conversations": db.scalar(select(func.count(Conversation.id))) or 0,
        "messages": db.scalar(select(func.count(Message.id))) or 0,
        "memories": db.scalar(select(func.count(MemoryRecord.id))) or 0,
        "admins": db.scalar(select(func.count(AdminUser.id))) or 0,
        "audit_logs": db.scalar(select(func.count(AuditLog.id))) or 0,
    }

    env_path = Path(".env")
    env_mode = oct(env_path.stat().st_mode & 0o777) if env_path.exists() else None
    backups = list_backups()
    ai_health = await ai_engine.check_health()

    checks = [
        {"name": "SQLite integrity", "status": "ok" if integrity_raw == "ok" else "error", "detail": str(integrity_raw)},
        {"name": "WAL journal mode", "status": "ok" if str(journal_mode).lower() == "wal" else "warn", "detail": str(journal_mode)},
        {"name": "Foreign key enforcement", "status": "ok" if foreign_keys == 1 else "warn", "detail": "ON" if foreign_keys == 1 else "OFF"},
        {"name": "Ollama local AI", "status": "ok" if ai_health["ollama_reachable"] else "warn", "detail": f"active={ai_health['active_model'] or 'none'}"},
        {"name": "Telegram token", "status": "ok" if bool(settings.telegram_bot_token) else "warn", "detail": f"mode={settings.effective_telegram_mode}"},
        {"name": "Webhook secret", "status": "ok" if (settings.effective_telegram_mode == "polling" or bool(settings.webhook_secret_token)) else "error", "detail": "configured" if settings.webhook_secret_token else "unset"},
        {"name": ".env permissions", "status": "ok" if env_mode in {None, "0o600", "0o400"} else "warn", "detail": env_mode or "not present"},
        {"name": "Backup count", "status": "ok" if backups else "warn", "detail": f"{len(backups)} archive(s)"},
    ]

    return {
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "pid": os.getpid(),
        "counts": counts,
        "resources": ai_health["resources"],
        "checks": checks,
        "backups_count": len(backups),
    }
