"""Complete Admin Dashboard REST API routes."""

from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.admin.auth import (
    SESSION_COOKIE_NAME,
    authenticate_admin,
    create_admin_session,
    get_current_admin_session,
    verify_csrf,
)
from app.config import (
    get_settings,
    is_valid_telegram_token,
    mask_telegram_token,
    set_bot_token_override,
    sync_bot_env_file,
)
from app.database import check_database_health, get_db
from app.models.admin import AdminSession, AdminUser, AuditLog, SystemSetting
from app.models.billing import CreditTransaction, Plan, Subscription, UsageRecord
from app.models.character import Character
from app.models.conversation import Conversation, Message
from app.models.support import PromoCode, SubscriptionOrder, SupportTicket
from app.models.training import TrainingChunk, TrainingDocument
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
from app.services.cloud_ai_router import (
    DEFAULT_FAST_MODEL,
    DEFAULT_PRIMARY_MODEL,
    VALID_AI_MODES,
    cloud_ai_router,
    merge_submitted_keys,
    normalize_groq_model,
)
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

    pending_orders = db.scalar(select(func.count(SubscriptionOrder.id)).where(SubscriptionOrder.status == "pending")) or 0
    open_tickets = db.scalar(select(func.count(SupportTicket.id)).where(SupportTicket.status == "open")) or 0
    training_docs = db.scalar(select(func.count(TrainingDocument.id)).where(TrainingDocument.is_enabled.is_(True))) or 0
    training_chunks = db.scalar(select(func.count(TrainingChunk.id)).where(TrainingChunk.is_enabled.is_(True))) or 0
    training_hits = db.scalar(select(func.coalesce(func.sum(TrainingChunk.hit_count), 0))) or 0

    now_utc = datetime.now(timezone.utc)
    active_vip_rows = db.scalars(
        select(Subscription)
        .join(Plan, Plan.id == Subscription.plan_id)
        .where(
            Subscription.status == "active",
            Plan.code.not_in(["free", "admin"]),
        )
    ).all()
    active_vip_count = 0
    for s in active_vip_rows:
        exp = s.expires_at
        if exp is None or (exp if exp.tzinfo else exp.replace(tzinfo=timezone.utc)) > now_utc:
            active_vip_count += 1

    today_approved_orders = list(
        db.scalars(
            select(SubscriptionOrder).where(
                SubscriptionOrder.status == "approved",
                SubscriptionOrder.reviewed_at >= today_start,
            )
        ).all()
    )
    today_revenue_pkr = sum(int(getattr(o, "amount_pkr", 0) or 0) for o in today_approved_orders)
    today_revenue_usd_cents = sum(int(getattr(o, "amount_usd_cents", 0) or 0) for o in today_approved_orders)
    avg_latency = db.scalar(
        select(func.avg(Message.latency_ms)).where(
            Message.role == "assistant",
            Message.latency_ms.is_not(None),
            Message.inference_failed.is_(False),
        )
    )

    sup_spec = BOT_SPECS["support"]
    sup_cfg = get_bot_runtime_config(db, "support")
    sup_stats = get_bot_stats(db, "support")
    support_bot_summary = {
        "bot_key": "support",
        "display_name": sup_spec["display_name"],
        "token_configured": bool(settings.bot_token_for("support")),
        "username": settings.bot_username_for("support"),
        "enabled": bool(sup_cfg.get("enabled", True)),
        "running_in_app": "support" in tg_apps,
        "webhook_path": settings.webhook_path_for("support"),
        "stats": sup_stats,
        "pending_orders": pending_orders,
        "open_tickets": open_tickets,
    }

    return {
        "total_users": total_users,
        "active_users_24h": active_users,
        "active_vip_count": active_vip_count,
        "today_revenue_pkr": today_revenue_pkr,
        "today_revenue_usd_cents": today_revenue_usd_cents,
        "total_messages": total_messages,
        "today_messages": today_messages,
        "avg_latency_ms": round(float(avg_latency), 1) if avg_latency is not None else None,
        "enabled_characters": enabled_characters,
        "pending_orders": pending_orders,
        "open_tickets": open_tickets,
        "training_docs": training_docs,
        "training_chunks": training_chunks,
        "training_hits": int(training_hits),
        "database_status": "healthy" if db_ok else "error",
        "telegram_mode": settings.effective_telegram_mode,
        "telegram_configured": settings.any_telegram_configured,
        "alina_configured": bool(settings.alina_bot_token.strip()),
        "ryan_configured": bool(settings.ryan_bot_token.strip()),
        "support_configured": bool(settings.support_bot_token.strip()),
        "webhook_url": settings.webhook_full_url if settings.effective_telegram_mode == "webhook" else "",
        "bots_summary": bots_summary,
        "support_bot": support_bot_summary,
        "resources": ai_engine.get_system_resources(),
        "ai": ai_health,
    }


