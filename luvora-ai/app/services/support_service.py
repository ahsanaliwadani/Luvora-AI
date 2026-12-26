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
        "Choose any active payment method below, transfer your plan fee, and submit your Transaction ID (TRX) for fast verification."
    ),
    "support_welcome": (
        "Welcome to Luvora AI Help & Subscription Desk!\n"
        "Ask me anything about plans, payments, promo codes, or our companions Alina & Ryan — or tap any quick button below."
    ),
    "allow_order_submissions": True,
    "allow_promo_redemption": True,
    "allow_support_tickets": True,
    "default_order_days": 30,
}

DEFAULT_PAYMENT_METHODS: list[dict[str, Any]] = [
    {
        "id": "easypaisa",
        "name": "EasyPaisa",
        "account_title": "Luvora AI Official",
        "account_number": "Set your EasyPaisa number in Admin -> Plans & Support",
        "currency": "PKR",
        "instructions": "Transfer the fee via EasyPaisa app and reply with your 11-digit Transaction ID (TID).",
        "is_active": True,
        "sort_order": 1,
    },
    {
        "id": "jazzcash",
        "name": "JazzCash",
        "account_title": "Luvora AI Official",
        "account_number": "Set your JazzCash number in Admin -> Plans & Support",
        "currency": "PKR",
        "instructions": "Send via JazzCash mobile account and reply with your TID / Reference number.",
        "is_active": True,
        "sort_order": 2,
    },
    {
        "id": "bank",
        "name": "Bank Transfer (IBFT)",
        "account_title": "Luvora AI Services",
        "account_number": "Set IBAN / Account # in Admin -> Plans & Support",
        "currency": "PKR / USD",
        "instructions": "Complete IBFT/Raast transfer and share your bank reference ID.",
        "is_active": True,
        "sort_order": 3,
    },
    {
        "id": "usdt",
        "name": "USDT (TRC20 / Binance)",
        "account_title": "Binance Pay / TRC20",
        "account_number": "Set Wallet / Binance ID in Admin -> Plans & Support",
        "currency": "USDT",
        "instructions": "Send USDT on TRC20 or Binance Pay and reply with your TxID / Order ID.",
        "is_active": True,
        "sort_order": 4,
    },
]


def _normalize_payment_method(raw: dict[str, Any], *, fallback_order: int = 10) -> dict[str, Any]:
    import re
    import uuid

    name = strip_invisible_chars(str(raw.get("name") or "Payment Method")).strip()[:64] or "Payment Method"
    raw_id = str(raw.get("id") or "").strip().lower()
    clean_id = re.sub(r"[^a-z0-9_-]", "", raw_id)[:36]
    if not clean_id:
        slug_base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:20] or "pay"
        clean_id = f"{slug_base}-{uuid.uuid4().hex[:6]}"
    return {
        "id": clean_id,
        "name": name,
        "account_title": strip_invisible_chars(str(raw.get("account_title") or "")).strip()[:80],
        "account_number": strip_invisible_chars(str(raw.get("account_number") or "")).strip()[:140],
        "currency": strip_invisible_chars(str(raw.get("currency") or "USD / PKR")).strip()[:24],
        "instructions": strip_invisible_chars(str(raw.get("instructions") or "")).strip()[:320],
        "is_active": bool(raw.get("is_active", True)),
        "sort_order": int(raw.get("sort_order") if raw.get("sort_order") is not None else fallback_order),
    }


def _load_or_init_payment_methods(db: Session) -> list[dict[str, Any]]:
    row = db.get(SystemSetting, "payment_methods")
    if not row:
        items = [dict(m) for m in DEFAULT_PAYMENT_METHODS]
        row = SystemSetting(
            key="payment_methods",
            category="billing",
            description="Configurable transaction & payment methods for Luvora AI",
            value_json=json.dumps(items, ensure_ascii=False),
        )
        db.add(row)
        db.flush()
        return items
    try:
        parsed = json.loads(row.value_json or "[]")
        if isinstance(parsed, list):
            return [_normalize_payment_method(x, fallback_order=idx + 1) for idx, x in enumerate(parsed) if isinstance(x, dict)]
    except json.JSONDecodeError:
        pass
    return []


