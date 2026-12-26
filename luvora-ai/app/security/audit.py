"""Audit logging helper that redacts sensitive fields before persistence."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.models.admin import AuditLog
from app.security.sanitize import redact_secrets


def write_audit_log(
    db: Session,
    *,
    action: str,
    actor_type: str = "admin",
    actor_id: str = "",
    target_type: str = "",
    target_id: str = "",
    details: dict[str, Any] | None = None,
    ip_address: str = "",
) -> AuditLog:
    serialized = json.dumps(details or {}, ensure_ascii=False, default=str)
    entry = AuditLog(
        actor_type=actor_type,
        actor_id=str(actor_id)[:64],
        action=action[:80],
        target_type=target_type[:48],
        target_id=str(target_id)[:64],
        details_json=redact_secrets(serialized)[:4000],
        ip_address=(ip_address or "")[:64],
    )
    db.add(entry)
    db.flush()
    return entry
