"""Complete Admin Dashboard REST API routes."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.admin.auth import (
    SESSION_COOKIE_NAME,
    authenticate_admin,
    create_admin_session,
    get_current_admin_session,
    verify_csrf,
)
from app.config import get_settings
from app.database import check_database_health, get_db
from app.models.admin import AdminSession, AdminUser, AuditLog, SystemSetting
from app.models.billing import CreditTransaction, Plan, Subscription, UsageRecord
from app.models.character import Character
from app.models.conversation import Conversation, Message
from app.models.user import TelegramAccount, User
from app.schemas.api import (
    AISettingsUpdateRequest,
    BootstrapAdminRequest,
    CharacterCreateRequest,
    CharacterUpdateRequest,
    CreditAdjustmentRequest,
    LoginRequest,
    ModerationAccessRequest,
    PlanAssignRequest,
    SystemSettingsUpdateRequest,
    UserStatusUpdateRequest,
)
from app.security.audit import write_audit_log
from app.security.hashing import hash_password
from app.services.ai_engine import RECOMMENDED_MODELS, ai_engine, validate_model_tag
from app.services.bot_registry import (
    ALL_BOT_KEYS,
    BOT_SPECS,
    DUAL_BOT_KEYS,
    get_bot_runtime_config,
    get_bot_stats,
    normalize_bot_key,
    save_bot_runtime_config,
)
from app.services.character_service import get_character_by_id, list_characters, serialize_character
from app.services.relationship_service import VALID_DYNAMIC_MODES, affection_stage_for_score, normalize_dynamic_mode
from app.services.usage_service import adjust_credits, assign_plan, export_user_data, get_active_plan_for_user

router = APIRouter(prefix="/api/admin", tags=["admin"])

_ALLOWED_AVATAR_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
_SAFE_SLUG_RE = re.compile(r"^[a-z0-9_-]{2,48}$")


@router.get("/auth/status")
def auth_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    admin_count = db.scalar(select(func.count(AdminUser.id))) or 0
    return {"setup_required": admin_count == 0}


@router.post("/auth/bootstrap")
def bootstrap_admin(payload: BootstrapAdminRequest, request: Request, response: Response, db: Session = Depends(get_db)) -> dict[str, Any]:
    """One-time first-run admin setup. Locked permanently once any admin exists."""
    existing = db.scalar(select(func.count(AdminUser.id))) or 0
    if existing > 0:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin account already configured.")

    admin = AdminUser(
        username=payload.username,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role="admin",
        is_active=True,
    )
    db.add(admin)
    db.flush()

    raw_token, session = create_admin_session(db, admin=admin, request=request)
    write_audit_log(
        db,
        action="admin.bootstrap",
        actor_id=admin.id,
        target_type="admin_user",
        target_id=admin.id,
        ip_address=request.client.host if request.client else "",
    )
    db.commit()

    settings = get_settings()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        secure=settings.admin_cookie_secure,
        samesite="lax",
        max_age=settings.admin_session_ttl_minutes * 60,
    )
    return {
        "admin": {"id": admin.id, "username": admin.username, "role": admin.role},
        "csrf_token": session.csrf_token,
    }


@router.post("/auth/login")
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)) -> dict[str, Any]:
    admin, err = authenticate_admin(db, username=payload.username, password=payload.password)
    if not admin:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=err)

    raw_token, session = create_admin_session(db, admin=admin, request=request)
    write_audit_log(
        db,
        action="admin.login",
        actor_id=admin.id,
        target_type="admin_user",
        target_id=admin.id,
        ip_address=request.client.host if request.client else "",
    )
    db.commit()

    settings = get_settings()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        secure=settings.admin_cookie_secure,
        samesite="lax",
        max_age=settings.admin_session_ttl_minutes * 60,
    )
    return {
        "admin": {"id": admin.id, "username": admin.username, "role": admin.role},
        "csrf_token": session.csrf_token,
    }


@router.post("/auth/logout")
def logout(
    request: Request,
    response: Response,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    admin, session = auth
    verify_csrf(request, session)
    db.delete(session)
    write_audit_log(db, action="admin.logout", actor_id=admin.id, target_type="admin_user", target_id=admin.id)
    db.commit()
    response.delete_cookie(SESSION_COOKIE_NAME)
    return {"status": "logged_out"}


@router.get("/auth/me")
def get_me(auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session)) -> dict[str, Any]:
    admin, session = auth
    return {
        "admin": {"id": admin.id, "username": admin.username, "email": admin.email, "role": admin.role},
        "csrf_token": session.csrf_token,
    }


@router.get("/overview")
async def get_overview(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    day_ago = datetime.now(timezone.utc) - timedelta(hours=24)

    total_users = db.scalar(select(func.count(User.id))) or 0
    active_users = db.scalar(select(func.count(User.id)).where(User.last_active_at >= day_ago)) or 0
    total_messages = db.scalar(select(func.count(Message.id))) or 0
    today_messages = db.scalar(select(func.count(Message.id)).where(Message.created_at >= today_start)) or 0
    enabled_characters = db.scalar(select(func.count(Character.id)).where(Character.is_enabled.is_(True))) or 0
    db_ok = check_database_health(db)
    ai_health = await ai_engine.check_health()

    tg_apps = getattr(request.app.state, "telegram_apps", None) or {}
    bots_summary = []
    for bot_key in DUAL_BOT_KEYS:
        spec = BOT_SPECS[bot_key]
        cfg = get_bot_runtime_config(db, bot_key)
        stats = get_bot_stats(db, bot_key)
        char_slug = str(cfg.get("default_character_slug") or spec["default_character_slug"]).lower()
        bot_char = db.scalar(select(Character).where(Character.slug == char_slug))
        avatar_url = (bot_char.avatar_url if bot_char and bot_char.avatar_url and not bot_char.avatar_url.endswith(".svg") else f"/static/avatars/{bot_key}.jpg")
        bots_summary.append(
            {
                "bot_key": bot_key,
                "display_name": spec["display_name"],
                "gender": spec["gender"],
                "avatar_url": avatar_url,
                "token_configured": bool(settings.bot_token_for(bot_key)),
                "username": settings.bot_username_for(bot_key),
                "enabled": bool(cfg.get("enabled", True)),
                "running_in_app": bot_key in tg_apps,
                "webhook_path": settings.webhook_path_for(bot_key),
                "stats": stats,
            }
        )

    return {
        "total_users": total_users,
        "active_users_24h": active_users,
        "total_messages": total_messages,
        "today_messages": today_messages,
        "enabled_characters": enabled_characters,
        "database_status": "healthy" if db_ok else "error",
        "telegram_mode": settings.effective_telegram_mode,
        "telegram_configured": settings.any_telegram_configured,
        "alina_configured": bool(settings.alina_bot_token.strip()),
        "ryan_configured": bool(settings.ryan_bot_token.strip()),
        "webhook_url": settings.webhook_full_url if settings.effective_telegram_mode == "webhook" else "",
        "bots_summary": bots_summary,
        "ai": ai_health,
    }


@router.get("/users")
def list_users(
    q: str = Query(default="", max_length=100),
    status_filter: str = Query(default="all"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(User).order_by(User.last_active_at.desc())
    if status_filter in {"active", "suspended", "blocked"}:
        stmt = stmt.where(User.status == status_filter)
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.outerjoin(TelegramAccount, TelegramAccount.user_id == User.id).where(
            (User.display_name.ilike(like))
            | (User.preferred_nickname.ilike(like))
            | (TelegramAccount.username.ilike(like))
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    users = list(db.scalars(stmt.offset(offset).limit(limit)).all())
    today = date.today()

    items: list[dict[str, Any]] = []
    for u in users:
        plan, sub = get_active_plan_for_user(db, u.id)
        usage = db.scalar(select(UsageRecord).where(UsageRecord.user_id == u.id, UsageRecord.usage_date == today))
        char = db.get(Character, u.selected_character_id) if u.selected_character_id else None
        items.append(
            {
                "id": u.id,
                "display_name": u.display_name,
                "telegram_username": u.telegram_account.username if u.telegram_account else None,
                "telegram_user_id": u.telegram_account.telegram_user_id if u.telegram_account else None,
                "status": u.status,
                "plan": plan.code,
                "subscription_expires_at": sub.expires_at.isoformat() if sub and sub.expires_at else None,
                "selected_character": char.name if char else None,
                "messages_today": usage.messages_sent if usage else 0,
                "daily_limit": plan.daily_message_limit,
                "credit_balance": u.credit_balance,
                "preferred_language": u.preferred_language,
                "response_mode": u.response_mode,
                "communication_style": getattr(u, "communication_style", "friendly"),
                "memory_enabled": bool(u.memory_enabled),
                "last_active_at": u.last_active_at.isoformat() if u.last_active_at else None,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
        )
    return {"total": total, "items": items}


@router.patch("/users/{user_id}/status")
def update_user_status(
    user_id: str,
    payload: UserStatusUpdateRequest,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    admin, session = auth
    verify_csrf(request, session)
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    user.status = payload.status
    user.status_reason = payload.reason
    write_audit_log(
        db,
        action="user.status_updated",
        actor_id=admin.id,
        target_type="user",
        target_id=user.id,
        details={"status": payload.status, "reason": payload.reason},
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return {"id": user.id, "status": user.status}


@router.post("/users/{user_id}/credits")
def admin_adjust_credits(
    user_id: str,
    payload: CreditAdjustmentRequest,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    admin, session = auth
    verify_csrf(request, session)
    try:
        tx = adjust_credits(
            db,
            user_id=user_id,
            amount=payload.amount,
            reason=payload.reason,
            tx_type=payload.tx_type,
            actor_admin_id=admin.id,
        )
        db.commit()
        return {"id": tx.id, "amount": tx.amount, "balance_after": tx.balance_after}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/users/{user_id}/plan")
def admin_assign_plan(
    user_id: str,
    payload: PlanAssignRequest,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    admin, session = auth
    verify_csrf(request, session)
    if not db.get(User, user_id):
        raise HTTPException(status_code=404, detail="User not found.")
    sub = assign_plan(db, user_id=user_id, plan_code=payload.plan_code, days=payload.days, actor_admin_id=admin.id)
    db.commit()
    return {"subscription_id": sub.id, "plan_code": payload.plan_code, "expires_at": sub.expires_at.isoformat() if sub.expires_at else None}


@router.get("/users/{user_id}/export")
def admin_export_user(
    user_id: str,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    admin, _ = auth
    try:
        data = export_user_data(db, user_id)
        write_audit_log(db, action="user.exported", actor_id=admin.id, target_type="user", target_id=user_id)
        db.commit()
        return data
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/characters")
def admin_list_characters(
    gender: str | None = Query(default=None),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    g = gender if gender in {"female", "male"} else None
    return {"items": [serialize_character(c) for c in list_characters(db, gender=g)]}


@router.post("/characters", status_code=201)
def admin_create_character(
    payload: CharacterCreateRequest,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    admin, session = auth
    verify_csrf(request, session)
    if db.scalar(select(Character).where(Character.slug == payload.slug)):
        raise HTTPException(status_code=409, detail="Character slug already exists.")

    char = Character(
        slug=payload.slug,
        name=payload.name,
        gender=payload.gender,
        tagline=payload.tagline,
        description=payload.description,
        personality=payload.personality,
        speaking_style=payload.speaking_style,
        backstory=payload.backstory,
        affection_style=payload.affection_style,
        default_dynamic=payload.default_dynamic,
        mood_tags=payload.mood_tags,
        interests=payload.interests,
        language_preferences=payload.language_preferences,
        system_instructions=payload.system_instructions,
        welcome_message=payload.welcome_message,
        example_conversations=json.dumps(payload.example_conversations, ensure_ascii=False),
        is_enabled=payload.is_enabled,
        tier=payload.tier,
        sort_order=payload.sort_order,
    )
    db.add(char)
    db.flush()
    write_audit_log(db, action="character.created", actor_id=admin.id, target_type="character", target_id=char.id, details={"slug": char.slug})
    db.commit()
    return serialize_character(char)


@router.patch("/characters/{character_id}")
def admin_update_character(
    character_id: str,
    payload: CharacterUpdateRequest,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    admin, session = auth
    verify_csrf(request, session)
    char = get_character_by_id(db, character_id)
    if not char:
        raise HTTPException(status_code=404, detail="Character not found.")

    updates = payload.model_dump(exclude_unset=True)
    if "example_conversations" in updates and updates["example_conversations"] is not None:
        char.example_conversations = json.dumps(updates.pop("example_conversations"), ensure_ascii=False)
    for field, value in updates.items():
        setattr(char, field, value)

    write_audit_log(db, action="character.updated", actor_id=admin.id, target_type="character", target_id=char.id, details={"fields": list(updates.keys())})
    db.commit()
    return serialize_character(char)


@router.delete("/characters/{character_id}")
def admin_delete_character(
    character_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    admin, session = auth
    verify_csrf(request, session)
    char = get_character_by_id(db, character_id)
    if not char:
        raise HTTPException(status_code=404, detail="Character not found.")
    slug = char.slug
    db.delete(char)
    write_audit_log(db, action="character.deleted", actor_id=admin.id, target_type="character", target_id=character_id, details={"slug": slug})
    db.commit()
    return {"status": "deleted"}


@router.post("/characters/{character_id}/avatar")
async def admin_upload_avatar(
    character_id: str,
    request: Request,
    file: UploadFile = File(...),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    admin, session = auth
    verify_csrf(request, session)
    char = get_character_by_id(db, character_id)
    if not char or not _SAFE_SLUG_RE.match(char.slug):
        raise HTTPException(status_code=404, detail="Character not found.")

    ext = _ALLOWED_AVATAR_TYPES.get(file.content_type or "")
    if not ext:
        raise HTTPException(status_code=400, detail="Only JPG, PNG, and WebP avatars are permitted.")

    settings = get_settings()
    max_bytes = settings.max_avatar_size_mb * 1024 * 1024
    raw = await file.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise HTTPException(status_code=413, detail=f"Avatar exceeds {settings.max_avatar_size_mb} MB limit.")

    upload_root = Path(settings.upload_dir).resolve()
    upload_root.mkdir(parents=True, exist_ok=True)
    target = (upload_root / f"{char.slug}{ext}").resolve()
    if not str(target).startswith(str(upload_root) + "/"):
        raise HTTPException(status_code=400, detail="Invalid upload destination.")

    target.write_bytes(raw)
    char.avatar_url = f"/uploads/{char.slug}{ext}"
    write_audit_log(db, action="character.avatar_uploaded", actor_id=admin.id, target_type="character", target_id=char.id)
    db.commit()
    return {"avatar_url": char.avatar_url}


@router.get("/ai/settings")
async def get_ai_settings(auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session)) -> dict[str, Any]:
    health = await ai_engine.check_health()
    return {
        "primary_model": ai_engine.primary_model,
        "fallback_model": ai_engine.fallback_model,
        "temperature": ai_engine.temperature,
        "top_p": ai_engine.top_p,
        "max_tokens": ai_engine.max_tokens,
        "num_ctx": ai_engine.num_ctx,
        "concurrency_limit": ai_engine.concurrency_limit,
        "queue_max_size": ai_engine.queue_max_size,
        "rate_limit_per_user_per_minute": get_settings().rate_limit_per_user_per_minute,
        "health": health,
    }


@router.patch("/ai/settings")
async def update_ai_settings(
    payload: AISettingsUpdateRequest,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    admin, session = auth
    verify_csrf(request, session)
    try:
        primary_model = validate_model_tag(payload.primary_model) if payload.primary_model is not None else None
        fallback_model = validate_model_tag(payload.fallback_model) if payload.fallback_model is not None else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ai_engine.update_runtime_config(
        primary_model=primary_model,
        fallback_model=fallback_model,
        temperature=payload.temperature,
        top_p=payload.top_p,
        max_tokens=payload.max_tokens,
        num_ctx=payload.num_ctx,
        concurrency_limit=payload.concurrency_limit,
        queue_max_size=payload.queue_max_size,
    )
    setting = db.get(SystemSetting, "ai_runtime")
    if not setting:
        setting = SystemSetting(key="ai_runtime", category="ai", description="Runtime AI generation parameters")
        db.add(setting)
    setting.value_json = json.dumps(payload.model_dump(exclude_none=True))
    write_audit_log(db, action="ai.settings_updated", actor_id=admin.id, target_type="system_settings", target_id="ai_runtime", details=payload.model_dump(exclude_none=True))
    db.commit()
    return {"status": "updated", "health": await ai_engine.check_health()}


@router.get("/ai/catalog")
async def admin_ai_catalog(
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
) -> dict[str, Any]:
    reachable, installed, error = await ai_engine.list_installed_models(use_cache=False)
    items = [
        {**item, "installed": item["tag"] in installed}
        for item in RECOMMENDED_MODELS
    ]
    return {
        "ollama_reachable": reachable,
        "installed_models": installed,
        "recommended": items,
        "pull_status": ai_engine.get_pull_status(),
        "error": error,
    }


@router.post("/ai/pull")
async def admin_ai_pull_model(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    raw_model = str(body.get("model", "")).strip()
    try:
        model_tag = validate_model_tag(raw_model)
        status_payload = ai_engine.start_model_pull(model_tag)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    write_audit_log(
        db,
        action="ai.model_pull_started",
        actor_id=admin.id,
        target_type="ai_engine",
        target_id=model_tag,
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return status_payload


@router.get("/ai/pull-status")
def admin_ai_pull_status(
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
) -> dict[str, Any]:
    return ai_engine.get_pull_status()


@router.post("/ai/warmup")
async def admin_warmup_ai(
    request: Request,
    model: str | None = Query(default=None),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    admin, session = auth
    verify_csrf(request, session)
    result = await ai_engine.warmup(model_override=model)
    write_audit_log(
        db,
        action="ai.warmup",
        actor_id=admin.id,
        target_type="ai_engine",
        target_id=result.get("model") or "auto",
        details={"ok": result["ok"], "latency_ms": result["latency_ms"]},
    )
    db.commit()
    return result


@router.get("/conversations")
def list_conversation_metadata(
    flagged_only: bool = Query(default=False),
    bot_key: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Privacy-preserving metadata list: message text is NEVER returned here."""
    stmt = select(Conversation).order_by(Conversation.updated_at.desc())
    if flagged_only:
        stmt = stmt.where(Conversation.is_flagged.is_(True))
    if bot_key and bot_key.strip().lower() in ALL_BOT_KEYS:
        stmt = stmt.where(Conversation.bot_key == bot_key.strip().lower())
    convs = list(db.scalars(stmt.limit(limit)).all())
    items = []
    for c in convs:
        char = db.get(Character, c.character_id)
        items.append(
            {
                "id": c.id,
                "user_id": c.user_id,
                "character_name": char.name if char else "Deleted",
                "bot_key": getattr(c, "bot_key", "default") or "default",
                "channel": c.channel,
                "message_count": c.message_count,
                "detected_language": c.detected_language,
                "dynamic_mode": getattr(c, "dynamic_mode", "romantic"),
                "affection_score": int(getattr(c, "affection_score", 20) or 20),
                "affection_stage": getattr(c, "affection_stage", "Spark") or "Spark",
                "current_mood": getattr(c, "current_mood", "warm") or "warm",
                "custom_backstory": getattr(c, "custom_backstory", "") or "",
                "is_flagged": c.is_flagged,
                "flag_reason": c.flag_reason,
                "updated_at": c.updated_at.isoformat() if c.updated_at else None,
            }
        )
    return {"items": items}


