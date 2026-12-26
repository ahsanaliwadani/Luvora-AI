"""Subscription plans, manual payment orders, promo codes, support tickets, and live Telegram notifications."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.admin import SystemSetting
from app.models.billing import CreditTransaction, Plan, Subscription
from app.models.support import PromoCode, SubscriptionOrder, SupportTicket
from app.models.user import TelegramAccount, User
from app.security.audit import write_audit_log
from app.security.sanitize import strip_invisible_chars
from app.services.usage_service import adjust_credits, assign_plan

logger = logging.getLogger(__name__)

DEFAULT_BILLING_CONFIG: dict[str, Any] = {
    "currency_label": "USD / PKR",
    "payment_instructions": (
        "To activate Premium, transfer via EasyPaisa / JazzCash / Bank / USDT and tap 'Submit Payment Ref' with your Transaction ID.\n"
        "Edit these payment account details anytime inside Admin Dashboard -> Subscriptions & Support."
    ),
    "support_welcome": (
        "Welcome to Luvora AI Subscription & Support Desk!\n"
        "Check plans, submit payment verification, redeem promo codes, or open a support ticket anytime."
    ),
    "allow_order_submissions": True,
    "allow_promo_redemption": True,
    "allow_support_tickets": True,
    "default_order_days": 30,
}


def get_billing_config(db: Session) -> dict[str, Any]:
    cfg = dict(DEFAULT_BILLING_CONFIG)
    row = db.get(SystemSetting, "billing_config")
    if row and row.value_json:
        try:
            stored = json.loads(row.value_json)
            if isinstance(stored, dict):
                cfg.update({k: v for k, v in stored.items() if k in cfg})
        except json.JSONDecodeError:
            pass
    cfg["allow_order_submissions"] = bool(cfg.get("allow_order_submissions", True))
    cfg["allow_promo_redemption"] = bool(cfg.get("allow_promo_redemption", True))
    cfg["allow_support_tickets"] = bool(cfg.get("allow_support_tickets", True))
    cfg["default_order_days"] = max(1, min(365, int(cfg.get("default_order_days") or 30)))
    return cfg


def save_billing_config(db: Session, updates: dict[str, Any]) -> dict[str, Any]:
    cfg = get_billing_config(db)
    if "currency_label" in updates:
        cfg["currency_label"] = strip_invisible_chars(str(updates["currency_label"] or "USD / PKR"))[:40]
    if "payment_instructions" in updates:
        cfg["payment_instructions"] = strip_invisible_chars(str(updates["payment_instructions"] or ""))[:1500]
    if "support_welcome" in updates:
        cfg["support_welcome"] = strip_invisible_chars(str(updates["support_welcome"] or ""))[:800]
    for flag in ("allow_order_submissions", "allow_promo_redemption", "allow_support_tickets"):
        if flag in updates:
            cfg[flag] = bool(updates[flag])
    if "default_order_days" in updates and updates["default_order_days"] not in (None, ""):
        cfg["default_order_days"] = max(1, min(365, int(updates["default_order_days"])))

    row = db.get(SystemSetting, "billing_config")
    if not row:
        row = SystemSetting(
            key="billing_config",
            category="billing",
            description="Luvora AI payment instructions, currency & self-serve support bot configuration",
        )
        db.add(row)
    row.value_json = json.dumps(cfg, ensure_ascii=False)
    db.flush()
    return cfg


def create_subscription_order(
    db: Session,
    *,
    user_id: str,
    bot_key: str = "support",
    telegram_chat_id: int | None = None,
    plan_code: str = "premium",
    duration_days: int = 30,
    payment_method: str = "manual",
    payment_reference: str = "",
    amount_label: str = "",
) -> SubscriptionOrder:
    plan = db.scalar(select(Plan).where(Plan.code == plan_code, Plan.is_active.is_(True)))
    if not plan:
        raise ValueError(f"Plan '{plan_code}' is not active.")
    ref = strip_invisible_chars(payment_reference).strip()[:255]
    if len(ref) < 3:
        raise ValueError("Please provide a valid payment reference / Transaction ID.")

    order = SubscriptionOrder(
        user_id=user_id,
        bot_key=bot_key,
        telegram_chat_id=telegram_chat_id,
        plan_code=plan.code,
        duration_days=max(1, min(365, int(duration_days or 30))),
        payment_method=strip_invisible_chars(payment_method).strip()[:48] or "manual",
        payment_reference=ref,
        amount_label=amount_label or (f"${plan.price_usd_cents / 100:.2f}" if plan.price_usd_cents else "Free"),
        status="pending",
    )
    db.add(order)
    db.flush()
    return order


def review_subscription_order(
    db: Session,
    order_id: str,
    *,
    decision: str,
    duration_days: int | None = None,
    admin_note: str = "",
    actor_admin_id: str | None = None,
) -> SubscriptionOrder:
    order = db.get(SubscriptionOrder, order_id)
    if not order:
        raise ValueError("Subscription order not found.")
    if order.status != "pending":
        raise ValueError(f"Order is already {order.status}.")

    clean_decision = decision.strip().lower()
    if clean_decision not in {"approved", "rejected"}:
        raise ValueError("Decision must be 'approved' or 'rejected'.")

    now = datetime.now(timezone.utc)
    days = max(1, min(365, int(duration_days or order.duration_days or 30)))
    order.duration_days = days
    order.admin_note = strip_invisible_chars(admin_note).strip()[:500]
    order.reviewed_by = actor_admin_id
    order.reviewed_at = now
    order.status = clean_decision

    if clean_decision == "approved":
        assign_plan(
            db,
            user_id=order.user_id,
            plan_code=order.plan_code,
            days=days,
            actor_admin_id=actor_admin_id,
            provider=f"order:{order.payment_method}",
        )
        plan = db.scalar(select(Plan).where(Plan.code == order.plan_code))
        if plan and plan.monthly_credits > 0:
            adjust_credits(
                db,
                user_id=order.user_id,
                amount=plan.monthly_credits,
                reason=f"{plan.name} subscription activated ({days}d)",
                tx_type="grant",
                actor_admin_id=actor_admin_id,
                reference_id=f"order:{order.id}",
            )

    write_audit_log(
        db,
        action=f"subscription_order.{clean_decision}",
        actor_id=actor_admin_id or "system",
        target_type="subscription_order",
        target_id=order.id,
        details={
            "user_id": order.user_id,
            "plan_code": order.plan_code,
            "duration_days": days,
            "admin_note": order.admin_note,
        },
    )
    db.flush()
    return order


def redeem_promo_code(db: Session, *, user_id: str, raw_code: str) -> dict[str, Any]:
    code_str = re_clean_code(raw_code)
    if not code_str:
        raise ValueError("Enter a valid promo code.")

    promo = db.scalar(select(PromoCode).where(PromoCode.code == code_str))
    if not promo or not promo.is_active:
        raise ValueError("This promo code is invalid or inactive.")

    now = datetime.now(timezone.utc)
    if promo.expires_at is not None:
        exp = promo.expires_at if promo.expires_at.tzinfo else promo.expires_at.replace(tzinfo=timezone.utc)
        if exp <= now:
            raise ValueError("This promo code has expired.")

    if promo.used_count >= promo.max_uses:
        raise ValueError("This promo code has reached its maximum redemptions.")

    ref_tag = f"promo:{promo.code}"
    already_tx = db.scalar(
        select(CreditTransaction).where(CreditTransaction.user_id == user_id, CreditTransaction.reference_id == ref_tag)
    )
    already_sub = db.scalar(
        select(Subscription).where(Subscription.user_id == user_id, Subscription.provider == ref_tag)
    )
    if already_tx or already_sub:
        raise ValueError("You have already redeemed this promo code.")

    summary = ""
    if promo.reward_type == "credits":
        if promo.credits_amount <= 0:
            raise ValueError("Promo code has invalid credit reward.")
        tx = adjust_credits(
            db,
            user_id=user_id,
            amount=promo.credits_amount,
            reason=f"Promo code redeemed: {promo.code}",
            tx_type="bonus",
            reference_id=ref_tag,
        )
        summary = f"+{promo.credits_amount} bonus credits added (Balance: {tx.balance_after})."
    else:
        assign_plan(
            db,
            user_id=user_id,
            plan_code=promo.plan_code or "premium",
            days=max(1, promo.days or 30),
            provider=ref_tag,
        )
        if promo.credits_amount > 0:
            adjust_credits(
                db,
                user_id=user_id,
                amount=promo.credits_amount,
                reason=f"Promo bundle bonus: {promo.code}",
                tx_type="bonus",
                reference_id=ref_tag,
            )
        summary = f"{(promo.plan_code or 'premium').title()} plan activated for {promo.days} day(s)!"

    promo.used_count = int(promo.used_count or 0) + 1
    db.flush()
    return {"code": promo.code, "reward_type": promo.reward_type, "summary": summary}


def re_clean_code(raw: str) -> str:
    return "".join(ch for ch in (raw or "").strip().upper() if ch.isalnum() or ch in {"-", "_"})[:48]


def create_support_ticket(
    db: Session,
    *,
    user_id: str,
    bot_key: str = "support",
    telegram_chat_id: int | None = None,
    subject: str = "General Support",
    message: str,
) -> SupportTicket:
    body = strip_invisible_chars(message).strip()[:2000]
    if len(body) < 3:
        raise ValueError("Please write a brief message describing how we can help.")
    ticket = SupportTicket(
        user_id=user_id,
        bot_key=bot_key,
        telegram_chat_id=telegram_chat_id,
        subject=strip_invisible_chars(subject).strip()[:120] or "General Support",
        message=body,
        status="open",
    )
    db.add(ticket)
    db.flush()
    return ticket


def reply_support_ticket(
    db: Session,
    ticket_id: str,
    *,
    admin_reply: str = "",
    status: str = "replied",
    actor_admin_id: str | None = None,
) -> SupportTicket:
    ticket = db.get(SupportTicket, ticket_id)
    if not ticket:
        raise ValueError("Support ticket not found.")
    clean_status = status.strip().lower()
    if clean_status not in {"open", "replied", "closed"}:
        raise ValueError("Ticket status must be open, replied, or closed.")
    clean_reply = strip_invisible_chars(admin_reply).strip()[:2000]
    if clean_reply:
        ticket.admin_reply = clean_reply
    ticket.status = clean_status
    ticket.replied_by = actor_admin_id
    ticket.updated_at = datetime.now(timezone.utc)
    write_audit_log(
        db,
        action="support_ticket.updated",
        actor_id=actor_admin_id or "system",
        target_type="support_ticket",
        target_id=ticket.id,
        details={"status": clean_status, "has_reply": bool(clean_reply)},
    )
    db.flush()
    return ticket


async def notify_telegram_user(
    app_state: Any,
    db: Session,
    *,
    user_id: str,
    preferred_bot_key: str | None,
    fallback_chat_id: int | None,
    text: str,
) -> bool:
    """Best-effort live Telegram DM delivery when Admin approves an order or replies to a ticket."""
    tg_apps = getattr(app_state, "telegram_apps", None) or {}
    chat_id = fallback_chat_id
    if not chat_id:
        acct = db.scalar(select(TelegramAccount).where(TelegramAccount.user_id == user_id))
        chat_id = acct.chat_id if acct and acct.chat_id else (acct.telegram_user_id if acct else None)
    if not chat_id:
        return False

    order_keys = []
    if preferred_bot_key and preferred_bot_key in tg_apps:
        order_keys.append(preferred_bot_key)
    for key in ("support", "alina", "ryan", "default"):
        if key in tg_apps and key not in order_keys:
            order_keys.append(key)

    for key in order_keys:
        tg_app = tg_apps.get(key)
        if not tg_app:
            continue
        try:
            await tg_app.bot.send_message(chat_id=chat_id, text=text)
            return True
        except Exception as exc:
            logger.debug("Notify via bot '%s' failed for user %s: %s", key, user_id, exc)
    return False
