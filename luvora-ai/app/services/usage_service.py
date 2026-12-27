"""Subscription plans, daily quotas, credit ledger, and GDPR-style user export/delete."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.billing import CreditTransaction, Plan, Subscription, UsageRecord
from app.models.conversation import Conversation, ConversationSummary, MemoryRecord, Message
from app.models.user import User
from app.security.audit import write_audit_log

DEFAULT_PLANS: list[dict[str, Any]] = [
    {
        "code": "free",
        "name": "Free",
        "description": "Limited daily messages with standard context memory and free companion characters.",
        "daily_message_limit": 25,
        "context_message_limit": 8,
        "memory_item_limit": 20,
        "allow_premium_characters": False,
        "monthly_credits": 0,
        "price_usd_cents": 0,
        "price_pkr": 0,
        "duration_days": 30,
        "perks_text": "25 messages/day · Standard memory · Try Alina & Ryan",
    },
    {
        "code": "premium",
        "name": "Premium",
        "description": "Higher daily message allowance, premium characters, and extended context where hardware permits.",
        "daily_message_limit": 120,
        "context_message_limit": 16,
        "memory_item_limit": 60,
        "allow_premium_characters": True,
        "monthly_credits": 500,
        "price_usd_cents": 700,
        "price_pkr": 1900,
        "duration_days": 30,
        "perks_text": "120 messages/day · Priority AI replies · Deep memory · All companions",
    },
    {
        "code": "admin",
        "name": "Admin",
        "description": "Internal administrative tier subject only to physical server capacity.",
        "daily_message_limit": 500,
        "context_message_limit": 20,
        "memory_item_limit": 100,
        "allow_premium_characters": True,
        "monthly_credits": 5000,
        "price_usd_cents": 0,
        "price_pkr": 0,
        "duration_days": 365,
        "perks_text": "Administrative tier",
    },
    {
        "code": "unlimited",
        "name": "Unlimited (VIP ∞)",
        "description": "Admin-granted lifetime unlimited access with all companions and deep memory.",
        "daily_message_limit": 999999,
        "context_message_limit": 24,
        "memory_item_limit": 200,
        "allow_premium_characters": True,
        "monthly_credits": 0,
        "price_usd_cents": 0,
        "price_pkr": 0,
        "duration_days": 36500,
        "perks_text": "Unlimited daily messages · All companions · Deep memory · Lifetime",
    },
]


def is_unlimited_plan(plan: Plan | None) -> bool:
    if not plan:
        return False
    return plan.code == "unlimited" or int(getattr(plan, "daily_message_limit", 0) or 0) >= 999999


def seed_default_plans(db: Session) -> int:
    created = 0
    for item in DEFAULT_PLANS:
        if db.scalar(select(Plan).where(Plan.code == item["code"])):
            continue
        db.add(Plan(**item))
        created += 1
    db.flush()
    return created


def get_active_plan_for_user(db: Session, user_id: str) -> tuple[Plan, Subscription | None]:
    now = datetime.now(timezone.utc)
    sub = db.scalar(
        select(Subscription)
        .where(Subscription.user_id == user_id, Subscription.status == "active")
        .order_by(Subscription.starts_at.desc())
        .limit(1)
    )
    if sub:
        expires_at = sub.expires_at
        if expires_at is not None and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at is None or expires_at > now:
            plan = db.get(Plan, sub.plan_id)
            if plan:
                return plan, sub
        else:
            sub.status = "expired"
            db.flush()

    free_plan = db.scalar(select(Plan).where(Plan.code == "free"))
    if not free_plan:
        seed_default_plans(db)
        free_plan = db.scalar(select(Plan).where(Plan.code == "free"))
    assert free_plan is not None
    return free_plan, None


def assign_plan(
    db: Session,
    *,
    user_id: str,
    plan_code: str,
    days: int = 30,
    actor_admin_id: str | None = None,
    provider: str = "manual",
) -> Subscription:
    plan = db.scalar(select(Plan).where(Plan.code == plan_code))
    if not plan:
        raise ValueError(f"Unknown plan code: {plan_code}")

    # Cancel previous active subscriptions cleanly
    active_subs = db.scalars(
        select(Subscription).where(Subscription.user_id == user_id, Subscription.status == "active")
    ).all()
    for prev in active_subs:
        prev.status = "cancelled"

    now = datetime.now(timezone.utc)
    expires_at = None if plan_code in {"free", "unlimited"} else now + timedelta(days=days)
    sub = Subscription(
        user_id=user_id,
        plan_id=plan.id,
        status="active",
        provider=provider,
        starts_at=now,
        expires_at=expires_at,
    )
    db.add(sub)
    db.flush()

    write_audit_log(
        db,
        action="subscription.assigned",
        actor_type="admin" if actor_admin_id else "system",
        actor_id=actor_admin_id or "system",
        target_type="user",
        target_id=user_id,
        details={"plan_code": plan_code, "days": days, "provider": provider},
    )
    return sub


def get_today_usage(db: Session, user_id: str) -> UsageRecord:
    today = date.today()
    record = db.scalar(
        select(UsageRecord).where(UsageRecord.user_id == user_id, UsageRecord.usage_date == today)
    )
    if not record:
        record = UsageRecord(user_id=user_id, usage_date=today, messages_sent=0, messages_failed=0)
        db.add(record)
        db.flush()
    return record


def check_daily_quota(db: Session, user_id: str) -> tuple[bool, int, int, Plan]:
    plan, sub = get_active_plan_for_user(db, user_id)
    usage = get_today_usage(db, user_id)
    if is_unlimited_plan(plan):
        return True, usage.messages_sent, 999999, plan
    bonus = int(getattr(sub, "bonus_messages", 0) or 0) if sub else 0
    effective_limit = int(plan.daily_message_limit) + max(0, bonus)
    remaining = max(0, effective_limit - usage.messages_sent)
    return remaining > 0, usage.messages_sent, effective_limit, plan


def extend_or_grant_plan(
    db: Session,
    *,
    user_id: str,
    plan_code: str,
    extend_days: int = 30,
    bonus_messages: int = 0,
    actor_admin_id: str | None = None,
    provider: str = "admin_grant",
) -> Subscription:
    """Grant a plan, extend active expiry if already on the same paid plan, and optionally add bonus messages."""
    plan = db.scalar(select(Plan).where(Plan.code == plan_code))
    if not plan:
        raise ValueError(f"Unknown plan code: {plan_code}")

    now = datetime.now(timezone.utc)
    _, active_sub = get_active_plan_for_user(db, user_id)
    if active_sub and active_sub.plan_id == plan.id and plan_code not in {"free", "unlimited"}:
        base = active_sub.expires_at if active_sub.expires_at else now
        if base.tzinfo is None:
            base = base.replace(tzinfo=timezone.utc)
        if base < now:
            base = now
        if extend_days > 0:
            active_sub.expires_at = base + timedelta(days=int(extend_days))
            active_sub.reminder_24h_sent_at = None
        if bonus_messages:
            active_sub.bonus_messages = max(0, int(active_sub.bonus_messages or 0) + int(bonus_messages))
        db.flush()
        write_audit_log(
            db,
            action="subscription.extended",
            actor_type="admin" if actor_admin_id else "system",
            actor_id=actor_admin_id or "system",
            target_type="user",
            target_id=user_id,
            details={"plan_code": plan_code, "extend_days": extend_days, "bonus_messages": bonus_messages},
        )
        return active_sub

    sub = assign_plan(
        db,
        user_id=user_id,
        plan_code=plan_code,
        days=max(1, int(extend_days or 30)),
        actor_admin_id=actor_admin_id,
        provider=provider,
    )
    if bonus_messages > 0 and plan_code != "unlimited":
        sub.bonus_messages = max(0, int(bonus_messages))
        db.flush()
    return sub


def record_usage(
    db: Session,
    *,
    user_id: str,
    succeeded: bool,
    latency_ms: int,
    tokens_estimated: int,
) -> UsageRecord:
    usage = get_today_usage(db, user_id)
    if succeeded:
        usage.messages_sent += 1
        usage.tokens_estimated += max(0, tokens_estimated)
        usage.total_latency_ms += max(0, latency_ms)
    else:
        usage.messages_failed += 1
    db.flush()
    return usage


def _resolve_credit_actor(db: Session, actor_admin_id: str | None) -> tuple[str | None, str]:
    """Return (valid_admin_user_id_or_None, reason_suffix) so Telegram approvals never trip SQLite FK constraints."""
    if not actor_admin_id:
        return None, ""
    raw = str(actor_admin_id).strip()
    if not raw:
        return None, ""
    if raw.startswith("tg:"):
        return None, f" [approved by {raw}]"
    from app.models.admin import AdminUser

    if db.get(AdminUser, raw) is None:
        return None, f" [approved by {raw}]"
    return raw, ""


def adjust_credits(
    db: Session,
    *,
    user_id: str,
    amount: int,
    reason: str,
    tx_type: str = "admin_adjust",
    actor_admin_id: str | None = None,
    reference_id: str | None = None,
) -> CreditTransaction:
    if amount == 0:
        raise ValueError("Credit adjustment amount must be non-zero.")

    user = db.get(User, user_id)
    if not user:
        raise ValueError("User not found.")

    new_balance = user.credit_balance + amount
    if new_balance < 0:
        raise ValueError("Insufficient credit balance for this deduction.")

    valid_actor_id, reason_suffix = _resolve_credit_actor(db, actor_admin_id)
    full_reason = f"{reason.strip()}{reason_suffix}"[:255]

    user.credit_balance = new_balance
    tx = CreditTransaction(
        user_id=user_id,
        amount=amount,
        balance_after=new_balance,
        tx_type=tx_type,
        reason=full_reason,
        actor_admin_id=valid_actor_id,
        reference_id=reference_id,
    )
    db.add(tx)
    db.flush()

    write_audit_log(
        db,
        action="credits.adjusted",
        actor_type="admin" if actor_admin_id else "system",
        actor_id=actor_admin_id or "system",
        target_type="user",
        target_id=user_id,
        details={"amount": amount, "balance_after": new_balance, "tx_type": tx_type, "reason": full_reason},
    )
    return tx


def export_user_data(db: Session, user_id: str) -> dict[str, Any]:
    """Export all data belonging exclusively to a single user."""
    user = db.get(User, user_id)
    if not user:
        raise ValueError("User not found.")

    memories = db.scalars(select(MemoryRecord).where(MemoryRecord.user_id == user_id)).all()
    convs = db.scalars(select(Conversation).where(Conversation.user_id == user_id)).all()
    messages = db.scalars(select(Message).where(Message.user_id == user_id).order_by(Message.created_at.asc())).all()
    credits = db.scalars(
        select(CreditTransaction).where(CreditTransaction.user_id == user_id).order_by(CreditTransaction.created_at.desc())
    ).all()
    plan, sub = get_active_plan_for_user(db, user_id)

    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "user": {
            "id": user.id,
            "display_name": user.display_name,
            "preferred_nickname": user.preferred_nickname,
            "preferred_language": user.preferred_language,
            "response_mode": user.response_mode,
            "memory_enabled": user.memory_enabled,
            "status": user.status,
            "credit_balance": user.credit_balance,
            "plan": plan.code,
            "subscription_expires_at": sub.expires_at.isoformat() if sub and sub.expires_at else None,
            "created_at": user.created_at.isoformat(),
        },
        "memories": [
            {
                "id": m.id,
                "category": m.category,
                "key": m.memory_key,
                "value": m.memory_value,
                "character_id": m.character_id,
                "source": m.source,
            }
            for m in memories
        ],
        "conversations": [
            {
                "id": c.id,
                "character_id": c.character_id,
                "message_count": c.message_count,
                "detected_language": c.detected_language,
            }
            for c in convs
        ],
        "messages": [
            {
                "conversation_id": msg.conversation_id,
                "role": msg.role,
                "content": msg.content,
                "language": msg.language,
                "created_at": msg.created_at.isoformat(),
            }
            for msg in messages
        ],
        "credit_transactions": [
            {
                "amount": tx.amount,
                "balance_after": tx.balance_after,
                "type": tx.tx_type,
                "reason": tx.reason,
                "created_at": tx.created_at.isoformat(),
            }
            for tx in credits
        ],
    }


def delete_user_account(
    db: Session,
    user_id: str,
    *,
    actor_admin_id: str | None = None,
    ip_address: str = "",
) -> bool:
    """Hard-delete a user and all isolated records (including payment proofs, orders, and tickets)."""
    from app.models.support import SubscriptionOrder, SupportTicket
    from app.models.user import TelegramAccount, UserPreference, WhatsAppAccount
    from app.services.support_service import resolve_payment_proof_path

    user = db.get(User, user_id)
    if not user:
        return False

    display_name = user.display_name or ""
    wa_phone = user.whatsapp_phone or ""

    # Clean up any uploaded payment proof files safely inside confined upload directory
    proof_paths = db.scalars(
        select(SubscriptionOrder.proof_image_path).where(
            SubscriptionOrder.user_id == user_id,
            SubscriptionOrder.proof_image_path != "",
        )
    ).all()
    for rel_path in proof_paths:
        resolved = resolve_payment_proof_path(rel_path)
        if resolved is not None:
            try:
                resolved.unlink(missing_ok=True)
            except OSError:
                pass

    db.execute(delete(SubscriptionOrder).where(SubscriptionOrder.user_id == user_id))
    db.execute(delete(SupportTicket).where(SupportTicket.user_id == user_id))
    db.execute(delete(CreditTransaction).where(CreditTransaction.user_id == user_id))
    db.execute(delete(UsageRecord).where(UsageRecord.user_id == user_id))
    db.execute(delete(Subscription).where(Subscription.user_id == user_id))
    db.execute(delete(UserPreference).where(UserPreference.user_id == user_id))
    db.execute(delete(ConversationSummary).where(ConversationSummary.user_id == user_id))
    db.execute(delete(Message).where(Message.user_id == user_id))
    db.execute(delete(MemoryRecord).where(MemoryRecord.user_id == user_id))
    db.execute(delete(Conversation).where(Conversation.user_id == user_id))
    db.execute(delete(TelegramAccount).where(TelegramAccount.user_id == user_id))
    db.execute(delete(WhatsAppAccount).where(WhatsAppAccount.user_id == user_id))
    db.delete(user)
    db.flush()
    write_audit_log(
        db,
        action="user.deleted",
        actor_type="admin" if actor_admin_id else "user",
        actor_id=actor_admin_id or user_id,
        target_type="user",
        target_id=user_id,
        details={
            "method": "admin_delete" if actor_admin_id else "self_service",
            "display_name": display_name[:80],
            "had_whatsapp": bool(wa_phone),
        },
        ip_address=ip_address,
    )
    return True