def _save_payment_methods(db: Session, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized = sorted(
        [_normalize_payment_method(x, fallback_order=idx + 1) for idx, x in enumerate(items)],
        key=lambda m: (m["sort_order"], m["name"].lower()),
    )
    row = db.get(SystemSetting, "payment_methods")
    if not row:
        row = SystemSetting(
            key="payment_methods",
            category="billing",
            description="Configurable transaction & payment methods for Luvora AI",
        )
        db.add(row)
    row.value_json = json.dumps(normalized, ensure_ascii=False)
    db.flush()
    return normalized


def list_payment_methods(db: Session, *, active_only: bool = False) -> list[dict[str, Any]]:
    items = _load_or_init_payment_methods(db)
    items.sort(key=lambda m: (m["sort_order"], m["name"].lower()))
    if active_only:
        return [m for m in items if m.get("is_active", True)]
    return items


def get_payment_method(db: Session, method_id: str) -> dict[str, Any] | None:
    target = (method_id or "").strip().lower()
    for m in list_payment_methods(db):
        if m["id"] == target or m["name"].lower() == target:
            return m
    return None


def create_payment_method(db: Session, data: dict[str, Any]) -> dict[str, Any]:
    name = strip_invisible_chars(str(data.get("name") or "")).strip()
    if len(name) < 2:
        raise ValueError("Payment method name must be at least 2 characters.")
    items = list_payment_methods(db)
    if len(items) >= 25:
        raise ValueError("Maximum 25 payment methods allowed.")
    new_item = _normalize_payment_method(
        {
            **data,
            "id": data.get("id") or "",
            "sort_order": data.get("sort_order") if data.get("sort_order") is not None else (len(items) + 1),
        }
    )
    # Guarantee unique id
    existing_ids = {m["id"] for m in items}
    if new_item["id"] in existing_ids:
        import uuid
        new_item["id"] = f"{new_item['id'][:24]}-{uuid.uuid4().hex[:4]}"
    items.append(new_item)
    _save_payment_methods(db, items)
    return new_item


def update_payment_method(db: Session, method_id: str, updates: dict[str, Any]) -> dict[str, Any]:
    target = (method_id or "").strip().lower()
    items = list_payment_methods(db)
    found_idx = next((idx for idx, m in enumerate(items) if m["id"] == target), None)
    if found_idx is None:
        raise ValueError("Payment method not found.")
    merged = dict(items[found_idx])
    for field in ("name", "account_title", "account_number", "currency", "instructions", "is_active", "sort_order"):
        if field in updates and updates[field] is not None:
            merged[field] = updates[field]
    if len(str(merged.get("name") or "").strip()) < 2:
        raise ValueError("Payment method name must be at least 2 characters.")
    merged["id"] = target
    items[found_idx] = _normalize_payment_method(merged)
    _save_payment_methods(db, items)
    return items[found_idx]


def delete_payment_method(db: Session, method_id: str) -> bool:
    target = (method_id or "").strip().lower()
    items = list_payment_methods(db)
    remaining = [m for m in items if m["id"] != target]
    if len(remaining) == len(items):
        return False
    _save_payment_methods(db, remaining)
    return True


def format_payment_methods_text(db: Session) -> str:
    methods = list_payment_methods(db, active_only=True)
    if not methods:
        return "Contact support for current payment details."
    lines: list[str] = []
    for m in methods:
        acct = f" — `{m['account_number']}`" if m.get("account_number") else ""
        title = f" ({m['account_title']})" if m.get("account_title") else ""
        curr = f" [{m['currency']}]" if m.get("currency") else ""
        lines.append(f"• {m['name']}{curr}{acct}{title}")
    return "\n".join(lines)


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