@router.patch("/conversations/{conversation_id}/relationship")
async def admin_update_conversation_relationship(
    conversation_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Adjust conversation relationship vibe, affection meter, mood, or custom backstory (audited)."""
    from app.security.sanitize import safe_truncate

    admin, session = auth
    verify_csrf(request, session)
    conv = db.get(Conversation, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    body = await request.json()
    changes: dict[str, Any] = {}
    if "dynamic_mode" in body:
        mode = str(body["dynamic_mode"]).strip().lower()
        if mode not in VALID_DYNAMIC_MODES:
            raise HTTPException(status_code=400, detail="Invalid relationship dynamic mode.")
        conv.dynamic_mode = mode
        changes["dynamic_mode"] = mode
    if "affection_score" in body:
        try:
            score = int(body["affection_score"])
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="Affection score must be an integer (0-100).") from exc
        score = max(0, min(100, score))
        conv.affection_score = score
        conv.affection_stage = affection_stage_for_score(score)
        changes["affection_score"] = score
    if "current_mood" in body:
        mood = safe_truncate(str(body["current_mood"]).strip().lower(), 32)
        if not mood:
            raise HTTPException(status_code=400, detail="Mood cannot be empty.")
        conv.current_mood = mood
        changes["current_mood"] = mood
    if "custom_backstory" in body:
        story = safe_truncate(str(body["custom_backstory"]).strip(), 600)
        conv.custom_backstory = story
        changes["custom_backstory_len"] = len(story)

    if not changes:
        raise HTTPException(status_code=400, detail="No valid relationship fields supplied.")

    write_audit_log(
        db,
        action="conversation.relationship_updated",
        actor_id=admin.id,
        target_type="conversation",
        target_id=conversation_id,
        details=changes,
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return {
        "id": conv.id,
        "dynamic_mode": conv.dynamic_mode,
        "affection_score": conv.affection_score,
        "affection_stage": conv.affection_stage,
        "current_mood": conv.current_mood,
        "custom_backstory": conv.custom_backstory,
    }


@router.post("/conversations/{conversation_id}/moderate-view")
def audited_moderation_view(
    conversation_id: str,
    payload: ModerationAccessRequest,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Restricted, audited access for safety moderation only. Every view writes an immutable AuditLog entry."""
    admin, session = auth
    verify_csrf(request, session)
    conv = db.get(Conversation, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    write_audit_log(
        db,
        action="moderation.conversation_viewed",
        actor_id=admin.id,
        target_type="conversation",
        target_id=conversation_id,
        details={"reason": payload.reason},
        ip_address=request.client.host if request.client else "",
    )
    db.commit()

    messages = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(40)
        ).all()
    )
    messages.reverse()
    return {
        "conversation_id": conversation_id,
        "notice": "This access has been permanently recorded in the audit log.",
        "messages": [
            {
                "role": m.role,
                "content": m.content,
                "language": m.language,
                "inference_failed": m.inference_failed,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in messages
        ],
    }


@router.get("/billing/plans")
def list_plans(
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    plans = list(db.scalars(select(Plan).order_by(Plan.price_usd_cents.asc())).all())
    return {
        "items": [
            {
                "id": p.id,
                "code": p.code,
                "name": p.name,
                "description": p.description,
                "daily_message_limit": p.daily_message_limit,
                "context_message_limit": p.context_message_limit,
                "memory_item_limit": p.memory_item_limit,
                "allow_premium_characters": p.allow_premium_characters,
                "monthly_credits": p.monthly_credits,
                "price_usd_cents": p.price_usd_cents,
            }
            for p in plans
        ]
    }


@router.get("/billing/ledger")
def list_credit_ledger(
    limit: int = Query(default=100, ge=1, le=500),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    txs = list(db.scalars(select(CreditTransaction).order_by(CreditTransaction.created_at.desc()).limit(limit)).all())
    return {
        "items": [
            {
                "id": t.id,
                "user_id": t.user_id,
                "amount": t.amount,
                "balance_after": t.balance_after,
                "tx_type": t.tx_type,
                "reason": t.reason,
                "actor_admin_id": t.actor_admin_id,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in txs
        ]
    }


@router.get("/analytics")
def get_analytics(
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    dau = db.scalar(select(func.count(User.id)).where(User.last_active_at >= now - timedelta(days=1))) or 0
    wau = db.scalar(select(func.count(User.id)).where(User.last_active_at >= now - timedelta(days=7))) or 0
    mau = db.scalar(select(func.count(User.id)).where(User.last_active_at >= now - timedelta(days=30))) or 0

    char_rows = db.execute(
        select(Character.name, func.count(Message.id))
        .outerjoin(Message, Message.character_id == Character.id)
        .group_by(Character.id, Character.name)
        .order_by(func.count(Message.id).desc())
    ).all()

    avg_latency = db.scalar(
        select(func.avg(Message.latency_ms)).where(Message.role == "assistant", Message.latency_ms.is_not(None), Message.inference_failed.is_(False))
    )

    return {
        "dau": dau,
        "wau": wau,
        "mau": mau,
        "avg_latency_ms": round(float(avg_latency), 1) if avg_latency is not None else None,
        "messages_per_character": [{"character": name, "count": count} for name, count in char_rows],
        "resources": ai_engine.get_system_resources(),
    }


@router.get("/audit-logs")
def get_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    logs = list(db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)).all())
    return {
        "items": [
            {
                "id": entry.id,
                "actor_type": entry.actor_type,
                "actor_id": entry.actor_id,
                "action": entry.action,
                "target_type": entry.target_type,
                "target_id": entry.target_id,
                "details": entry.details_json,
                "created_at": entry.created_at.isoformat() if entry.created_at else None,
            }
            for entry in logs
        ]
    }


@router.get("/settings")
def get_system_settings(auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session)) -> dict[str, Any]:
    settings = get_settings()
    return {
        "app_name": settings.app_name,
        "app_env": settings.app_env,
        "public_base_url": settings.public_base_url,
        "telegram_mode": settings.effective_telegram_mode,
        "telegram_configured": settings.any_telegram_configured,
        "alina_configured": bool(settings.alina_bot_token.strip()),
        "ryan_configured": bool(settings.ryan_bot_token.strip()),
        "legacy_bot_configured": bool(settings.telegram_bot_token.strip()),
        "webhook_secret_configured": bool(settings.webhook_secret_token),
        "ollama_host": settings.ollama_host,
        "ollama_primary_model": ai_engine.primary_model,
        "ollama_fallback_model": ai_engine.fallback_model,
        "backup_dir": settings.backup_dir,
        "backup_retention_days": settings.backup_retention_days,
        "log_level": settings.log_level,
    }


@router.patch("/settings")
def update_system_settings(
    payload: SystemSettingsUpdateRequest,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    admin, session = auth
    verify_csrf(request, session)
    allowed_keys = {"support_contact", "backup_retention_days", "log_level", "public_base_url"}
    safe_updates = {k: v for k, v in payload.values.items() if k in allowed_keys}
    for key, val in safe_updates.items():
        row = db.get(SystemSetting, key)
        if not row:
            row = SystemSetting(key=key, category="system")
            db.add(row)
        row.value_json = json.dumps(val)
    write_audit_log(db, action="system.settings_updated", actor_id=admin.id, target_type="system_settings", details=safe_updates)
    db.commit()
    return {"status": "saved"}


@router.post("/characters/{character_id}/generate-avatar")
def admin_generate_svg_avatar(
    character_id: str,
    request: Request,
    palette: str | None = Query(default=None),
    motif: str = Query(default="orbital"),
    salt: str = Query(default=""),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Generate a distinct, zero-dependency SVG avatar icon on low-RAM ARM64 servers."""
    from app.services.avatar_service import save_generated_svg_avatar

    admin, session = auth
    verify_csrf(request, session)
    char = get_character_by_id(db, character_id)
    if not char:
        raise HTTPException(status_code=404, detail="Character not found.")

    avatar_url = save_generated_svg_avatar(
        name=char.name,
        slug=char.slug,
        palette=palette,
        motif=motif if motif in {"orbital", "prism", "monogram", "waves"} else "orbital",
        salt=salt,
    )
    char.avatar_url = avatar_url
    write_audit_log(
        db,
        action="character.avatar_generated",
        actor_id=admin.id,
        target_type="character",
        target_id=char.id,
        details={"palette": palette or "auto", "motif": motif},
    )
    db.commit()
    return {"avatar_url": avatar_url}


@router.post("/characters/{character_id}/duplicate", status_code=201)
def admin_duplicate_character(
    character_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    admin, session = auth
    verify_csrf(request, session)
    source = get_character_by_id(db, character_id)
    if not source:
        raise HTTPException(status_code=404, detail="Character not found.")

    idx = 2
    candidate_slug = f"{source.slug}-{idx}"
    while db.scalar(select(Character).where(Character.slug == candidate_slug)):
        idx += 1
        candidate_slug = f"{source.slug}-{idx}"

    clone = Character(
        slug=candidate_slug,
        name=f"{source.name} {idx}",
        gender=getattr(source, "gender", "female"),
        tagline=source.tagline,
        avatar_url="",
        description=source.description,
        personality=source.personality,
        speaking_style=source.speaking_style,
        backstory=getattr(source, "backstory", ""),
        affection_style=getattr(source, "affection_style", "warm, attentive & playfully teasing"),
        default_dynamic=getattr(source, "default_dynamic", "romantic"),
        mood_tags=getattr(source, "mood_tags", "warm, affectionate, teasing, caring"),
        interests=source.interests,
        language_preferences=source.language_preferences,
        system_instructions=source.system_instructions,
        welcome_message=source.welcome_message,
        example_conversations=source.example_conversations,
        is_enabled=False,
        tier=source.tier,
        sort_order=source.sort_order + 1,
    )
    db.add(clone)
    db.flush()
    write_audit_log(
        db,
        action="character.duplicated",
        actor_id=admin.id,
        target_type="character",
        target_id=clone.id,
        details={"source_slug": source.slug, "new_slug": clone.slug},
    )
    db.commit()
    return serialize_character(clone)


@router.get("/users/{user_id}/memories")
def admin_list_user_memories(
    user_id: str,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.memory_service import list_user_memories

    if not db.get(User, user_id):
        raise HTTPException(status_code=404, detail="User not found.")
    items = list_user_memories(db, user_id=user_id, limit=100)
    return {
        "items": [
            {
                "id": m.id,
                "category": m.category,
                "memory_key": m.memory_key,
                "memory_value": m.memory_value,
                "source": m.source,
                "character_id": m.character_id,
                "updated_at": m.updated_at.isoformat() if m.updated_at else None,
            }
            for m in items
        ]
    }


@router.delete("/users/{user_id}/memories/{memory_id}")
def admin_delete_user_memory(
    user_id: str,
    memory_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    from app.services.memory_service import delete_single_memory

    admin, session = auth
    verify_csrf(request, session)
    if not delete_single_memory(db, user_id=user_id, memory_id=memory_id):
        raise HTTPException(status_code=404, detail="Memory record not found.")
    write_audit_log(
        db,
        action="memory.deleted",
        actor_id=admin.id,
        target_type="user",
        target_id=user_id,
        details={"memory_id": memory_id},
    )
    db.commit()
    return {"status": "deleted"}


@router.get("/diagnostics")
async def admin_diagnostics(
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.diagnostics import run_diagnostics

    return await run_diagnostics(db)


@router.get("/backups")
def admin_list_backups(auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session)) -> dict[str, Any]:
    from app.services.backup_service import list_backups

    return {"items": list_backups()}


@router.post("/backups/create", status_code=201)
def admin_create_backup(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.backup_service import create_sqlite_backup

    admin, session = auth
    verify_csrf(request, session)
    try:
        info = create_sqlite_backup()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    write_audit_log(
        db,
        action="backup.created",
        actor_id=admin.id,
        target_type="backup",
        target_id=info["name"],
        details={"size_bytes": info["size_bytes"], "sha256": info["sha256"]},
    )
    db.commit()
    return info


@router.post("/characters/refresh-defaults")
def admin_refresh_default_characters(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Sync all 8 starter companions with updated distinctive personas, multi-language examples, and studio portraits without touching user chats."""
    from app.services.character_service import refresh_default_characters

    admin, session = auth
    verify_csrf(request, session)
    result = refresh_default_characters(db)
    write_audit_log(
        db,
        action="character.defaults_refreshed",
        actor_id=admin.id,
        target_type="character",
        target_id="defaults",
        details=result,
    )
    db.commit()
    return {"status": "refreshed", **result}


@router.post("/ai/test-chat")
async def admin_test_chat(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run a live prompt through the exact character prompt + local Ollama inference pipeline for rapid tuning."""
    from app.security.sanitize import detect_prompt_exfiltration, detect_unsafe_request, safe_truncate
    from app.services.language import detect_language
    from app.services.prompt_manager import build_character_prompt

    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    character_id = str(body.get("character_id", "")).strip()
    bot_key = str(body.get("bot_key", "default")).strip().lower()
    if bot_key not in ALL_BOT_KEYS:
        bot_key = "default"
    message = safe_truncate(str(body.get("message", "")).strip(), 600)
    response_mode = str(body.get("response_mode", "normal")).strip()
    if response_mode not in {"short", "normal", "detailed"}:
        response_mode = "normal"
    preferred_lang = str(body.get("preferred_language", "auto")).strip()
    if preferred_lang not in {"auto", "en", "ur", "roman_ur"}:
        preferred_lang = "auto"
    if not message:
        raise HTTPException(status_code=400, detail="Enter a test message.")

    bot_cfg = get_bot_runtime_config(db, bot_key) if bot_key in DUAL_BOT_KEYS else {}
    char = get_character_by_id(db, character_id) if character_id else None
    if not char and bot_key in DUAL_BOT_KEYS:
        slug = str(bot_cfg.get("default_character_slug") or bot_key).lower()
        char = db.scalar(select(Character).where(Character.slug == slug))
    if not char:
        chars = list_characters(db, enabled_only=True)
        char = chars[0] if chars else None
    if not char:
        raise HTTPException(status_code=404, detail="No characters available.")

    dynamic_mode = normalize_dynamic_mode(
        body.get("dynamic_mode"),
        fallback=str(bot_cfg.get("default_dynamic") or getattr(char, "default_dynamic", "romantic")),
    )

    if detect_prompt_exfiltration(message):
        return {"ok": True, "reply": "Blocked by prompt-exfiltration shield.", "blocked": "exfiltration", "latency_ms": 0, "model_used": "guardrail", "estimated_tokens": 0, "character": char.name}
    unsafe = detect_unsafe_request(message)
    if unsafe:
        return {"ok": True, "reply": f"Blocked by safety guardrail ({unsafe}).", "blocked": unsafe, "latency_ms": 0, "model_used": "guardrail", "estimated_tokens": 0, "character": char.name}

    dummy_user = User(
        display_name=admin.username,
        preferred_nickname=admin.username,
        preferred_language=preferred_lang,
        response_mode=response_mode,
        default_relationship_mode=dynamic_mode,
        memory_enabled=False,
    )
    detected_lang = detect_language(message, preferred=preferred_lang)
    assembled = build_character_prompt(
        character=char,
        user=dummy_user,
        memories=[],
        summary=None,
        recent_messages=[],
        user_message=message,
        detected_language=detected_lang,
        dynamic_mode_override=dynamic_mode,
        bot_key=bot_key,
        bot_addon=str(bot_cfg.get("system_prompt_addon") or ""),
        response_mode_override=response_mode,
        reply_tone=str(bot_cfg.get("reply_tone") or "natural"),
        introduce_peer=bool(bot_cfg.get("introduce_peer", True)),
        roman_urdu_boost=bool(bot_cfg.get("roman_urdu_boost", True)),
    )
    from app.services.conversation_service import _mode_max_tokens

    bot_max_tok = bot_cfg.get("max_tokens")
    max_tok = int(bot_max_tok) if bot_max_tok else _mode_max_tokens(response_mode, ai_engine.max_tokens)
    gen_kwargs: dict[str, Any] = {"max_tokens_override": max_tok}
    if bot_cfg.get("temperature") is not None:
        gen_kwargs["temperature_override"] = float(bot_cfg["temperature"])
    if str(bot_cfg.get("model_override") or "").strip():
        gen_kwargs["model_override"] = str(bot_cfg["model_override"]).strip()

    result = await ai_engine.generate_chat(assembled.messages, **gen_kwargs)
    return {
        "ok": result.ok,
        "reply": result.content if result.ok else (result.error_message or "Inference failed"),
        "latency_ms": result.latency_ms,
        "model_used": result.model_used,
        "estimated_tokens": assembled.estimated_tokens,
        "intent_hint": assembled.intent_hint,
        "detected_language": detected_lang,
        "dynamic_mode": dynamic_mode,
        "character": char.name,
        "error_code": result.error_code,
    }


@router.post("/security/test")
async def admin_security_test(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
) -> dict[str, Any]:
    """Dry-run any sample text against the live sanitization, PII, exfiltration, and intent classifiers."""
    from app.security.sanitize import (
        contains_sensitive_pii,
        detect_intent_hint,
        detect_prompt_exfiltration,
        detect_unsafe_request,
        strip_invisible_chars,
    )

    _, session = auth
    verify_csrf(request, session)
    body = await request.json()
    text = str(body.get("text", ""))[:1000]
    cleaned = strip_invisible_chars(text)
    return {
        "normalized_length": len(cleaned),
        "invisible_chars_removed": len(text) - len(cleaned),
        "prompt_exfiltration": detect_prompt_exfiltration(cleaned),
        "unsafe_category": detect_unsafe_request(cleaned),
        "contains_sensitive_pii": contains_sensitive_pii(cleaned),
        "intent_hint": detect_intent_hint(cleaned),
    }


@router.get("/telegram/broadcasts")
def admin_list_broadcasts(
    limit: int = Query(default=15, ge=1, le=50),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return recent broadcast campaigns from the immutable audit log."""
    logs = list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.action == "telegram.broadcast_sent")
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
        ).all()
    )
    items = []
    for entry in logs:
        try:
            details = json.loads(entry.details_json or "{}")
        except json.JSONDecodeError:
            details = {}
        items.append(
            {
                "id": entry.id,
                "bot_key": details.get("bot_key", entry.target_id or "all"),
                "audience": details.get("audience", "all"),
                "parse_mode": details.get("parse_mode", "plain"),
                "silent": bool(details.get("silent", False)),
                "sent": int(details.get("sent", 0)),
                "failed": int(details.get("failed", 0)),
                "per_bot": details.get("per_bot", {}),
                "preview": details.get("preview", ""),
                "created_at": entry.created_at.isoformat() if entry.created_at else None,
            }
        )
    return {"items": items}


@router.post("/telegram/broadcast")
async def admin_telegram_broadcast(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Send a rate-limited announcement to active Telegram users across Alina, Ryan, or both bots."""
    import asyncio
    import httpx
    from app.models.user import UserPreference

    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    text = str(body.get("message", "")).strip()
    dry_run = bool(body.get("dry_run", True))
    raw_bot = str(body.get("bot_key", "all")).strip().lower()
    audience = str(body.get("audience", "all")).strip().lower()
    parse_mode_raw = str(body.get("parse_mode", "plain")).strip()
    silent = bool(body.get("silent", False))

    if raw_bot not in {"all", *ALL_BOT_KEYS}:
        raise HTTPException(status_code=400, detail="bot_key must be all, alina, ryan, or default.")
    if audience not in {"all", "active_7d", "active_24h"}:
        raise HTTPException(status_code=400, detail="audience must be all, active_7d, or active_24h.")
    if parse_mode_raw.lower() not in {"plain", "html"}:
        raise HTTPException(status_code=400, detail="parse_mode must be plain or HTML.")
    if len(text) < 3 or len(text) > 1500:
        raise HTTPException(status_code=400, detail="Message must be between 3 and 1500 characters.")

    settings = get_settings()
    tg_apps = getattr(request.app.state, "telegram_apps", None) or {}
    if not tg_apps and getattr(request.app.state, "telegram_app", None):
        tg_apps = {"default": request.app.state.telegram_app}

    target_keys = list(DUAL_BOT_KEYS) if raw_bot == "all" else [raw_bot]
    if raw_bot == "all" and not any(settings.bot_token_for(k) or (k in tg_apps) for k in DUAL_BOT_KEYS):
        if settings.bot_token_for("default") or "default" in tg_apps:
            target_keys = ["default"]

    # Build active Telegram chat lookup with optional recency filter
    user_stmt = (
        select(TelegramAccount)
        .join(User, User.id == TelegramAccount.user_id)
        .where(User.status == "active", TelegramAccount.chat_id.is_not(None))
    )
    if audience == "active_7d":
        user_stmt = user_stmt.where(User.last_active_at >= datetime.now(timezone.utc) - timedelta(days=7))
    elif audience == "active_24h":
        user_stmt = user_stmt.where(User.last_active_at >= datetime.now(timezone.utc) - timedelta(hours=24))

    active_accounts = {
        acc.user_id: int(acc.chat_id)
        for acc in db.scalars(user_stmt).all()
        if acc.chat_id is not None
    }

    deliveries: list[tuple[str, int]] = []
    seen_pairs: set[tuple[str, int]] = set()
    per_bot_counts: dict[str, int] = {k: 0 for k in target_keys}

    for bk in target_keys:
        if bk == "default":
            for chat_id in active_accounts.values():
                pair = (bk, chat_id)
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    deliveries.append(pair)
                    per_bot_counts[bk] = per_bot_counts.get(bk, 0) + 1
        else:
            conv_uids = set(db.scalars(select(Conversation.user_id).where(Conversation.bot_key == bk)).all())
            msg_uids = set(db.scalars(select(Message.user_id).where(Message.bot_key == bk)).all())
            pref_uids = set(
                db.scalars(
                    select(UserPreference.user_id).where(
                        UserPreference.character_id.is_(None),
                        UserPreference.pref_key == f"bot:{bk}:last_seen",
                    )
                ).all()
            )
            for uid in conv_uids | msg_uids | pref_uids:
                chat_id = active_accounts.get(uid)
                if chat_id is not None:
                    pair = (bk, chat_id)
                    if pair not in seen_pairs:
                        seen_pairs.add(pair)
                        deliveries.append(pair)
                        per_bot_counts[bk] = per_bot_counts.get(bk, 0) + 1

    if dry_run:
        return {
            "dry_run": True,
            "bot_key": raw_bot,
            "audience": audience,
            "recipients": len(deliveries),
            "per_bot_recipients": per_bot_counts,
        }

    available_senders = {k: (k in tg_apps or bool(settings.bot_token_for(k))) for k in target_keys}
    if not any(available_senders.values()):
        raise HTTPException(
            status_code=503,
            detail="No Telegram bots are configured. Add ALINA_BOT_TOKEN / RYAN_BOT_TOKEN in .env.",
        )

    tg_parse_mode = "HTML" if parse_mode_raw.lower() == "html" else None
    sent = 0
    failed = 0
    per_bot_results: dict[str, dict[str, int]] = {k: {"sent": 0, "failed": 0} for k in target_keys}

    async with httpx.AsyncClient(timeout=12.0) as http_client:
        for bk, chat_id in deliveries:
            tg_app = tg_apps.get(bk)
            token = settings.bot_token_for(bk)
            ok = False
            if tg_app is not None:
                try:
                    await tg_app.bot.send_message(
                        chat_id=chat_id,
                        text=text,
                        parse_mode=tg_parse_mode,
                        disable_notification=silent,
                    )
                    ok = True
                except Exception:
                    ok = False
            elif token:
                payload_json: dict[str, Any] = {
                    "chat_id": chat_id,
                    "text": text,
                    "disable_notification": silent,
                }
                if tg_parse_mode:
                    payload_json["parse_mode"] = tg_parse_mode
                try:
                    resp = await http_client.post(f"https://api.telegram.org/bot{token}/sendMessage", json=payload_json)
                    ok = bool(resp.status_code == 200 and resp.json().get("ok"))
                except Exception:
                    ok = False

            if ok:
                sent += 1
                per_bot_results.setdefault(bk, {"sent": 0, "failed": 0})["sent"] += 1
            else:
                failed += 1
                per_bot_results.setdefault(bk, {"sent": 0, "failed": 0})["failed"] += 1
            await asyncio.sleep(0.06)

    write_audit_log(
        db,
        action="telegram.broadcast_sent",
        actor_id=admin.id,
        target_type="telegram",
        target_id=raw_bot,
        details={
            "bot_key": raw_bot,
            "audience": audience,
            "parse_mode": "HTML" if tg_parse_mode else "plain",
            "silent": silent,
            "sent": sent,
            "failed": failed,
            "per_bot": per_bot_results,
            "preview": text[:160],
            "length": len(text),
        },
    )
    db.commit()
    return {
        "dry_run": False,
        "bot_key": raw_bot,
        "audience": audience,
        "recipients": len(deliveries),
        "sent": sent,
        "failed": failed,
        "per_bot": per_bot_results,
    }


@router.post("/users/{user_id}/reset-quota")
def admin_reset_user_quota(
    user_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Reset a user's daily message count for today (audited)."""
    admin, session = auth
    verify_csrf(request, session)
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    today = date.today()
    usage = db.scalar(select(UsageRecord).where(UsageRecord.user_id == user.id, UsageRecord.usage_date == today))
    previous = usage.messages_sent if usage else 0
    if usage:
        usage.messages_sent = 0
    write_audit_log(
        db,
        action="user.quota_reset",
        actor_id=admin.id,
        target_type="user",
        target_id=user.id,
        details={"date": today.isoformat(), "previous_messages": previous},
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return {"user_id": user.id, "messages_today": 0, "previous": previous}


@router.get("/users/export-csv")
def admin_export_users_csv(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> Response:
    """Download a CSV snapshot of Telegram users (audited)."""
    import csv
    import io

    admin, _ = auth
    today = date.today()
    users = list(db.scalars(select(User).order_by(User.last_active_at.desc()).limit(2000)).all())

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["user_id", "display_name", "telegram_username", "telegram_user_id", "status", "plan", "character", "messages_today", "daily_limit", "credits", "language", "last_active_at"])
    for u in users:
        plan, _ = get_active_plan_for_user(db, u.id)
        usage = db.scalar(select(UsageRecord).where(UsageRecord.user_id == u.id, UsageRecord.usage_date == today))
        char = db.get(Character, u.selected_character_id) if u.selected_character_id else None
        writer.writerow([
            u.id,
            u.display_name,
            u.telegram_account.username if u.telegram_account else "",
            u.telegram_account.telegram_user_id if u.telegram_account else "",
            u.status,
            plan.code,
            char.name if char else "",
            usage.messages_sent if usage else 0,
            plan.daily_message_limit,
            u.credit_balance,
            u.preferred_language,
            u.last_active_at.isoformat() if u.last_active_at else "",
        ])

    write_audit_log(
        db,
        action="users.csv_exported",
        actor_id=admin.id,
        target_type="user",
        target_id="bulk",
        details={"rows": len(users)},
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="luvora-users.csv"'},
    )


@router.get("/audit-logs/export-csv")
def admin_export_audit_csv(
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> Response:
    """Download recent audit logs as CSV."""
    import csv
    import io

    logs = list(db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(2000)).all())
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["created_at", "actor_type", "actor_id", "action", "target_type", "target_id", "details"])
    for entry in logs:
        writer.writerow([
            entry.created_at.isoformat() if entry.created_at else "",
            entry.actor_type,
            entry.actor_id,
            entry.action,
            entry.target_type,
            entry.target_id,
            entry.details_json,
        ])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="luvora-audit-logs.csv"'},
    )


async def _probe_telegram_bot(bot_key: str) -> dict[str, Any]:
    """Read-only probe of Telegram Bot API getMe & getWebhookInfo for a single bot (never leaks token)."""
    import httpx

    settings = get_settings()
    key = normalize_bot_key(bot_key)
    token = settings.bot_token_for(key)
    spec = BOT_SPECS.get(key, BOT_SPECS["default"])
    if not token:
        return {
            "bot_key": key,
            "display_name": spec["display_name"],
            "ok": False,
            "configured": False,
            "mode": settings.effective_telegram_mode,
            "expected_webhook_url": settings.webhook_full_url_for(key),
            "error": f"Bot token for {spec['display_name']} is not configured.",
        }

    base = f"https://api.telegram.org/bot{token}"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            me_resp = await client.get(f"{base}/getMe")
            wh_resp = await client.get(f"{base}/getWebhookInfo")
        me_json = me_resp.json() if me_resp.headers.get("content-type", "").startswith("application/json") else {}
        wh_json = wh_resp.json() if wh_resp.headers.get("content-type", "").startswith("application/json") else {}
        me_res = me_json.get("result") or {}
        wh_res = wh_json.get("result") or {}
        return {
            "bot_key": key,
            "display_name": spec["display_name"],
            "ok": bool(me_json.get("ok")),
            "configured": True,
            "mode": settings.effective_telegram_mode,
            "username": me_res.get("username") or settings.bot_username_for(key),
            "first_name": me_res.get("first_name") or "",
            "webhook_url": wh_res.get("url") or "",
            "expected_webhook_url": settings.webhook_full_url_for(key),
            "pending_updates": int(wh_res.get("pending_update_count") or 0),
            "last_error_message": str(wh_res.get("last_error_message") or "")[:200],
            "error": "" if me_json.get("ok") else str(me_json.get("description") or "Telegram rejected token")[:120],
        }
    except Exception as exc:
        return {
            "bot_key": key,
            "display_name": spec["display_name"],
            "ok": False,
            "configured": True,
            "mode": settings.effective_telegram_mode,
            "expected_webhook_url": settings.webhook_full_url_for(key),
            "error": f"Telegram API check failed: {type(exc).__name__}",
        }


@router.post("/telegram/status")
async def admin_telegram_status(
    request: Request,
    bot_key: str | None = Query(default=None),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
) -> dict[str, Any]:
    """Probe Telegram Bot API getMe & getWebhookInfo for Alina, Ryan, or legacy bot (never leaks tokens)."""
    _, session = auth
    verify_csrf(request, session)
    settings = get_settings()
    if bot_key:
        return await _probe_telegram_bot(bot_key)

    configured_keys = settings.configured_bot_keys()
    if configured_keys == ["default"] or not configured_keys:
        return await _probe_telegram_bot("default")

    results = []
    for k in DUAL_BOT_KEYS:
        results.append(await _probe_telegram_bot(k))
    any_ok = any(r.get("ok") for r in results)
    return {
        "ok": any_ok,
        "configured": any(r.get("configured") for r in results),
        "mode": settings.effective_telegram_mode,
        "bots": results,
    }


@router.get("/bots")
async def admin_list_bots(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return status, webhook metadata, statistics, and independent configuration for Alina & Ryan bots."""
    settings = get_settings()
    tg_apps = getattr(request.app.state, "telegram_apps", None) or {}
    _, installed, _ = await ai_engine.list_installed_models(use_cache=True)
    model_options = list(dict.fromkeys([ai_engine.primary_model, ai_engine.fallback_model, *installed, *(m["tag"] for m in RECOMMENDED_MODELS)]))

    bots: list[dict[str, Any]] = []
    for key in DUAL_BOT_KEYS:
        spec = BOT_SPECS[key]
        cfg = get_bot_runtime_config(db, key)
        stats = get_bot_stats(db, key)
        char_slug = str(cfg.get("default_character_slug") or spec["default_character_slug"]).lower()
        bot_char = db.scalar(select(Character).where(Character.slug == char_slug))
        avatar_url = (bot_char.avatar_url if bot_char and bot_char.avatar_url and not bot_char.avatar_url.endswith(".svg") else f"/static/avatars/{key}.jpg")
        bots.append(
            {
                "bot_key": key,
                "display_name": spec["display_name"],
                "gender": spec["gender"],
                "peer_name": spec["peer_name"],
                "character_id": bot_char.id if bot_char else "",
                "avatar_url": avatar_url,
                "short_description": spec["short_description"],
                "token_configured": bool(settings.bot_token_for(key)),
                "configured_username": settings.bot_username_for(key),
                "mode": settings.effective_telegram_mode,
                "webhook_path": settings.webhook_path_for(key),
                "expected_webhook_url": settings.webhook_full_url_for(key),
                "webhook_secret_configured": bool(settings.webhook_secret_for(key)),
                "running_in_app": key in tg_apps,
                "stats": stats,
                "config": cfg,
            }
        )

    return {
        "telegram_mode": settings.effective_telegram_mode,
        "legacy_bot_configured": bool(settings.telegram_bot_token.strip()),
        "available_models": [m for m in model_options if m],
        "bots": bots,
    }


@router.post("/bots/{bot_key}/check")
async def admin_check_single_bot(
    bot_key: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
) -> dict[str, Any]:
    """Live Telegram API probe for a specific bot (Alina, Ryan, or default)."""
    _, session = auth
    verify_csrf(request, session)
    key = bot_key.strip().lower()
    if key not in ALL_BOT_KEYS:
        raise HTTPException(status_code=404, detail="Unknown bot key.")
    return await _probe_telegram_bot(key)


@router.patch("/bots/{bot_key}/config")
async def admin_update_bot_config(
    bot_key: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update independent runtime configuration for Alina or Ryan bot (audited)."""
    admin, session = auth
    verify_csrf(request, session)
    key = bot_key.strip().lower()
    if key not in ALL_BOT_KEYS:
        raise HTTPException(status_code=404, detail="Unknown bot key.")

    body = await request.json()
    try:
        saved = save_bot_runtime_config(db, key, body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    write_audit_log(
        db,
        action="bot.config_updated",
        actor_id=admin.id,
        target_type="telegram_bot",
        target_id=key,
        details={
            "enabled": saved.get("enabled"),
            "allow_character_switching": saved.get("allow_character_switching"),
            "show_start_photo": saved.get("show_start_photo"),
            "introduce_peer": saved.get("introduce_peer"),
            "roman_urdu_boost": saved.get("roman_urdu_boost"),
            "reply_tone": saved.get("reply_tone"),
            "model_override": saved.get("model_override"),
            "response_mode": saved.get("response_mode"),
            "default_dynamic": saved.get("default_dynamic"),
        },
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return {"bot_key": key, "config": saved}


@router.patch("/users/{user_id}/preferences")
async def admin_update_user_preferences(
    user_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update per-user language, response mode, communication style, or auto-memory toggle (audited)."""
    admin, session = auth
    verify_csrf(request, session)
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    body = await request.json()
    changes: dict[str, Any] = {}
    if "preferred_language" in body:
        lang = str(body["preferred_language"]).strip()
        if lang not in {"auto", "en", "ur", "roman_ur"}:
            raise HTTPException(status_code=400, detail="Invalid language preference.")
        user.preferred_language = lang
        changes["preferred_language"] = lang
    if "response_mode" in body:
        mode = str(body["response_mode"]).strip()
        if mode not in {"short", "normal", "detailed"}:
            raise HTTPException(status_code=400, detail="Invalid response mode.")
        user.response_mode = mode
        changes["response_mode"] = mode
    if "communication_style" in body and hasattr(user, "communication_style"):
        style = str(body["communication_style"]).strip()
        if style not in {"friendly", "playful", "calm", "concise"}:
            raise HTTPException(status_code=400, detail="Invalid communication style.")
        user.communication_style = style
        changes["communication_style"] = style
    if "memory_enabled" in body:
        mem_enabled = bool(body["memory_enabled"])
        user.memory_enabled = mem_enabled
        changes["memory_enabled"] = mem_enabled

    if not changes:
        raise HTTPException(status_code=400, detail="No valid preference fields provided.")

    write_audit_log(
        db,
        action="user.preferences_updated",
        actor_id=admin.id,
        target_type="user",
        target_id=user.id,
        details=changes,
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return {
        "user_id": user.id,
        "preferred_language": user.preferred_language,
        "response_mode": user.response_mode,
        "communication_style": getattr(user, "communication_style", "friendly"),
        "memory_enabled": bool(user.memory_enabled),
    }


@router.post("/characters/{character_id}/preview-prompt")
async def admin_preview_character_prompt(
    character_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Inspect the exact assembled dynamic prompt, matched 1-shot example, and token budget for a character."""
    from app.security.sanitize import safe_truncate
    from app.services.language import detect_language
    from app.services.prompt_manager import build_character_prompt

    admin, session = auth
    verify_csrf(request, session)
    char = get_character_by_id(db, character_id)
    if not char:
        raise HTTPException(status_code=404, detail="Character not found.")

    body = await request.json()
    message = safe_truncate(str(body.get("message", "Hello")).strip() or "Hello", 600)
    response_mode = str(body.get("response_mode", "normal")).strip()
    if response_mode not in {"short", "normal", "detailed"}:
        response_mode = "normal"
    preferred_lang = str(body.get("preferred_language", "auto")).strip()
    if preferred_lang not in {"auto", "en", "ur", "roman_ur"}:
        preferred_lang = "auto"
    dynamic_mode = normalize_dynamic_mode(body.get("dynamic_mode"), fallback=getattr(char, "default_dynamic", "romantic"))

    dummy_user = User(
        display_name=admin.username,
        preferred_nickname=admin.username,
        preferred_language=preferred_lang,
        response_mode=response_mode,
        default_relationship_mode=dynamic_mode,
        memory_enabled=False,
    )
    detected_lang = detect_language(message, preferred=preferred_lang)
    assembled = build_character_prompt(
        character=char,
        user=dummy_user,
        memories=[],
        summary=None,
        recent_messages=[],
        user_message=message,
        detected_language=detected_lang,
        dynamic_mode_override=dynamic_mode,
    )
    return {
        "character": char.name,
        "slug": char.slug,
        "detected_language": detected_lang,
        "dynamic_mode": dynamic_mode,
        "intent_hint": assembled.intent_hint,
        "estimated_tokens": assembled.estimated_tokens,
        "system_prompt": assembled.system_prompt,
        "messages": assembled.messages,
    }


@router.post("/ai/compare-characters")
async def admin_compare_characters(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run one prompt sequentially across 2-4 selected characters on the live local Ollama model for voice comparison."""
    from app.security.sanitize import detect_prompt_exfiltration, detect_unsafe_request, safe_truncate
    from app.services.character_service import get_character_gender
    from app.services.conversation_service import _mode_max_tokens
    from app.services.language import detect_language
    from app.services.prompt_manager import build_character_prompt

    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    message = safe_truncate(str(body.get("message", "")).strip(), 400)
    if not message:
        raise HTTPException(status_code=400, detail="Enter a prompt to compare character voices.")

    if detect_prompt_exfiltration(message):
        raise HTTPException(status_code=400, detail="Blocked by prompt-exfiltration shield.")
    unsafe = detect_unsafe_request(message)
    if unsafe:
        raise HTTPException(status_code=400, detail=f"Blocked by safety guardrail ({unsafe}).")

    response_mode = str(body.get("response_mode", "short")).strip()
    if response_mode not in {"short", "normal", "detailed"}:
        response_mode = "short"
    dynamic_mode = normalize_dynamic_mode(body.get("dynamic_mode"), fallback="romantic")

    group = str(body.get("group", "")).strip().lower()
    raw_ids = body.get("character_ids") or []
    targets: list[Character] = []

    if group in {"female", "male"}:
        targets = list_characters(db, enabled_only=True, gender=group)[:4]
    elif group == "top4":
        targets = list_characters(db, enabled_only=True)[:4]
    elif isinstance(raw_ids, list) and raw_ids:
        seen: set[str] = set()
        for item in raw_ids[:4]:
            key = str(item).strip()
            if not key or key in seen:
                continue
            found = get_character_by_id(db, key) or db.scalar(select(Character).where(Character.slug == key.lower()))
            if found and found.id not in seen:
                targets.append(found)
                seen.add(found.id)
    if not targets:
        targets = list_characters(db, enabled_only=True)[:4]
    if not targets:
        raise HTTPException(status_code=404, detail="No characters available to compare.")

    dummy_user = User(
        display_name=admin.username,
        preferred_nickname=admin.username,
        preferred_language="auto",
        response_mode=response_mode,
        default_relationship_mode=dynamic_mode,
        memory_enabled=False,
    )
    detected_lang = detect_language(message, preferred="auto")
    max_tok = _mode_max_tokens(response_mode, ai_engine.max_tokens)

    # Run sequentially to respect 1-OCPU ARM64 concurrency and avoid queue contention
    results: list[dict[str, Any]] = []
    for char in targets:
        assembled = build_character_prompt(
            character=char,
            user=dummy_user,
            memories=[],
            summary=None,
            recent_messages=[],
            user_message=message,
            detected_language=detected_lang,
            dynamic_mode_override=dynamic_mode,
        )
        res = await ai_engine.generate_chat(assembled.messages, max_tokens_override=max_tok)
        results.append(
            {
                "id": char.id,
                "slug": char.slug,
                "name": char.name,
                "gender": get_character_gender(char.slug, getattr(char, "gender", None)),
                "tagline": char.tagline,
                "avatar_url": char.avatar_url,
                "ok": res.ok,
                "reply": res.content if res.ok else (res.error_message or "Inference failed"),
                "latency_ms": res.latency_ms,
                "model_used": res.model_used,
                "estimated_tokens": assembled.estimated_tokens,
                "intent_hint": assembled.intent_hint,
                "detected_language": detected_lang,
                "dynamic_mode": dynamic_mode,
                "error_code": res.error_code,
            }
        )
    return {
        "message": message,
        "detected_language": detected_lang,
        "response_mode": response_mode,
        "dynamic_mode": dynamic_mode,
        "results": results,
    }
