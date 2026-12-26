"""Session-based admin authentication with Argon2id, login throttling, and CSRF protection."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models.admin import AdminSession, AdminUser
from app.security.hashing import (
    constant_time_equals,
    generate_token,
    hash_password,
    hash_token,
    verify_password,
)

SESSION_COOKIE_NAME = "luvora_admin_session"
CSRF_HEADER_NAME = "X-CSRF-Token"


def ensure_initial_admin(db: Session) -> bool:
    """Create initial admin ONLY when INITIAL_ADMIN_PASSWORD env var is explicitly supplied."""
    settings = get_settings()
    existing = db.scalar(select(AdminUser).limit(1))
    if existing:
        return False
    if not settings.initial_admin_password:
        return False
    admin = AdminUser(
        username=settings.initial_admin_username,
        email=settings.initial_admin_email,
        password_hash=hash_password(settings.initial_admin_password),
        role="admin",
        is_active=True,
    )
    db.add(admin)
    db.flush()
    return True


def authenticate_admin(db: Session, *, username: str, password: str) -> tuple[AdminUser | None, str]:
    settings = get_settings()
    admin = db.scalar(select(AdminUser).where(AdminUser.username == username.strip()))
    if not admin or not admin.is_active:
        return None, "Invalid credentials."

    now = datetime.now(timezone.utc)
    if admin.locked_until:
        locked_until = admin.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
        if locked_until > now:
            return None, "Account temporarily locked due to repeated failed attempts."
        admin.locked_until = None
        admin.failed_login_attempts = 0

    if not verify_password(password, admin.password_hash):
        admin.failed_login_attempts += 1
        if admin.failed_login_attempts >= settings.admin_login_max_attempts:
            admin.locked_until = now + timedelta(minutes=settings.admin_login_lockout_minutes)
        db.commit()
        return None, "Invalid credentials."

    admin.failed_login_attempts = 0
    admin.locked_until = None
    admin.last_login_at = now
    db.flush()
    return admin, ""


def create_admin_session(db: Session, *, admin: AdminUser, request: Request) -> tuple[str, AdminSession]:
    settings = get_settings()
    raw_token = generate_token(32)
    csrf_token = generate_token(24)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.admin_session_ttl_minutes)

    # Clean expired sessions
    db.execute(delete(AdminSession).where(AdminSession.expires_at < datetime.now(timezone.utc)))

    session = AdminSession(
        admin_id=admin.id,
        token_hash=hash_token(raw_token),
        csrf_token=csrf_token,
        ip_address=request.client.host if request.client else "",
        user_agent=(request.headers.get("user-agent") or "")[:250],
        expires_at=expires_at,
    )
    db.add(session)
    db.flush()
    return raw_token, session


def get_current_admin_session(
    request: Request,
    db: Session = Depends(get_db),
) -> tuple[AdminUser, AdminSession]:
    raw_token = request.cookies.get(SESSION_COOKIE_NAME, "")
    if not raw_token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            raw_token = auth_header[7:].strip()

    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")

    session = db.scalar(select(AdminSession).where(AdminSession.token_hash == hash_token(raw_token)))
    if not session:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session.")

    expires_at = session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        db.delete(session)
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired.")

    admin = db.get(AdminUser, session.admin_id)
    if not admin or not admin.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin account inactive.")

    return admin, session


def verify_csrf(request: Request, session: AdminSession) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    # Skip cookie CSRF when authenticating strictly via Authorization: Bearer
    if request.headers.get("Authorization", "").startswith("Bearer "):
        return
    supplied = request.headers.get(CSRF_HEADER_NAME, "")
    if not supplied or not constant_time_equals(supplied, session.csrf_token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token mismatch.")