@router.get("/analytics/timeseries")
def get_analytics_timeseries(
    days: int = Query(default=7),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return 7-day or 30-day chart series for New Users, Daily Active Chats, and Revenue (PKR/USD)."""
    span = 30 if days >= 15 else 7
    today_d = datetime.now(timezone.utc).date()
    date_keys = [today_d - timedelta(days=offset) for offset in range(span - 1, -1, -1)]
    idx_map = {d: i for i, d in enumerate(date_keys)}

    new_users = [0] * span
    daily_chats = [0] * span
    revenue_pkr = [0] * span
    revenue_usd_cents = [0] * span

    start_dt = datetime.combine(date_keys[0], datetime.min.time(), tzinfo=timezone.utc)

    for (created_at,) in db.execute(select(User.created_at).where(User.created_at >= start_dt)).all():
        if created_at:
            d = created_at.date()
            if d in idx_map:
                new_users[idx_map[d]] += 1

    for (created_at,) in db.execute(select(Message.created_at).where(Message.created_at >= start_dt)).all():
        if created_at:
            d = created_at.date()
            if d in idx_map:
                daily_chats[idx_map[d]] += 1

    orders = db.scalars(
        select(SubscriptionOrder).where(
            SubscriptionOrder.status == "approved",
            SubscriptionOrder.reviewed_at >= start_dt,
        )
    ).all()
    for o in orders:
        if o.reviewed_at:
            d = o.reviewed_at.date()
            if d in idx_map:
                i = idx_map[d]
                revenue_pkr[i] += int(getattr(o, "amount_pkr", 0) or 0)
                revenue_usd_cents[i] += int(getattr(o, "amount_usd_cents", 0) or 0)

    return {
        "days": span,
        "labels": [d.strftime("%b %d") for d in date_keys],
        "new_users": new_users,
        "daily_chats": daily_chats,
        "revenue_pkr": revenue_pkr,
        "revenue_usd_cents": revenue_usd_cents,
        "totals": {
            "new_users": sum(new_users),
            "daily_chats": sum(daily_chats),
            "revenue_pkr": sum(revenue_pkr),
            "revenue_usd_cents": sum(revenue_usd_cents),
        },
    }


@router.get("/users")
def list_users(
    q: str = Query(default="", max_length=100),
    status_filter: str = Query(default="all"),
    segment: str = Query(default="all"),
    channel: str = Query(default="all"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(User).order_by(User.last_active_at.desc())
    if status_filter in {"active", "suspended", "blocked"}:
        stmt = stmt.where(User.status == status_filter)
    seg = (segment or "all").strip().lower()
    if seg == "banned":
        stmt = stmt.where(User.status.in_(["blocked", "suspended"]))
    chan = (channel or "all").strip().lower()
    if chan not in {"all", "telegram", "whatsapp"}:
        chan = "all"
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.outerjoin(TelegramAccount, TelegramAccount.user_id == User.id).where(
            (User.display_name.ilike(like))
            | (User.preferred_nickname.ilike(like))
            | (User.whatsapp_phone.ilike(like))
            | (TelegramAccount.username.ilike(like))
        )

    all_matching = list(db.scalars(stmt).all())
    today = date.today()
    items: list[dict[str, Any]] = []
    all_count = 0
    telegram_count = 0
    whatsapp_count = 0

    for u in all_matching:
        plan, sub = get_active_plan_for_user(db, u.id)
        is_vip = plan.code not in {"free", "admin"} and sub is not None
        has_expired = bool(
            not is_vip
            and db.scalar(
                select(func.count(Subscription.id)).where(
                    Subscription.user_id == u.id,
                    Subscription.status == "expired",
                )
            )
        )
        if seg == "vip" and not is_vip:
            continue
        if seg == "free" and (is_vip or plan.code != "free"):
            continue
        if seg == "expired" and not has_expired:
            continue

        has_tg = u.telegram_account is not None
        has_wa = bool(u.whatsapp_phone)
        all_count += 1
        if has_tg:
            telegram_count += 1
        if has_wa:
            whatsapp_count += 1

        if chan == "telegram" and not has_tg:
            continue
        if chan == "whatsapp" and not has_wa:
            continue

        channels: list[str] = []
        if has_tg:
            channels.append("telegram")
        if has_wa:
            channels.append("whatsapp")

        usage = db.scalar(select(UsageRecord).where(UsageRecord.user_id == u.id, UsageRecord.usage_date == today))
        char = db.get(Character, u.selected_character_id) if u.selected_character_id else None
        bonus_msgs = int(getattr(sub, "bonus_messages", 0) or 0) if sub else 0
        is_unlimited = bool(plan.code == "unlimited" or int(plan.daily_message_limit) >= 999999)
        from app.services.age_verification import get_age_verification_status

        age_st = get_age_verification_status(db, u.id)
        items.append(
            {
                "id": u.id,
                "display_name": u.display_name,
                "telegram_username": u.telegram_account.username if u.telegram_account else None,
                "telegram_user_id": u.telegram_account.telegram_user_id if u.telegram_account else None,
                "whatsapp_phone": u.whatsapp_phone or None,
                "channels": channels,
                "status": u.status,
                "plan": plan.code,
                "plan_name": plan.name,
                "is_vip": is_vip,
                "is_unlimited": is_unlimited,
                "age_verified": bool(age_st["verified"]),
                "age_under_18": bool(age_st["under_18_blocked"]),
                "age_years": age_st["age"],
                "has_expired_sub": has_expired,
                "subscription_expires_at": sub.expires_at.isoformat() if sub and sub.expires_at else None,
                "bonus_messages": bonus_msgs,
                "referral_count": int(getattr(u, "referral_count", 0) or 0),
                "selected_character": char.name if char else None,
                "messages_today": usage.messages_sent if usage else 0,
                "daily_limit": 999999 if is_unlimited else int(plan.daily_message_limit) + max(0, bonus_msgs),
                "credit_balance": u.credit_balance,
                "preferred_language": u.preferred_language,
                "response_mode": u.response_mode,
                "communication_style": getattr(u, "communication_style", "friendly"),
                "memory_enabled": bool(u.memory_enabled),
                "last_active_at": u.last_active_at.isoformat() if u.last_active_at else None,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
        )
    total = len(items)
    return {
        "total": total,
        "all_count": all_count,
        "telegram_count": telegram_count,
        "whatsapp_count": whatsapp_count,
        "channel": chan,
        "items": items[offset : offset + limit],
    }


@router.post("/users/{user_id}/grant-plan")
async def admin_grant_or_extend_plan(
    user_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Manually grant a plan, extend active expiry days, or add bonus daily messages."""
    from app.services.usage_service import extend_or_grant_plan

    admin, session = auth
    verify_csrf(request, session)
    if not db.get(User, user_id):
        raise HTTPException(status_code=404, detail="User not found.")
    body = await request.json()
    plan_code = str(body.get("plan_code", "premium")).strip().lower()
    extend_days = max(0, min(3650, int(body.get("extend_days") if body.get("extend_days") is not None else 30)))
    bonus_messages = max(0, min(10000, int(body.get("bonus_messages") or 0)))
    try:
        sub = extend_or_grant_plan(
            db,
            user_id=user_id,
            plan_code=plan_code,
            extend_days=extend_days,
            bonus_messages=bonus_messages,
            actor_admin_id=admin.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return {
        "subscription_id": sub.id,
        "plan_code": plan_code,
        "bonus_messages": int(getattr(sub, "bonus_messages", 0) or 0),
        "expires_at": sub.expires_at.isoformat() if sub.expires_at else None,
    }


@router.post("/users/{user_id}/unlimited")
async def admin_toggle_unlimited_access(
    user_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Grant or revoke lifetime unlimited access for a user (audited)."""
    from app.services.usage_service import seed_default_plans

    admin, session = auth
    verify_csrf(request, session)
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    try:
        body = await request.json()
    except Exception:
        body = {}
    enabled = bool(body.get("enabled", True))
    seed_default_plans(db)

    if enabled:
        sub = assign_plan(
            db,
            user_id=user_id,
            plan_code="unlimited",
            days=36500,
            actor_admin_id=admin.id,
            provider="admin_unlimited",
        )
        action_name = "user.unlimited_granted"
    else:
        sub = assign_plan(
            db,
            user_id=user_id,
            plan_code="free",
            days=30,
            actor_admin_id=admin.id,
            provider="admin_unlimited_revoked",
        )
        action_name = "user.unlimited_revoked"

    write_audit_log(
        db,
        action=action_name,
        actor_id=admin.id,
        target_type="user",
        target_id=user_id,
        details={"enabled": enabled, "display_name": (user.display_name or "")[:80]},
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return {
        "ok": True,
        "user_id": user_id,
        "is_unlimited": enabled,
        "plan_code": "unlimited" if enabled else "free",
        "subscription_id": sub.id,
        "expires_at": None,
    }


@router.post("/users/{user_id}/age-verify")
async def admin_update_age_verification(
    user_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Admin override for 18+ Mature Romance age gate ('verify' | 'reset' | 'block', audited)."""
    from app.services.age_verification import admin_set_age_verification

    admin, session = auth
    verify_csrf(request, session)
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    try:
        body = await request.json()
    except Exception:
        body = {}
    action = str(body.get("action") or "").strip().lower()
    try:
        status = admin_set_age_verification(db, user_id, action)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    write_audit_log(
        db,
        action=f"user.age_verify_{action}",
        actor_id=admin.id,
        target_type="user",
        target_id=user_id,
        details={"action": action, "verified": bool(status["verified"]), "under_18_blocked": bool(status["under_18_blocked"])},
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return {"ok": True, "user_id": user_id, **status}


@router.delete("/users/{user_id}")
def admin_delete_user(
    user_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Permanently delete a user and all isolated records (orders, proofs, tickets, chats, memories)."""
    from app.services.usage_service import delete_user_account

    admin, session = auth
    verify_csrf(request, session)
    deleted = delete_user_account(
        db,
        user_id,
        actor_admin_id=admin.id,
        ip_address=request.client.host if request.client else "",
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="User not found.")
    db.commit()
    return {"status": "deleted", "user_id": user_id}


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


@router.get("/ai/groq")
async def get_groq_settings(
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
) -> dict[str, Any]:
    """Return Groq Cloud multi-key router status with strictly masked API keys."""
    return cloud_ai_router.get_status()


@router.put("/ai/groq")
async def update_groq_settings(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Save Groq Cloud mode, models, and API keys (preserving unchanged masked entries)."""
    admin, session = auth
    verify_csrf(request, session)
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload.") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Expected a JSON object.")

    raw_mode = body.get("mode")
    mode = str(raw_mode).strip() if raw_mode is not None else cloud_ai_router.mode
    if mode not in VALID_AI_MODES:
        raise HTTPException(status_code=400, detail=f"Invalid AI mode. Choose one of: {', '.join(VALID_AI_MODES)}.")

    try:
        primary_model = normalize_groq_model(
            validate_model_tag(str(body.get("primary_model") or cloud_ai_router.primary_model or DEFAULT_PRIMARY_MODEL)),
            fallback=DEFAULT_PRIMARY_MODEL,
        )
        fast_model = normalize_groq_model(
            validate_model_tag(str(body.get("fast_model") or cloud_ai_router.fast_model or DEFAULT_FAST_MODEL)),
            fallback=DEFAULT_FAST_MODEL,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    timeout_seconds = cloud_ai_router.timeout_seconds
    if body.get("timeout_seconds") is not None:
        try:
            timeout_seconds = max(2.0, min(30.0, float(body["timeout_seconds"])))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="timeout_seconds must be a number.") from exc

    clear_keys = bool(body.get("clear_keys", False))
    existing_keys = cloud_ai_router.get_raw_keys_copy()
    if clear_keys:
        final_keys: list[str] = []
    elif "api_keys_text" in body and body.get("api_keys_text") is not None:
        final_keys = merge_submitted_keys(str(body.get("api_keys_text")), existing_keys, clear_keys=False)
    else:
        final_keys = existing_keys

    setting = db.get(SystemSetting, "groq_cloud")
    if not setting:
        setting = SystemSetting(
            key="groq_cloud",
            category="ai",
            description="Groq Cloud multi-key AI router configuration",
        )
        db.add(setting)
    setting.value_json = json.dumps(
        {
            "mode": mode,
            "api_keys": final_keys,
            "primary_model": primary_model,
            "fast_model": fast_model,
            "timeout_seconds": timeout_seconds,
        }
    )

    cloud_ai_router.configure(
        keys=final_keys,
        mode=mode,
        primary_model=primary_model,
        fast_model=fast_model,
        timeout_seconds=timeout_seconds,
        source="db" if final_keys else "none",
    )
    cloud_ai_router._last_db_json = setting.value_json
    cloud_ai_router._last_db_sync_ts = time.monotonic()
    write_audit_log(
        db,
        action="ai.groq_updated",
        actor_id=admin.id,
        target_type="system_settings",
        target_id="groq_cloud",
        details={
            "mode": mode,
            "key_count": len(final_keys),
            "primary_model": primary_model,
            "fast_model": fast_model,
            "cleared": clear_keys,
        },
    )
    db.commit()
    return {"status": "updated", "groq": cloud_ai_router.get_status()}


@router.post("/ai/groq/test")
async def test_groq_keys(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
) -> dict[str, Any]:
    """Test all configured (or submitted) Groq API keys in parallel and report per-key health."""
    _admin, session = auth
    verify_csrf(request, session)
    keys_to_test = cloud_ai_router.get_raw_keys_copy()
    try:
        raw_body = await request.body()
        if raw_body.strip():
            body = json.loads(raw_body)
            if isinstance(body, dict) and body.get("api_keys_text") is not None:
                keys_to_test = merge_submitted_keys(str(body.get("api_keys_text")), keys_to_test, clear_keys=False)
    except Exception:
        pass

    if not keys_to_test:
        return {"results": [], "total": 0, "valid": 0, "rate_limited": 0, "invalid": 0}

    results = await cloud_ai_router.test_all_keys(keys_to_test)
    valid = sum(1 for r in results if r.get("status") == "valid")
    rate_limited = sum(1 for r in results if r.get("status") == "rate_limited")
    invalid = sum(1 for r in results if r.get("status") == "invalid")
    return {
        "results": results,
        "total": len(results),
        "valid": valid,
        "rate_limited": rate_limited,
        "invalid": invalid,
        "groq": cloud_ai_router.get_status(),
    }


@router.get("/ai/catalog")
async def admin_ai_catalog(
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
) -> dict[str, Any]:
    ollama_disabled = cloud_ai_router.mode == "groq_only"
    if ollama_disabled:
        reachable, installed, error = False, [], None
    else:
        reachable, installed, error = await ai_engine.list_installed_models(use_cache=False)
    items = [
        {**item, "installed": item["tag"] in installed}
        for item in RECOMMENDED_MODELS
    ]
    return {
        "ollama_reachable": reachable,
        "ollama_disabled": ollama_disabled,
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
                "price_pkr": int(getattr(p, "price_pkr", 0) or 0),
                "duration_days": int(getattr(p, "duration_days", 30) or 30),
                "perks_text": str(getattr(p, "perks_text", "") or ""),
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
    from app.services.training_service import retrieve_training_context

    detected_lang = detect_language(message, preferred=preferred_lang)
    retrieved = retrieve_training_context(
        db,
        bot_key=bot_key if bot_key != "default" else "all",
        query=message,
        max_chunks=2,
        max_chars=380,
        record_hits=False,
    )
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
        training_notes=retrieved.notes_text,
        training_example=retrieved.matched_example,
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
        "training_matches": [
            {"title": m.document_title, "score": m.score, "category": m.category, "content": m.content}
            for m in retrieved.matches
        ],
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
    """Send a rate-limited (~20 msgs/s) rich announcement with optional image & CTA button to targeted segments."""
    import asyncio
    from urllib.parse import urlparse
    import httpx
    from app.models.user import UserPreference

    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    text = str(body.get("message", "")).strip()
    dry_run = bool(body.get("dry_run", True))
    raw_bot = str(body.get("bot_key", "all")).strip().lower()
    channel = str(body.get("channel", "telegram")).strip().lower()
    audience = str(body.get("audience", "all")).strip().lower()
    segment = str(body.get("segment", "all")).strip().lower()
    parse_mode_raw = str(body.get("parse_mode", "plain")).strip()
    silent = bool(body.get("silent", False))
    image_url = str(body.get("image_url", "")).strip()
    cta_text = str(body.get("cta_text", "")).strip()[:64]
    cta_url = str(body.get("cta_url", "")).strip()[:300]

    if raw_bot not in {"all", *ALL_BOT_KEYS}:
        raise HTTPException(status_code=400, detail="bot_key must be all, alina, ryan, support, or default.")
    if channel not in {"telegram", "whatsapp", "both"}:
        raise HTTPException(status_code=400, detail="channel must be telegram, whatsapp, or both.")
    if audience not in {"all", "active_7d", "active_24h"}:
        raise HTTPException(status_code=400, detail="audience must be all, active_7d, or active_24h.")
    if segment not in {"all", "free", "expired_vip", "active_vip"}:
        raise HTTPException(status_code=400, detail="segment must be all, free, expired_vip, or active_vip.")
    if parse_mode_raw.lower() not in {"plain", "html"}:
        raise HTTPException(status_code=400, detail="parse_mode must be plain or HTML.")
    if len(text) < 3 or len(text) > 1500:
        raise HTTPException(status_code=400, detail="Message must be between 3 and 1500 characters.")

    def _safe_https_url(val: str) -> str:
        if not val:
            return ""
        parsed = urlparse(val)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise HTTPException(status_code=400, detail="URLs must start with http:// or https://.")
        host = (parsed.hostname or "").lower()
        if host in {"localhost", "127.0.0.1", "0.0.0.0", "169.254.169.254"}:
            raise HTTPException(status_code=400, detail="Internal/loopback URLs are not allowed.")
        return val

    safe_image_url = _safe_https_url(image_url)
    safe_cta_url = _safe_https_url(cta_url) if cta_text else ""

    settings = get_settings()
    tg_apps = getattr(request.app.state, "telegram_apps", None) or {}
    if not tg_apps and getattr(request.app.state, "telegram_app", None):
        tg_apps = {"default": request.app.state.telegram_app}

    target_keys = list(DUAL_BOT_KEYS) if raw_bot == "all" else [raw_bot]
    if raw_bot == "all" and not any(settings.bot_token_for(k) or (k in tg_apps) for k in DUAL_BOT_KEYS):
        if settings.bot_token_for("default") or "default" in tg_apps:
            target_keys = ["default"]

    user_stmt = (
        select(TelegramAccount)
        .join(User, User.id == TelegramAccount.user_id)
        .where(User.status == "active", TelegramAccount.chat_id.is_not(None))
    )
    if audience == "active_7d":
        user_stmt = user_stmt.where(User.last_active_at >= datetime.now(timezone.utc) - timedelta(days=7))
    elif audience == "active_24h":
        user_stmt = user_stmt.where(User.last_active_at >= datetime.now(timezone.utc) - timedelta(hours=24))

    active_accounts: dict[str, int] = {}
    for acc in db.scalars(user_stmt).all():
        if acc.chat_id is None:
            continue
        if segment != "all":
            plan, sub = get_active_plan_for_user(db, acc.user_id)
            is_vip = plan.code not in {"free", "admin"} and sub is not None
            if segment == "active_vip" and not is_vip:
                continue
            if segment == "free" and is_vip:
                continue
            if segment == "expired_vip":
                has_exp = bool(
                    not is_vip
                    and db.scalar(
                        select(func.count(Subscription.id)).where(
                            Subscription.user_id == acc.user_id,
                            Subscription.status == "expired",
                        )
                    )
                )
                if not has_exp:
                    continue
        active_accounts[acc.user_id] = int(acc.chat_id)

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
            matched_uids = conv_uids | msg_uids | pref_uids
            # For segment-targeted broadcasts on support/default, include matching users even without bot conversation history
            if not matched_uids and segment != "all":
                matched_uids = set(active_accounts.keys())
            for uid in matched_uids:
                chat_id = active_accounts.get(uid)
                if chat_id is not None:
                    pair = (bk, chat_id)
                    if pair not in seen_pairs:
                        seen_pairs.add(pair)
                        deliveries.append(pair)
                        per_bot_counts[bk] = per_bot_counts.get(bk, 0) + 1

    # Collect optional WhatsApp recipients when channel is whatsapp or both
    wa_phones: list[str] = []
    if channel in {"whatsapp", "both"}:
        wa_stmt = select(User).where(User.status == "active", User.whatsapp_phone.is_not(None))
        if audience == "active_7d":
            wa_stmt = wa_stmt.where(User.last_active_at >= datetime.now(timezone.utc) - timedelta(days=7))
        elif audience == "active_24h":
            wa_stmt = wa_stmt.where(User.last_active_at >= datetime.now(timezone.utc) - timedelta(hours=24))
        for wu in db.scalars(wa_stmt).all():
            if not wu.whatsapp_phone:
                continue
            if segment != "all":
                plan, sub = get_active_plan_for_user(db, wu.id)
                is_vip = plan.code not in {"free", "admin"} and sub is not None
                if segment == "active_vip" and not is_vip:
                    continue
                if segment == "free" and is_vip:
                    continue
                if segment == "expired_vip":
                    has_exp = bool(
                        not is_vip
                        and db.scalar(
                            select(func.count(Subscription.id)).where(
                                Subscription.user_id == wu.id,
                                Subscription.status == "expired",
                            )
                        )
                    )
                    if not has_exp:
                        continue
            wa_phones.append(wu.whatsapp_phone)

    if channel == "whatsapp":
        deliveries = []
        per_bot_counts = {"whatsapp": len(wa_phones)}
    elif channel == "both":
        per_bot_counts["whatsapp"] = len(wa_phones)

    if dry_run:
        return {
            "dry_run": True,
            "channel": channel,
            "bot_key": raw_bot,
            "audience": audience,
            "segment": segment,
            "recipients": len(deliveries) + len(wa_phones),
            "per_bot_recipients": per_bot_counts,
        }

    available_senders = {k: (k in tg_apps or bool(settings.bot_token_for(k))) for k in target_keys}
    if channel in {"telegram", "both"} and not any(available_senders.values()) and not wa_phones:
        raise HTTPException(
            status_code=503,
            detail="No Telegram bots are configured. Add ALINA_BOT_TOKEN / RYAN_BOT_TOKEN in .env.",
        )

    tg_parse_mode = "HTML" if parse_mode_raw.lower() == "html" else None
    reply_markup_dict = {"inline_keyboard": [[{"text": cta_text, "url": safe_cta_url}]]} if (cta_text and safe_cta_url) else None
    tg_markup = None
    if reply_markup_dict:
        try:
            from telegram import InlineKeyboardButton, InlineKeyboardMarkup
            tg_markup = InlineKeyboardMarkup([[InlineKeyboardButton(cta_text, url=safe_cta_url)]])
        except Exception:
            tg_markup = None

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
                    if safe_image_url:
                        send_photo_kwargs: dict[str, Any] = {
                            "chat_id": chat_id,
                            "photo": safe_image_url,
                            "caption": text[:1024],
                            "parse_mode": tg_parse_mode,
                            "disable_notification": silent,
                        }
                        if tg_markup is not None:
                            send_photo_kwargs["reply_markup"] = tg_markup
                        await tg_app.bot.send_photo(**send_photo_kwargs)
                    else:
                        send_msg_kwargs: dict[str, Any] = {
                            "chat_id": chat_id,
                            "text": text,
                            "parse_mode": tg_parse_mode,
                            "disable_notification": silent,
                        }
                        if tg_markup is not None:
                            send_msg_kwargs["reply_markup"] = tg_markup
                        await tg_app.bot.send_message(**send_msg_kwargs)
                    ok = True
                except Exception:
                    ok = False
            elif token:
                endpoint = "sendPhoto" if safe_image_url else "sendMessage"
                payload_json: dict[str, Any] = (
                    {"chat_id": chat_id, "photo": safe_image_url, "caption": text[:1024], "disable_notification": silent}
                    if safe_image_url
                    else {"chat_id": chat_id, "text": text, "disable_notification": silent}
                )
                if tg_parse_mode:
                    payload_json["parse_mode"] = tg_parse_mode
                if reply_markup_dict:
                    payload_json["reply_markup"] = reply_markup_dict
                try:
                    resp = await http_client.post(f"https://api.telegram.org/bot{token}/{endpoint}", json=payload_json)
                    ok = bool(resp.status_code == 200 and resp.json().get("ok"))
                except Exception:
                    ok = False

            if ok:
                sent += 1
                per_bot_results.setdefault(bk, {"sent": 0, "failed": 0})["sent"] += 1
            else:
                failed += 1
                per_bot_results.setdefault(bk, {"sent": 0, "failed": 0})["failed"] += 1
            await asyncio.sleep(0.05)  # ~20 msgs/sec Telegram rate limit

    if channel in {"whatsapp", "both"} and wa_phones:
        from app.services.whatsapp_service import waha_send_text

        wa_sent = 0
        wa_failed = 0
        plain_wa = re.sub(r"<[^>]+>", "", text)
        if safe_cta_url:
            plain_wa = f"{plain_wa}\n\n{cta_text or 'Link'}: {safe_cta_url}"
        for wp in wa_phones:
            ok_wa = await waha_send_text(wp, plain_wa)
            if ok_wa:
                wa_sent += 1
                sent += 1
            else:
                wa_failed += 1
                failed += 1
            import random
            await asyncio.sleep(random.uniform(0.5, 1.5))  # random jitter for WhatsApp anti-ban
        per_bot_results["whatsapp"] = {"sent": wa_sent, "failed": wa_failed}

    write_audit_log(
        db,
        action="telegram.broadcast_sent",
        actor_id=admin.id,
        target_type="telegram",
        target_id=raw_bot,
        details={
            "bot_key": raw_bot,
            "audience": audience,
            "segment": segment,
            "has_image": bool(safe_image_url),
            "has_cta": bool(safe_cta_url),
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
        "segment": segment,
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
        tok = settings.bot_token_for(key)
        bots.append(
            {
                "bot_key": key,
                "display_name": spec["display_name"],
                "gender": spec["gender"],
                "peer_name": spec["peer_name"],
                "character_id": bot_char.id if bot_char else "",
                "avatar_url": avatar_url,
                "short_description": spec["short_description"],
                "token_configured": bool(tok),
                "masked_token": mask_telegram_token(tok),
                "token_source": settings.bot_token_source_for(key),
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

    sup_spec = BOT_SPECS["support"]
    sup_cfg = get_bot_runtime_config(db, "support")
    sup_stats = get_bot_stats(db, "support")
    sup_tok = settings.bot_token_for("support")
    support_bot = {
        "bot_key": "support",
        "display_name": sup_spec["display_name"],
        "gender": sup_spec["gender"],
        "peer_name": sup_spec["peer_name"],
        "short_description": sup_spec["short_description"],
        "token_configured": bool(sup_tok),
        "masked_token": mask_telegram_token(sup_tok),
        "token_source": settings.bot_token_source_for("support"),
        "configured_username": settings.bot_username_for("support"),
        "mode": settings.effective_telegram_mode,
        "webhook_path": settings.webhook_path_for("support"),
        "expected_webhook_url": settings.webhook_full_url_for("support"),
        "webhook_secret_configured": bool(settings.webhook_secret_for("support")),
        "running_in_app": "support" in tg_apps,
        "stats": sup_stats,
        "config": sup_cfg,
    }

    return {
        "telegram_mode": settings.effective_telegram_mode,
        "legacy_bot_configured": bool(settings.bot_token_for("default")),
        "available_models": [m for m in model_options if m],
        "bots": bots,
        "support_bot": support_bot,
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


async def _push_bot_live_state(app_state: Any, bot_key: str) -> dict[str, Any]:
    """Validate active token via getMe, rebuild app.state.telegram_apps[bot_key], and push commands/webhook."""
    import httpx
    from app.security.sanitize import redact_secrets
    from app.telegram.bot import build_telegram_application, register_bot_commands

    settings = get_settings()
    key = normalize_bot_key(bot_key)
    token = settings.bot_token_for(key)
    spec = BOT_SPECS.get(key, BOT_SPECS["default"])
    if not token:
        return {
            "ok": False,
            "bot_key": key,
            "commands_pushed": False,
            "webhook_updated": False,
            "running_in_app": False,
            "error": f"No token configured for {spec['display_name']}.",
        }

    username = settings.bot_username_for(key)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            me_resp = await client.get(f"https://api.telegram.org/bot{token}/getMe")
        me_json = me_resp.json() if me_resp.headers.get("content-type", "").startswith("application/json") else {}
        if not me_json.get("ok"):
            return {
                "ok": False,
                "bot_key": key,
                "commands_pushed": False,
                "webhook_updated": False,
                "running_in_app": False,
                "error": redact_secrets(str(me_json.get("description") or "Telegram rejected token"))[:140],
            }
        me_res = me_json.get("result") or {}
        username = str(me_res.get("username") or username).strip().lstrip("@")
        if username:
            set_bot_token_override(key, token, username)
    except Exception as exc:
        return {
            "ok": False,
            "bot_key": key,
            "commands_pushed": False,
            "webhook_updated": False,
            "running_in_app": False,
            "error": f"Telegram API unreachable: {type(exc).__name__}",
        }

    commands_pushed = False
    webhook_updated = False
    webhook_url = settings.webhook_full_url_for(key)
    running_in_app = False
    err_detail = ""

    tg_apps = getattr(app_state, "telegram_apps", None)
    if tg_apps is None:
        tg_apps = {}
        try:
            app_state.telegram_apps = tg_apps
        except Exception:
            pass

    new_app = build_telegram_application(key)
    if new_app is not None:
        try:
            await new_app.initialize()
            await new_app.start()
            old_app = tg_apps.get(key)
            tg_apps[key] = new_app
            running_in_app = True
            if old_app is not None and old_app is not new_app:
                try:
                    await old_app.stop()
                    await old_app.shutdown()
                except Exception:
                    pass
            try:
                await register_bot_commands(new_app, bot_key=key)
                commands_pushed = True
            except Exception as exc:
                err_detail = redact_secrets(str(exc))[:140]
            secret_tok = settings.webhook_secret_for(key)
            if settings.effective_telegram_mode == "webhook" and secret_tok and webhook_url:
                try:
                    await new_app.bot.set_webhook(
                        url=webhook_url,
                        secret_token=secret_tok,
                        drop_pending_updates=False,
                    )
                    webhook_updated = True
                except Exception as exc:
                    err_detail = redact_secrets(str(exc))[:140]
        except Exception as exc:
            err_detail = redact_secrets(str(exc))[:140]

    mode = settings.effective_telegram_mode
    note = (
        "Commands, profile & webhook pushed live to Telegram."
        if mode == "webhook" and webhook_updated
        else (
            "Commands & profile pushed live to Telegram. Restart luvora-bot-polling service if you replaced a polling token."
            if mode == "polling"
            else "Token verified and bot state refreshed."
        )
    )
    return {
        "ok": True,
        "bot_key": key,
        "display_name": spec["display_name"],
        "username": username,
        "masked_token": mask_telegram_token(token),
        "token_source": settings.bot_token_source_for(key),
        "mode": mode,
        "commands_pushed": commands_pushed,
        "webhook_updated": webhook_updated,
        "webhook_url": webhook_url if webhook_updated else "",
        "running_in_app": running_in_app,
        "error": err_detail,
        "note": note,
    }


@router.put("/bots/{bot_key}/token")
async def admin_update_bot_token(
    bot_key: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Validate, securely save (DB + .env), and optionally push a Telegram bot token live."""
    import httpx
    from app.security.sanitize import redact_secrets

    admin, session = auth
    verify_csrf(request, session)
    key = bot_key.strip().lower()
    if key not in ALL_BOT_KEYS:
        raise HTTPException(status_code=404, detail="Unknown bot key.")

    body = await request.json()
    raw_token = str(body.get("token") or "").strip()
    clear = bool(body.get("clear", False))
    push_live = bool(body.get("push", True))

    setting = db.get(SystemSetting, "telegram_tokens")
    try:
        stored: dict[str, Any] = json.loads(setting.value_json) if setting and setting.value_json else {}
    except (TypeError, ValueError):
        stored = {}
    if not isinstance(stored, dict):
        stored = {}

    if clear:
        stored.pop(key, None)
        if not setting:
            setting = SystemSetting(
                key="telegram_tokens",
                category="telegram",
                description="Admin-managed Telegram bot token overrides",
            )
            db.add(setting)
        setting.value_json = json.dumps(stored)
        set_bot_token_override(key, "", "")
        write_audit_log(
            db,
            action="bot.token_override_cleared",
            actor_id=admin.id,
            target_type="telegram_bot",
            target_id=key,
            details={"cleared": True},
            ip_address=request.client.host if request.client else "",
        )
        db.commit()
        s = get_settings()
        fallback_tok = s.bot_token_for(key)
        return {
            "ok": True,
            "bot_key": key,
            "cleared": True,
            "masked_token": mask_telegram_token(fallback_tok),
            "token_source": s.bot_token_source_for(key),
            "token_configured": bool(fallback_tok),
            "env_synced": False,
        }

    if not is_valid_telegram_token(raw_token):
        raise HTTPException(
            status_code=400,
            detail="Invalid Telegram bot token format. Expected <bot_id>:<secret> from @BotFather.",
        )

    # Verify token live with Telegram getMe before saving
    username = ""
    first_name = ""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            me_resp = await client.get(f"https://api.telegram.org/bot{raw_token}/getMe")
        me_json = me_resp.json() if me_resp.headers.get("content-type", "").startswith("application/json") else {}
        if not me_json.get("ok"):
            detail = redact_secrets(str(me_json.get("description") or "Telegram rejected this token."))[:140]
            raise HTTPException(status_code=400, detail=f"Telegram verification failed: {detail}")
        me_res = me_json.get("result") or {}
        username = str(me_res.get("username") or "").strip().lstrip("@")
        first_name = str(me_res.get("first_name") or "").strip()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not reach Telegram API to verify token ({type(exc).__name__}).",
        ) from exc

    stored[key] = {
        "token": raw_token,
        "username": username,
        "first_name": first_name,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if not setting:
        setting = SystemSetting(
            key="telegram_tokens",
            category="telegram",
            description="Admin-managed Telegram bot token overrides",
        )
        db.add(setting)
    setting.value_json = json.dumps(stored)

    set_bot_token_override(key, raw_token, username)
    env_synced = sync_bot_env_file(key, raw_token, username)
    masked = mask_telegram_token(raw_token)

    write_audit_log(
        db,
        action="bot.token_updated",
        actor_id=admin.id,
        target_type="telegram_bot",
        target_id=key,
        details={
            "masked_token": masked,
            "username": username,
            "env_synced": env_synced,
            "push_live": push_live,
        },
        ip_address=request.client.host if request.client else "",
    )
    db.commit()

    push_result = await _push_bot_live_state(request.app.state, key) if push_live else None
    return {
        "ok": True,
        "bot_key": key,
        "username": username,
        "first_name": first_name,
        "masked_token": masked,
        "token_source": "db",
        "token_configured": True,
        "env_synced": env_synced,
        "push_result": push_result,
    }


@router.post("/bots/{bot_key}/push")
async def admin_push_bot_live(
    bot_key: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Push commands, profile description, webhook (if webhook mode), and live bot instance for a single bot."""
    admin, session = auth
    verify_csrf(request, session)
    key = bot_key.strip().lower()
    if key not in ALL_BOT_KEYS:
        raise HTTPException(status_code=404, detail="Unknown bot key.")

    res = await _push_bot_live_state(request.app.state, key)
    write_audit_log(
        db,
        action="bot.pushed_live",
        actor_id=admin.id,
        target_type="telegram_bot",
        target_id=key,
        details={
            "ok": bool(res.get("ok")),
            "username": res.get("username", ""),
            "commands_pushed": bool(res.get("commands_pushed")),
            "webhook_updated": bool(res.get("webhook_updated")),
            "mode": res.get("mode", ""),
        },
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return res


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
    from app.services.training_service import retrieve_training_context

    detected_lang = detect_language(message, preferred=preferred_lang)
    bot_k = str(body.get("bot_key", char.slug if char.slug in {"alina", "ryan"} else "all")).strip().lower()
    retrieved = retrieve_training_context(
        db,
        bot_key=bot_k if bot_k in {"alina", "ryan", "support"} else "all",
        query=message,
        max_chunks=2,
        max_chars=380,
        record_hits=False,
    )
    assembled = build_character_prompt(
        character=char,
        user=dummy_user,
        memories=[],
        summary=None,
        recent_messages=[],
        user_message=message,
        detected_language=detected_lang,
        dynamic_mode_override=dynamic_mode,
        training_notes=retrieved.notes_text,
        training_example=retrieved.matched_example,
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
        "training_matches": [
            {"title": m.document_title, "score": m.score, "category": m.category, "content": m.content}
            for m in retrieved.matches
        ],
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


# ==================== REAL-TIME .TXT TRAINING STUDIO ====================


@router.get("/training/documents")
def admin_list_training_documents(
    bot_key: str = Query(default="all_filter"),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.training_service import VALID_TRAINING_BOTS, serialize_training_document

    stmt = select(TrainingDocument).order_by(TrainingDocument.priority.desc(), TrainingDocument.created_at.desc())
    clean_filter = bot_key.strip().lower()
    if clean_filter in VALID_TRAINING_BOTS:
        stmt = stmt.where(TrainingDocument.bot_key == clean_filter)
    docs = list(db.scalars(stmt).all())
    total_chunks = sum(int(d.chunk_count or 0) for d in docs)
    total_hits = sum(sum(int(c.hit_count or 0) for c in (d.chunks or [])) for d in docs)
    return {
        "items": [serialize_training_document(d) for d in docs],
        "summary": {
            "total_documents": len(docs),
            "enabled_documents": sum(1 for d in docs if d.is_enabled),
            "total_chunks": total_chunks,
            "total_hits": total_hits,
        },
    }


@router.post("/training/upload", status_code=201)
async def admin_upload_training_file(
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(default=""),
    bot_key: str = Form(default="all"),
    category: str = Form(default="dialogue"),
    priority: int = Form(default=5),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.training_service import create_training_document, serialize_training_document

    admin, session = auth
    verify_csrf(request, session)

    filename = (file.filename or "training.txt").strip()
    lower_name = filename.lower()
    if not lower_name.endswith((".txt", ".md", ".csv")):
        raise HTTPException(status_code=400, detail="Only .txt, .md, and .csv training files are supported.")

    max_bytes = 1_500_000  # 1.5 MB text limit
    raw_bytes = await file.read(max_bytes + 1)
    if len(raw_bytes) > max_bytes:
        raise HTTPException(status_code=413, detail="Training file exceeds 1.5 MB limit.")

    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raw_text = raw_bytes.decode("latin-1", errors="ignore")

    try:
        doc = create_training_document(
            db,
            title=title.strip() or Path(filename).stem.replace("_", " ").replace("-", " ").title(),
            filename=filename,
            raw_text=raw_text,
            bot_key=bot_key,
            category=category,
            priority=priority,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    write_audit_log(
        db,
        action="training.file_uploaded",
        actor_id=admin.id,
        target_type="training_document",
        target_id=doc.id,
        details={"filename": doc.filename, "bot_key": doc.bot_key, "category": doc.category, "chunks": doc.chunk_count},
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return serialize_training_document(doc)


@router.post("/training/text", status_code=201)
async def admin_create_training_from_text(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.training_service import create_training_document, serialize_training_document

    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    raw_text = str(body.get("raw_text", ""))
    if len(raw_text.encode("utf-8", errors="ignore")) > 500_000:
        raise HTTPException(status_code=413, detail="Pasted training text exceeds 500 KB limit.")

    try:
        doc = create_training_document(
            db,
            title=str(body.get("title", "")).strip() or "Quick Training Note",
            filename=str(body.get("filename", "")).strip() or "manual_training.txt",
            raw_text=raw_text,
            bot_key=str(body.get("bot_key", "all")),
            category=str(body.get("category", "dialogue")),
            priority=int(body.get("priority") or 5),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    write_audit_log(
        db,
        action="training.text_created",
        actor_id=admin.id,
        target_type="training_document",
        target_id=doc.id,
        details={"title": doc.title, "bot_key": doc.bot_key, "chunks": doc.chunk_count},
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return serialize_training_document(doc)


@router.get("/training/documents/{doc_id}/chunks")
def admin_get_training_chunks(
    doc_id: str,
    limit: int = Query(default=100, ge=1, le=400),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    doc = db.get(TrainingDocument, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Training document not found.")
    chunks = list(
        db.scalars(
            select(TrainingChunk)
            .where(TrainingChunk.document_id == doc_id)
            .order_by(TrainingChunk.chunk_index.asc())
            .limit(limit)
        ).all()
    )
    return {
        "document": {
            "id": doc.id,
            "title": doc.title,
            "filename": doc.filename,
            "bot_key": doc.bot_key,
            "category": doc.category,
        },
        "items": [
            {
                "id": ch.id,
                "chunk_index": ch.chunk_index,
                "user_prompt": ch.user_prompt,
                "assistant_reply": ch.assistant_reply,
                "content": ch.content,
                "keywords": ch.keywords,
                "hit_count": ch.hit_count,
                "is_enabled": bool(ch.is_enabled),
            }
            for ch in chunks
        ],
    }


@router.patch("/training/documents/{doc_id}")
async def admin_update_training_document(
    doc_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.training_service import VALID_TRAINING_BOTS, serialize_training_document, toggle_training_document

    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    bot_key = body.get("bot_key")
    if bot_key is not None and str(bot_key).strip().lower() not in VALID_TRAINING_BOTS:
        raise HTTPException(status_code=400, detail="bot_key must be all, alina, ryan, or support.")

    doc = toggle_training_document(
        db,
        doc_id,
        is_enabled=body.get("is_enabled") if "is_enabled" in body else None,
        bot_key=str(bot_key).strip().lower() if bot_key is not None else None,
        priority=int(body["priority"]) if "priority" in body and body["priority"] is not None else None,
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Training document not found.")

    write_audit_log(
        db,
        action="training.document_updated",
        actor_id=admin.id,
        target_type="training_document",
        target_id=doc.id,
        details={"is_enabled": doc.is_enabled, "bot_key": doc.bot_key, "priority": doc.priority},
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return serialize_training_document(doc)


@router.delete("/training/documents/{doc_id}")
def admin_delete_training_document(
    doc_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    admin, session = auth
    verify_csrf(request, session)
    doc = db.get(TrainingDocument, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Training document not found.")
    title = doc.title
    db.delete(doc)
    write_audit_log(
        db,
        action="training.document_deleted",
        actor_id=admin.id,
        target_type="training_document",
        target_id=doc_id,
        details={"title": title},
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return {"status": "deleted"}


@router.post("/training/test-fetch")
async def admin_test_training_fetch(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Dry-run real-time training retrieval for any message and bot without mutating hit counts."""
    from app.services.training_service import retrieve_training_context

    _, session = auth
    verify_csrf(request, session)
    body = await request.json()
    query = str(body.get("query", "")).strip()
    bot_key = str(body.get("bot_key", "alina")).strip().lower()
    if not query:
        raise HTTPException(status_code=400, detail="Enter a test message to test real-time retrieval.")

    retrieved = retrieve_training_context(
        db,
        bot_key=bot_key,
        query=query,
        max_chunks=4,
        max_chars=900,
        record_hits=False,
    )
    return {
        "bot_key": bot_key,
        "query": query,
        "notes_text": retrieved.notes_text,
        "matched_example": list(retrieved.matched_example) if retrieved.matched_example else None,
        "matches": [
            {
                "chunk_id": m.chunk_id,
                "document_id": m.document_id,
                "document_title": m.document_title,
                "bot_key": m.bot_key,
                "category": m.category,
                "score": m.score,
                "user_prompt": m.user_prompt,
                "assistant_reply": m.assistant_reply,
                "content": m.content,
            }
            for m in retrieved.matches
        ],
    }


# ==================== SUBSCRIPTIONS, PROMOS, BILLING & SUPPORT TICKETS ====================


@router.post("/billing/plans", status_code=201)
async def admin_create_plan(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    code = re.sub(r"[^a-z0-9_-]", "", str(body.get("code", "")).strip().lower())[:32]
    name = str(body.get("name", "")).strip()[:80]
    if not code or not name:
        raise HTTPException(status_code=400, detail="Plan code and name are required.")
    if db.scalar(select(Plan).where(Plan.code == code)):
        raise HTTPException(status_code=409, detail="Plan code already exists.")

    plan = Plan(
        code=code,
        name=name,
        description=str(body.get("description", "")).strip()[:300],
        daily_message_limit=max(1, min(50000, int(body.get("daily_message_limit") or 100))),
        context_message_limit=max(2, min(40, int(body.get("context_message_limit") or 10))),
        memory_item_limit=max(5, min(500, int(body.get("memory_item_limit") or 50))),
        allow_premium_characters=bool(body.get("allow_premium_characters", True)),
        monthly_credits=max(0, min(100000, int(body.get("monthly_credits") or 0))),
        price_usd_cents=max(0, min(1000000, int(body.get("price_usd_cents") or 0))),
        price_pkr=max(0, min(10000000, int(body.get("price_pkr") or 0))),
        duration_days=max(1, min(3650, int(body.get("duration_days") or 30))),
        perks_text=str(body.get("perks_text", "")).strip()[:400],
        is_active=True,
    )
    db.add(plan)
    db.flush()
    write_audit_log(db, action="billing.plan_created", actor_id=admin.id, target_type="plan", target_id=plan.id, details={"code": plan.code})
    db.commit()
    return {
        "id": plan.id,
        "code": plan.code,
        "name": plan.name,
        "description": plan.description,
        "daily_message_limit": plan.daily_message_limit,
        "context_message_limit": plan.context_message_limit,
        "memory_item_limit": plan.memory_item_limit,
        "allow_premium_characters": plan.allow_premium_characters,
        "monthly_credits": plan.monthly_credits,
        "price_usd_cents": plan.price_usd_cents,
        "price_pkr": int(getattr(plan, "price_pkr", 0) or 0),
        "duration_days": int(getattr(plan, "duration_days", 30) or 30),
        "perks_text": str(getattr(plan, "perks_text", "") or ""),
    }


@router.patch("/billing/plans/{plan_id}")
async def admin_update_plan(
    plan_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    admin, session = auth
    verify_csrf(request, session)
    plan = db.get(Plan, plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found.")
    body = await request.json()
    if "name" in body and str(body["name"]).strip():
        plan.name = str(body["name"]).strip()[:80]
    if "description" in body:
        plan.description = str(body["description"]).strip()[:300]
    if "daily_message_limit" in body and body["daily_message_limit"] is not None:
        plan.daily_message_limit = max(1, min(50000, int(body["daily_message_limit"])))
    if "context_message_limit" in body and body["context_message_limit"] is not None:
        plan.context_message_limit = max(2, min(40, int(body["context_message_limit"])))
    if "memory_item_limit" in body and body["memory_item_limit"] is not None:
        plan.memory_item_limit = max(5, min(500, int(body["memory_item_limit"])))
    if "allow_premium_characters" in body:
        plan.allow_premium_characters = bool(body["allow_premium_characters"])
    if "monthly_credits" in body and body["monthly_credits"] is not None:
        plan.monthly_credits = max(0, min(100000, int(body["monthly_credits"])))
    if "price_usd_cents" in body and body["price_usd_cents"] is not None:
        plan.price_usd_cents = max(0, min(1000000, int(body["price_usd_cents"])))
    if "price_pkr" in body and body["price_pkr"] is not None:
        plan.price_pkr = max(0, min(10000000, int(body["price_pkr"])))
    if "duration_days" in body and body["duration_days"] is not None:
        plan.duration_days = max(1, min(3650, int(body["duration_days"])))
    if "perks_text" in body:
        plan.perks_text = str(body["perks_text"]).strip()[:400]

    write_audit_log(db, action="billing.plan_updated", actor_id=admin.id, target_type="plan", target_id=plan.id, details={"code": plan.code})
    db.commit()
    return {
        "id": plan.id,
        "code": plan.code,
        "name": plan.name,
        "description": plan.description,
        "daily_message_limit": plan.daily_message_limit,
        "context_message_limit": plan.context_message_limit,
        "memory_item_limit": plan.memory_item_limit,
        "allow_premium_characters": plan.allow_premium_characters,
        "monthly_credits": plan.monthly_credits,
        "price_usd_cents": plan.price_usd_cents,
        "price_pkr": int(getattr(plan, "price_pkr", 0) or 0),
        "duration_days": int(getattr(plan, "duration_days", 30) or 30),
        "perks_text": str(getattr(plan, "perks_text", "") or ""),
    }


@router.get("/billing/config")
def admin_get_billing_config(
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.support_service import get_billing_config

    return get_billing_config(db)


@router.patch("/billing/config")
async def admin_update_billing_config(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.support_service import save_billing_config

    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    saved = save_billing_config(db, body)
    write_audit_log(db, action="billing.config_updated", actor_id=admin.id, target_type="system_settings", target_id="billing_config")
    db.commit()
    return saved


@router.get("/billing/orders")
def admin_list_subscription_orders(
    status_filter: str = Query(default="all"),
    limit: int = Query(default=60, ge=1, le=200),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(SubscriptionOrder).order_by(SubscriptionOrder.created_at.desc())
    if status_filter in {"pending", "approved", "rejected"}:
        stmt = stmt.where(SubscriptionOrder.status == status_filter)
    orders = list(db.scalars(stmt.limit(limit)).all())
    items = []
    for o in orders:
        u = db.get(User, o.user_id)
        acct = u.telegram_account if u else None
        items.append(
            {
                "id": o.id,
                "user_id": o.user_id,
                "user_name": u.display_name if u else "User",
                "telegram_username": acct.username if acct else None,
                "bot_key": o.bot_key,
                "plan_code": o.plan_code,
                "duration_days": o.duration_days,
                "payment_method": o.payment_method,
                "payment_reference": o.payment_reference,
                "has_proof": bool(getattr(o, "proof_image_path", "")),
                "proof_url": f"/api/admin/billing/orders/{o.id}/proof" if getattr(o, "proof_image_path", "") else None,
                "amount_label": o.amount_label,
                "amount_pkr": int(getattr(o, "amount_pkr", 0) or 0),
                "amount_usd_cents": int(getattr(o, "amount_usd_cents", 0) or 0),
                "coupon_code": str(getattr(o, "coupon_code", "") or ""),
                "discount_applied": str(getattr(o, "discount_applied", "") or ""),
                "status": o.status,
                "admin_note": o.admin_note,
                "created_at": o.created_at.isoformat() if o.created_at else None,
                "reviewed_at": o.reviewed_at.isoformat() if o.reviewed_at else None,
            }
        )
    return {"items": items}


@router.get("/billing/orders/{order_id}/proof")
def admin_get_order_proof_image(
    order_id: str,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
):
    """Serve uploaded payment proof screenshot strictly to authenticated admins with path confinement."""
    from fastapi.responses import FileResponse
    from app.services.support_service import resolve_payment_proof_path

    order = db.get(SubscriptionOrder, order_id)
    if not order or not getattr(order, "proof_image_path", ""):
        raise HTTPException(status_code=404, detail="No proof screenshot attached to this order.")
    path = resolve_payment_proof_path(order.proof_image_path)
    if path is None:
        raise HTTPException(status_code=404, detail="Proof screenshot file not found.")
    media = "image/png" if path.suffix.lower() == ".png" else ("image/webp" if path.suffix.lower() == ".webp" else "image/jpeg")
    return FileResponse(str(path), media_type=media, headers={"Cache-Control": "private, max-age=300"})


@router.post("/billing/orders/{order_id}/review")
async def admin_review_subscription_order(
    order_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.support_service import notify_telegram_user, notify_telegram_user_all_bots, review_subscription_order

    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    decision = str(body.get("decision", "")).strip().lower()
    duration_days = body.get("duration_days")
    admin_note = str(body.get("admin_note", "")).strip()

    try:
        order = review_subscription_order(
            db,
            order_id,
            decision=decision,
            duration_days=int(duration_days) if duration_days else None,
            admin_note=admin_note,
            actor_admin_id=admin.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.commit()

    notify_msg = (
        f"🎉 Subscription Activated!\nYour {order.plan_code.title()} plan is now active for {order.duration_days} day(s)."
        + (f"\nNote: {order.admin_note}" if order.admin_note else "")
        if order.status == "approved"
        else f"⚠️ Payment request #{order.id[:8]} was not approved."
        + (f"\nReason: {order.admin_note}" if order.admin_note else "\nContact support for help.")
    )
    if order.status == "approved":
        delivered_count = await notify_telegram_user_all_bots(
            request.app.state,
            db,
            user_id=order.user_id,
            fallback_chat_id=order.telegram_chat_id,
            text=notify_msg,
        )
        notified = delivered_count > 0
    else:
        notified = await notify_telegram_user(
            request.app.state,
            db,
            user_id=order.user_id,
            preferred_bot_key=order.bot_key,
            fallback_chat_id=order.telegram_chat_id,
            text=notify_msg,
        )

    return {
        "id": order.id,
        "status": order.status,
        "plan_code": order.plan_code,
        "duration_days": order.duration_days,
        "notified": notified,
    }


@router.delete("/billing/orders/{order_id}")
def admin_delete_subscription_order(
    order_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Delete a payment/subscription order and safely remove any attached proof screenshot file."""
    from app.services.support_service import resolve_payment_proof_path

    admin, session = auth
    verify_csrf(request, session)
    order = db.get(SubscriptionOrder, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Payment order not found.")

    proof_rel = getattr(order, "proof_image_path", "") or ""
    if proof_rel:
        resolved = resolve_payment_proof_path(proof_rel)
        if resolved is not None:
            try:
                resolved.unlink(missing_ok=True)
            except OSError:
                pass

    meta = {
        "user_id": order.user_id,
        "plan_code": order.plan_code,
        "payment_reference": order.payment_reference,
        "status": order.status,
    }
    db.delete(order)
    write_audit_log(
        db,
        action="billing.order_deleted",
        actor_id=admin.id,
        target_type="subscription_order",
        target_id=order_id,
        details=meta,
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return {"status": "deleted", "id": order_id}


@router.get("/billing/promos")
def admin_list_promo_codes(
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    promos = list(db.scalars(select(PromoCode).order_by(PromoCode.created_at.desc())).all())
    return {
        "items": [
            {
                "id": p.id,
                "code": p.code,
                "reward_type": p.reward_type,
                "discount_type": str(getattr(p, "discount_type", "none") or "none"),
                "discount_value": int(getattr(p, "discount_value", 0) or 0),
                "plan_code": p.plan_code,
                "days": p.days,
                "credits_amount": p.credits_amount,
                "max_uses": p.max_uses,
                "used_count": p.used_count,
                "is_active": bool(p.is_active),
                "expires_at": p.expires_at.isoformat() if p.expires_at else None,
                "note": p.note,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in promos
        ]
    }


@router.post("/billing/promos", status_code=201)
async def admin_create_promo_code(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.support_service import re_clean_code

    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    code = re_clean_code(str(body.get("code", "")))
    if len(code) < 3:
        raise HTTPException(status_code=400, detail="Promo code must be at least 3 characters.")
    if db.scalar(select(PromoCode).where(PromoCode.code == code)):
        raise HTTPException(status_code=409, detail="Promo code already exists.")

    reward_type = str(body.get("reward_type", "plan_days")).strip().lower()
    if reward_type not in {"plan_days", "credits", "percent", "flat_pkr"}:
        reward_type = "plan_days"

    discount_type = str(body.get("discount_type", "")).strip().lower()
    if reward_type in {"percent", "flat_pkr"}:
        discount_type = reward_type
    elif discount_type not in {"none", "percent", "flat_pkr"}:
        discount_type = "none"

    raw_dval = body.get("discount_value")
    discount_value = max(0, min(100000, int(raw_dval or 0))) if raw_dval not in (None, "") else 0
    if discount_type == "percent":
        discount_value = max(1, min(100, discount_value or 10))

    expires_at = None
    raw_exp = str(body.get("expires_at") or "").strip()
    if raw_exp:
        try:
            parsed = datetime.fromisoformat(raw_exp.replace("Z", "+00:00"))
            expires_at = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid expires_at date format (use YYYY-MM-DD).")

    promo = PromoCode(
        code=code,
        reward_type=reward_type,
        discount_type=discount_type,
        discount_value=discount_value,
        plan_code=str(body.get("plan_code", "premium")).strip().lower() or "premium",
        days=max(1, min(365, int(body.get("days") or 30))),
        credits_amount=max(0, min(100000, int(body.get("credits_amount") or 0))),
        max_uses=max(1, min(100000, int(body.get("max_uses") or 25))),
        is_active=True,
        expires_at=expires_at,
        note=str(body.get("note", "")).strip()[:180],
    )
    db.add(promo)
    db.flush()
    write_audit_log(db, action="billing.promo_created", actor_id=admin.id, target_type="promo_code", target_id=promo.id, details={"code": promo.code, "discount_type": discount_type, "discount_value": discount_value})
    db.commit()
    return {
        "id": promo.id,
        "code": promo.code,
        "reward_type": promo.reward_type,
        "discount_type": promo.discount_type,
        "discount_value": promo.discount_value,
        "plan_code": promo.plan_code,
        "days": promo.days,
        "credits_amount": promo.credits_amount,
        "max_uses": promo.max_uses,
        "used_count": promo.used_count,
        "is_active": promo.is_active,
        "expires_at": promo.expires_at.isoformat() if promo.expires_at else None,
        "note": promo.note,
    }


@router.patch("/billing/promos/{promo_id}")
async def admin_update_promo_code(
    promo_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    admin, session = auth
    verify_csrf(request, session)
    promo = db.get(PromoCode, promo_id)
    if not promo:
        raise HTTPException(status_code=404, detail="Promo code not found.")
    body = await request.json()
    if "is_active" in body:
        promo.is_active = bool(body["is_active"])
    if "max_uses" in body and body["max_uses"] is not None:
        promo.max_uses = max(1, min(100000, int(body["max_uses"])))
    write_audit_log(db, action="billing.promo_updated", actor_id=admin.id, target_type="promo_code", target_id=promo.id, details={"is_active": promo.is_active})
    db.commit()
    return {"id": promo.id, "is_active": bool(promo.is_active), "max_uses": promo.max_uses}


@router.delete("/billing/promos/{promo_id}")
def admin_delete_promo_code(
    promo_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    admin, session = auth
    verify_csrf(request, session)
    promo = db.get(PromoCode, promo_id)
    if not promo:
        raise HTTPException(status_code=404, detail="Promo code not found.")
    code = promo.code
    db.delete(promo)
    write_audit_log(db, action="billing.promo_deleted", actor_id=admin.id, target_type="promo_code", target_id=promo_id, details={"code": code})
    db.commit()
    return {"status": "deleted"}


@router.get("/support/tickets")
def admin_list_support_tickets(
    status_filter: str = Query(default="all"),
    limit: int = Query(default=60, ge=1, le=200),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(SupportTicket).order_by(SupportTicket.created_at.desc())
    if status_filter in {"open", "replied", "closed"}:
        stmt = stmt.where(SupportTicket.status == status_filter)
    tickets = list(db.scalars(stmt.limit(limit)).all())
    items = []
    for t in tickets:
        u = db.get(User, t.user_id)
        acct = u.telegram_account if u else None
        items.append(
            {
                "id": t.id,
                "user_id": t.user_id,
                "user_name": u.display_name if u else "User",
                "telegram_username": acct.username if acct else None,
                "bot_key": t.bot_key,
                "subject": t.subject,
                "message": t.message,
                "status": t.status,
                "admin_reply": t.admin_reply,
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "updated_at": t.updated_at.isoformat() if t.updated_at else None,
            }
        )
    return {"items": items}


@router.post("/support/tickets/{ticket_id}/reply")
async def admin_reply_support_ticket(
    ticket_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.support_service import notify_telegram_user, reply_support_ticket

    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    reply_text = str(body.get("admin_reply", "")).strip()
    ticket_status = str(body.get("status", "replied" if reply_text else "closed")).strip().lower()

    try:
        ticket = reply_support_ticket(
            db,
            ticket_id,
            admin_reply=reply_text,
            status=ticket_status,
            actor_admin_id=admin.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.commit()

    notified = False
    if reply_text:
        notified = await notify_telegram_user(
            request.app.state,
            db,
            user_id=ticket.user_id,
            preferred_bot_key=ticket.bot_key,
            fallback_chat_id=ticket.telegram_chat_id,
            text=f"🛟 Reply from Luvora AI Support (Ticket #{ticket.id[:8]}):\n\n{reply_text}",
        )

    return {
        "id": ticket.id,
        "status": ticket.status,
        "admin_reply": ticket.admin_reply,
        "notified": notified,
    }


@router.delete("/support/tickets/{ticket_id}")
def admin_delete_support_ticket(
    ticket_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Permanently delete a support ticket (audited)."""
    admin, session = auth
    verify_csrf(request, session)
    ticket = db.get(SupportTicket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Support ticket not found.")
    meta = {
        "user_id": ticket.user_id,
        "subject": (ticket.subject or "")[:80],
        "status": ticket.status,
    }
    db.delete(ticket)
    write_audit_log(
        db,
        action="support.ticket_deleted",
        actor_id=admin.id,
        target_type="support_ticket",
        target_id=ticket_id,
        details=meta,
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return {"status": "deleted", "id": ticket_id}


@router.get("/billing/payment-methods")
def admin_list_payment_methods(
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.support_service import list_payment_methods

    items = list_payment_methods(db)
    db.commit()
    return {"items": items}


@router.post("/billing/payment-methods", status_code=201)
async def admin_create_payment_method(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.support_service import create_payment_method

    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    try:
        item = create_payment_method(db, body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    write_audit_log(
        db,
        action="billing.payment_method_created",
        actor_id=admin.id,
        target_type="payment_method",
        target_id=item["id"],
        details={"name": item["name"]},
    )
    db.commit()
    return item


@router.patch("/billing/payment-methods/{method_id}")
async def admin_update_payment_method(
    method_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.support_service import update_payment_method

    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    try:
        item = update_payment_method(db, method_id, body)
    except ValueError as exc:
        raise HTTPException(status_code=404 if "not found" in str(exc).lower() else 400, detail=str(exc)) from exc
    write_audit_log(
        db,
        action="billing.payment_method_updated",
        actor_id=admin.id,
        target_type="payment_method",
        target_id=method_id,
        details={"name": item["name"], "is_active": item["is_active"]},
    )
    db.commit()
    return item


@router.delete("/billing/payment-methods/{method_id}")
def admin_delete_payment_method(
    method_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    from app.services.support_service import delete_payment_method

    admin, session = auth
    verify_csrf(request, session)
    if not delete_payment_method(db, method_id):
        raise HTTPException(status_code=404, detail="Payment method not found.")
    write_audit_log(
        db,
        action="billing.payment_method_deleted",
        actor_id=admin.id,
        target_type="payment_method",
        target_id=method_id,
    )
    db.commit()
    return {"status": "deleted"}


# ==================== SUPPORT BOT AI KNOWLEDGE & PERSONA STUDIO ====================


@router.get("/support/knowledge")
def admin_get_support_knowledge(
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.support_service import get_support_faq_kb

    return get_support_faq_kb(db)


@router.patch("/support/knowledge")
async def admin_update_support_knowledge(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.support_service import save_support_faq_kb

    admin, session = auth
    verify_csrf(request, session)
    body = await request.json()
    saved = save_support_faq_kb(
        db,
        knowledge_text=str(body.get("knowledge_text") or ""),
        persona_note=str(body.get("persona_note") or ""),
    )
    write_audit_log(db, action="support.knowledge_updated", actor_id=admin.id, target_type="system_settings", target_id="support_faq_kb")
    db.commit()
    return saved


@router.post("/support/test-reply")
async def admin_test_support_reply(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Test how the Support Bot AI responds in EN, Urdu, or Roman Urdu using live DB plans & FAQ KB."""
    from app.services.support_service import build_support_ai_reply

    _, session = auth
    verify_csrf(request, session)
    body = await request.json()
    msg = str(body.get("message") or "").strip()
    if not msg:
        raise HTTPException(status_code=400, detail="Enter a test question for the Support Bot.")
    return await build_support_ai_reply(
        db,
        user_message=msg,
        user_snapshot="User: Test Preview | Plan: Free | Used today: 10/25 | Credits: 0",
        record_hits=False,
    )


# ==================== WHATSAPP (WAHA SELF-HOSTED) CONTROL ====================


@router.get("/whatsapp/status")
async def admin_whatsapp_status(
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return live WAHA session state and count of linked WhatsApp users."""
    from app.services.whatsapp_service import waha_get_session_status

    settings = get_settings()
    status_info = await waha_get_session_status()
    wa_users = db.scalar(select(func.count(User.id)).where(User.whatsapp_phone.is_not(None))) or 0
    tg_linked_ids = select(TelegramAccount.user_id)
    wa_only_users = (
        db.scalar(
            select(func.count(User.id)).where(
                User.whatsapp_phone.is_not(None),
                User.id.not_in(tg_linked_ids),
            )
        )
        or 0
    )
    return {
        **status_info,
        "linked_users": int(wa_users),
        "whatsapp_only_users": int(wa_only_users),
        "antiban": {
            "per_user_per_minute": int(settings.waha_rate_limit_per_user_per_minute),
            "global_per_minute": int(settings.waha_global_rate_limit_per_minute),
            "typing_delay_range": "1.5s–3.0s",
            "ignores_groups_broadcasts_calls": True,
        },
    }


@router.get("/whatsapp/qr")
async def admin_whatsapp_qr(
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
):
    """Proxy live WAHA login QR PNG strictly to authenticated admins."""
    from fastapi.responses import Response
    from app.services.whatsapp_service import waha_get_qr_image

    img_bytes, ctype = await waha_get_qr_image()
    if not img_bytes:
        raise HTTPException(
            status_code=404,
            detail="QR code unavailable. Session may already be connected (WORKING) or WAHA is offline.",
        )
    return Response(content=img_bytes, media_type=ctype or "image/png", headers={"Cache-Control": "no-store"})


@router.post("/whatsapp/restart")
async def admin_whatsapp_restart(
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.whatsapp_service import waha_restart_session

    admin, session = auth
    verify_csrf(request, session)
    res = await waha_restart_session()
    write_audit_log(db, action="whatsapp.session_restarted", actor_id=admin.id, target_type="whatsapp", target_id="default", details=res)
    db.commit()
    return res


@router.get("/media")
def admin_list_media_gallery(
    bot_key: str = Query(default="all"),
    media_type: str = Query(default=""),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List SFW companion photos & voice notes stored in UPLOAD_DIR/gallery."""
    from app.services.media_gallery import list_gallery_items

    all_items = list_gallery_items(db)
    filtered = list_gallery_items(
        db,
        bot_key=bot_key.strip().lower() if bot_key and bot_key != "all" else None,
        media_type=media_type.strip().lower() if media_type in {"photo", "voice"} else None,
    )
    return {
        "total": len(filtered),
        "photo_count": sum(1 for x in all_items if x.get("media_type") == "photo"),
        "voice_count": sum(1 for x in all_items if x.get("media_type") == "voice"),
        "items": filtered,
    }


@router.post("/media")
async def admin_upload_media_gallery(
    request: Request,
    file: UploadFile = File(...),
    media_type: str = Form("photo"),
    bot_key: str = Form("alina"),
    caption: str = Form(""),
    mood: str = Form("sweet"),
    is_adult_only: bool = Form(False),
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Upload a validated SFW photo (JPG/PNG/WebP) or voice note (OGG/MP3/M4A/WAV) for /photo & /voice."""
    from app.services.media_gallery import save_gallery_item

    admin, session = auth
    verify_csrf(request, session)
    data = await file.read()
    try:
        item = save_gallery_item(
            db,
            data=data,
            original_filename=file.filename or "",
            media_type=media_type,
            bot_key=bot_key,
            caption=caption,
            mood=mood,
            is_adult_only=bool(is_adult_only),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    write_audit_log(
        db,
        action="media.uploaded",
        actor_id=admin.id,
        target_type="media_gallery",
        target_id=item["id"],
        details={
            "media_type": item["media_type"],
            "bot_key": item["bot_key"],
            "mood": item["mood"],
            "is_adult_only": item["is_adult_only"],
            "size_bytes": item["size_bytes"],
        },
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return {"ok": True, "item": item}


@router.delete("/media/{item_id}")
def admin_delete_media_gallery(
    item_id: str,
    request: Request,
    auth: tuple[AdminUser, AdminSession] = Depends(get_current_admin_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Delete an SFW gallery item and safely unlink its file."""
    from app.services.media_gallery import delete_gallery_item

    admin, session = auth
    verify_csrf(request, session)
    deleted = delete_gallery_item(db, item_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Media item not found.")
    write_audit_log(
        db,
        action="media.deleted",
        actor_id=admin.id,
        target_type="media_gallery",
        target_id=item_id,
        details={"deleted": True},
        ip_address=request.client.host if request.client else "",
    )
    db.commit()
    return {"status": "deleted", "id": item_id}
