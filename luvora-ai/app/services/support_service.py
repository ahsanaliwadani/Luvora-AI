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
    "admin_telegram_ids": "",
    "support_ai_model": "qwen2.5:1.5b-instruct-q4_K_M",
}

DEFAULT_SUPPORT_FAQ_KB = (
    "English FAQ:\n"
    "- Free Trial: Every new user gets a daily message limit to try Alina & Ryan privately.\n"
    "- Upgrade: Tap 'Plans & Upgrade' -> pick plan -> choose JazzCash/EasyPaisa/SadaPay/NayaPay/Bank/USDT -> send payment screenshot or TRX ID. Verification takes 5-15 mins.\n"
    "- Companions: Alina is your warm girlfriend persona; Ryan is your witty boyfriend persona. Each bot has separate private memory.\n"
    "- Human Help: Use /human or tap 'Talk to Human Admin' anytime.\n\n"
    "Roman Urdu FAQ:\n"
    "- Payment ka tareeqa: 'Plans & Upgrade' kholen, apna plan aur JazzCash/EasyPaisa/SadaPay/NayaPay select karein, fee bhej kar screenshot ya TRX ID bhej dein. 5-15 minute mein VIP activate ho jata ha.\n"
    "- Agar bot reply na de ya koi masla ho to /human bhej kar admin se seedhi baat karein.\n\n"
    "اردو FAQ:\n"
    "- پریمیم ایکٹیویشن: 'Plans & Upgrade' سے اپنا پلان منتخب کریں، ایزی پیسہ، جاز کیش یا بینک سے ادائیگی کر کے اسکرین شاٹ یا ٹرانزیکشن آئی ڈی بھیجیں۔ 5 سے 15 منٹ میں ایکٹیویشن ہو جائے گی۔\n"
    "- اگر کوئی مسئلہ ہو تو /human لکھ کر ایڈمن سے رابطہ کریں۔"
)

DEFAULT_PAYMENT_METHODS: list[dict[str, Any]] = [
    {
        "id": "easypaisa",
        "name": "EasyPaisa",
        "account_title": "Luvora AI Official",
        "account_number": "Set your EasyPaisa number in Admin -> Plans & Support",
        "currency": "PKR",
        "instructions": "Transfer the fee via EasyPaisa app and reply with your 11-digit Transaction ID (TID) or screenshot.",
        "is_active": True,
        "sort_order": 1,
    },
    {
        "id": "jazzcash",
        "name": "JazzCash",
        "account_title": "Luvora AI Official",
        "account_number": "Set your JazzCash number in Admin -> Plans & Support",
        "currency": "PKR",
        "instructions": "Send via JazzCash mobile account and reply with your TID / screenshot.",
        "is_active": True,
        "sort_order": 2,
    },
    {
        "id": "sadapay",
        "name": "SadaPay",
        "account_title": "Luvora AI Official",
        "account_number": "Set your SadaPay number in Admin -> Plans & Support",
        "currency": "PKR",
        "instructions": "Send via SadaPay and upload your payment screenshot or Reference ID.",
        "is_active": True,
        "sort_order": 3,
    },
    {
        "id": "nayapay",
        "name": "NayaPay",
        "account_title": "Luvora AI Official",
        "account_number": "Set your NayaPay ID/number in Admin -> Plans & Support",
        "currency": "PKR",
        "instructions": "Send via NayaPay and upload your payment screenshot or Reference ID.",
        "is_active": True,
        "sort_order": 4,
    },
    {
        "id": "bank",
        "name": "Bank Transfer (IBFT)",
        "account_title": "Luvora AI Services",
        "account_number": "Set IBAN / Account # in Admin -> Plans & Support",
        "currency": "PKR / USD",
        "instructions": "Complete IBFT/Raast transfer and share your bank reference ID or screenshot.",
        "is_active": True,
        "sort_order": 5,
    },
    {
        "id": "usdt",
        "name": "USDT (TRC20 / Binance)",
        "account_title": "Binance Pay / TRC20",
        "account_number": "Set Wallet / Binance ID in Admin -> Plans & Support",
        "currency": "USDT",
        "instructions": "Send USDT on TRC20 or Binance Pay and reply with your TxID / Order ID or screenshot.",
        "is_active": True,
        "sort_order": 6,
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
    cfg["admin_telegram_ids"] = strip_invisible_chars(str(cfg.get("admin_telegram_ids") or "")).strip()[:240]
    cfg["support_ai_model"] = strip_invisible_chars(str(cfg.get("support_ai_model") or "qwen2.5:1.5b-instruct-q4_K_M")).strip()[:80]
    return cfg


def save_billing_config(db: Session, updates: dict[str, Any]) -> dict[str, Any]:
    cfg = get_billing_config(db)
    if "currency_label" in updates:
        cfg["currency_label"] = strip_invisible_chars(str(updates["currency_label"] or "USD / PKR"))[:40]
    if "payment_instructions" in updates:
        cfg["payment_instructions"] = strip_invisible_chars(str(updates["payment_instructions"] or ""))[:1500]
    if "support_welcome" in updates:
        cfg["support_welcome"] = strip_invisible_chars(str(updates["support_welcome"] or ""))[:800]
    if "admin_telegram_ids" in updates:
        cfg["admin_telegram_ids"] = strip_invisible_chars(str(updates["admin_telegram_ids"] or "")).strip()[:240]
    if "support_ai_model" in updates:
        cfg["support_ai_model"] = strip_invisible_chars(str(updates["support_ai_model"] or "")).strip()[:80]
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


def get_admin_telegram_ids(db: Session) -> set[int]:
    """Combine ADMIN_TELEGRAM_IDS from .env and billing_config DB setting."""
    from app.config import get_settings

    ids = set(get_settings().admin_telegram_id_set())
    cfg = get_billing_config(db)
    for part in str(cfg.get("admin_telegram_ids") or "").replace(";", ",").split(","):
        raw = part.strip()
        if not raw:
            continue
        try:
            ids.add(int(raw))
        except ValueError:
            continue
    return ids


def get_support_faq_kb(db: Session) -> dict[str, Any]:
    row = db.get(SystemSetting, "support_faq_kb")
    if not row or not row.value_json:
        return {"knowledge_text": DEFAULT_SUPPORT_FAQ_KB, "persona_note": "Friendly, concise, helpful customer support agent.", "updated_at": None}
    try:
        parsed = json.loads(row.value_json)
        if isinstance(parsed, dict):
            return {
                "knowledge_text": str(parsed.get("knowledge_text") or DEFAULT_SUPPORT_FAQ_KB),
                "persona_note": str(parsed.get("persona_note") or "Friendly, concise, helpful customer support agent."),
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            }
    except json.JSONDecodeError:
        pass
    return {"knowledge_text": DEFAULT_SUPPORT_FAQ_KB, "persona_note": "Friendly, concise, helpful customer support agent.", "updated_at": None}


def save_support_faq_kb(db: Session, *, knowledge_text: str, persona_note: str = "") -> dict[str, Any]:
    payload = {
        "knowledge_text": strip_invisible_chars(str(knowledge_text or "")).strip()[:8000],
        "persona_note": strip_invisible_chars(str(persona_note or "")).strip()[:800],
    }
    row = db.get(SystemSetting, "support_faq_kb")
    if not row:
        row = SystemSetting(
            key="support_faq_kb",
            category="support",
            description="Trilingual FAQ & billing knowledge base for the Luvora Support AI bot",
        )
        db.add(row)
    row.value_json = json.dumps(payload, ensure_ascii=False)
    db.flush()
    return {**payload, "updated_at": row.updated_at.isoformat() if row.updated_at else None}


def save_payment_proof_bytes(raw_bytes: bytes, *, extension: str = ".jpg") -> str:
    """Persist validated payment proof image safely under upload_dir/proofs with a random UUID filename."""
    import uuid
    from pathlib import Path
    from app.config import get_settings

    ext = extension.lower() if extension.lower() in {".jpg", ".jpeg", ".png", ".webp"} else ".jpg"
    if len(raw_bytes) > 5 * 1024 * 1024:
        raise ValueError("Screenshot must be 5 MB or smaller.")
    if len(raw_bytes) < 32:
        raise ValueError("Uploaded image appears empty or invalid.")

    # Minimal magic-byte sanity validation
    valid_magic = (
        raw_bytes.startswith(b"\xff\xd8\xff")
        or raw_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        or (raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP")
    )
    if not valid_magic:
        raise ValueError("Only valid JPG, PNG, or WebP screenshots are accepted.")

    base_dir = (Path(get_settings().upload_dir).resolve().parent / "proofs").resolve()
    base_dir.mkdir(parents=True, exist_ok=True)
    filename = f"proof_{uuid.uuid4().hex}{ext}"
    dest = (base_dir / filename).resolve()
    if not str(dest).startswith(str(base_dir) + "/"):
        raise ValueError("Invalid proof destination path.")
    dest.write_bytes(raw_bytes)
    return filename


def resolve_payment_proof_path(filename: str) -> "Any":
    """Return resolved Path inside private proofs directory (outside public /uploads) or None if unsafe/missing."""
    from pathlib import Path
    from app.config import get_settings

    clean = Path(filename or "").name
    if not clean or clean != (filename or "") or ".." in clean or "/" in clean or "\\" in clean:
        return None
    base_dir = (Path(get_settings().upload_dir).resolve().parent / "proofs").resolve()
    target = (base_dir / clean).resolve()
    if not str(target).startswith(str(base_dir) + "/") or not target.is_file():
        return None
    return target


def evaluate_discount_coupon(
    db: Session,
    *,
    raw_code: str,
    plan_price_pkr: int,
    plan_price_usd_cents: int,
) -> dict[str, Any]:
    """Validate a percent or flat_pkr discount coupon without consuming it until order creation."""
    code_str = re_clean_code(raw_code)
    if not code_str:
        raise ValueError("Enter a valid coupon code.")
    promo = db.scalar(select(PromoCode).where(PromoCode.code == code_str))
    if not promo or not promo.is_active:
        raise ValueError("Coupon code is invalid or inactive.")
    now = datetime.now(timezone.utc)
    if promo.expires_at is not None:
        exp = promo.expires_at if promo.expires_at.tzinfo else promo.expires_at.replace(tzinfo=timezone.utc)
        if exp <= now:
            raise ValueError("This coupon code has expired.")
    if promo.used_count >= promo.max_uses:
        raise ValueError("This coupon code has reached its usage limit.")

    d_type = (getattr(promo, "discount_type", "") or "").lower()
    if d_type not in {"percent", "flat_pkr"}:
        if promo.reward_type in {"percent", "flat_pkr"}:
            d_type = promo.reward_type
        else:
            raise ValueError("Use /redeem for free-days or credits promo codes.")

    d_val = max(0, int(getattr(promo, "discount_value", 0) or 0))
    if d_type == "percent":
        pct = max(1, min(100, d_val))
        final_pkr = max(0, int(round(plan_price_pkr * (100 - pct) / 100)))
        final_usd = max(0, int(round(plan_price_usd_cents * (100 - pct) / 100)))
        label = f"{pct}% OFF"
    else:
        final_pkr = max(0, plan_price_pkr - d_val)
        ratio = (final_pkr / plan_price_pkr) if plan_price_pkr > 0 else 1.0
        final_usd = max(0, int(round(plan_price_usd_cents * ratio)))
        label = f"Rs {d_val} OFF"

    return {
        "code": promo.code,
        "discount_type": d_type,
        "discount_value": d_val,
        "discount_label": label,
        "final_pkr": final_pkr,
        "final_usd_cents": final_usd,
    }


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
    proof_image_path: str = "",
    amount_label: str = "",
    amount_pkr: int | None = None,
    amount_usd_cents: int | None = None,
    coupon_code: str = "",
    discount_applied: str = "",
) -> SubscriptionOrder:
    plan = db.scalar(select(Plan).where(Plan.code == plan_code, Plan.is_active.is_(True)))
    if not plan:
        raise ValueError(f"Plan '{plan_code}' is not active.")
    ref = strip_invisible_chars(payment_reference).strip()[:255]
    if len(ref) < 3 and not proof_image_path:
        raise ValueError("Please provide a valid payment reference / Transaction ID or screenshot.")
    if not ref and proof_image_path:
        ref = "SCREENSHOT_UPLOADED"

    plan_pkr = int(getattr(plan, "price_pkr", 0) or 0)
    plan_usd = int(plan.price_usd_cents or 0)
    final_pkr = plan_pkr if amount_pkr is None else max(0, int(amount_pkr))
    final_usd = plan_usd if amount_usd_cents is None else max(0, int(amount_usd_cents))

    clean_coupon = re_clean_code(coupon_code) if coupon_code else ""
    applied_note = strip_invisible_chars(discount_applied).strip()[:80]
    if clean_coupon and not applied_note:
        disc = evaluate_discount_coupon(
            db,
            raw_code=clean_coupon,
            plan_price_pkr=plan_pkr,
            plan_price_usd_cents=plan_usd,
        )
        final_pkr = disc["final_pkr"]
        final_usd = disc["final_usd_cents"]
        applied_note = disc["discount_label"]
        promo_row = db.scalar(select(PromoCode).where(PromoCode.code == disc["code"]))
        if promo_row:
            promo_row.used_count = int(promo_row.used_count or 0) + 1

    eff_days = int(duration_days or getattr(plan, "duration_days", 30) or 30)
    eff_label = amount_label
    if not eff_label:
        parts = []
        if final_pkr > 0:
            parts.append(f"Rs {final_pkr}")
        if final_usd > 0:
            parts.append(f"${final_usd / 100:.2f}")
        eff_label = " / ".join(parts) if parts else "Free"

    order = SubscriptionOrder(
        user_id=user_id,
        bot_key=bot_key,
        telegram_chat_id=telegram_chat_id,
        plan_code=plan.code,
        duration_days=max(1, min(365, eff_days)),
        payment_method=strip_invisible_chars(payment_method).strip()[:48] or "manual",
        payment_reference=ref,
        proof_image_path=strip_invisible_chars(proof_image_path).strip()[:255],
        amount_label=eff_label,
        amount_pkr=final_pkr,
        amount_usd_cents=final_usd,
        coupon_code=clean_coupon,
        discount_applied=applied_note,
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
            from app.models.admin import AdminUser

            credit_actor: str | None = actor_admin_id
            credit_reason = f"{plan.name} subscription activated ({days}d)"
            if actor_admin_id and (actor_admin_id.startswith("tg:") or db.get(AdminUser, actor_admin_id) is None):
                credit_actor = None
                credit_reason = f"{credit_reason} [approved by {actor_admin_id}]"
            adjust_credits(
                db,
                user_id=order.user_id,
                amount=plan.monthly_credits,
                reason=credit_reason,
                tx_type="grant",
                actor_admin_id=credit_actor,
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


async def notify_telegram_user_all_bots(
    app_state: Any,
    db: Session,
    *,
    user_id: str,
    fallback_chat_id: int | None,
    text: str,
) -> int:
    """Deliver a confirmation receipt on Support Bot AND active Companion Bot(s) (Alina/Ryan)."""
    tg_apps = getattr(app_state, "telegram_apps", None) or {}
    chat_id = fallback_chat_id
    if not chat_id:
        acct = db.scalar(select(TelegramAccount).where(TelegramAccount.user_id == user_id))
        chat_id = acct.chat_id if acct and acct.chat_id else (acct.telegram_user_id if acct else None)
    if not chat_id:
        return 0

    delivered = 0
    for key in ("support", "alina", "ryan", "default"):
        tg_app = tg_apps.get(key)
        if not tg_app:
            continue
        try:
            await tg_app.bot.send_message(chat_id=chat_id, text=text)
            delivered += 1
        except Exception as exc:
            logger.debug("Multi-bot receipt via '%s' skipped for %s: %s", key, user_id, exc)
    return delivered


async def notify_admin_telegram_order(
    app_state: Any,
    db: Session,
    *,
    order: SubscriptionOrder,
    user: User,
) -> int:
    """Push instant Telegram approval card (+ proof screenshot if uploaded) to Admin Telegram IDs."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    admin_ids = get_admin_telegram_ids(db)
    tg_apps = getattr(app_state, "telegram_apps", None) or {}
    bot_app = tg_apps.get("support") or tg_apps.get("alina") or tg_apps.get("ryan") or tg_apps.get("default")
    if not admin_ids or not bot_app:
        return 0

    acct = user.telegram_account
    uname = f"@{acct.username}" if acct and acct.username else f"id:{acct.telegram_user_id if acct else user.id[:8]}"
    caption = (
        f"🆕 New Payment Request #{order.id[:8]}\n"
        f"• User: {user.display_name} ({uname})\n"
        f"• Plan: {order.plan_code.title()} ({order.duration_days}d)\n"
        f"• Amount: {order.amount_label}"
        + (f" ({order.discount_applied} via {order.coupon_code})" if order.coupon_code else "")
        + f"\n• Method: {order.payment_method}\n"
        f"• TRX / Ref: {order.payment_reference}"
    )
    markup = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✅ Approve & Activate", callback_data=f"adm:app:{order.id}"),
                InlineKeyboardButton("❌ Reject", callback_data=f"adm:rej:{order.id}"),
            ]
        ]
    )
    proof_path = resolve_payment_proof_path(order.proof_image_path) if order.proof_image_path else None
    sent = 0
    for admin_chat_id in admin_ids:
        try:
            if proof_path is not None:
                with open(proof_path, "rb") as fh:
                    await bot_app.bot.send_photo(chat_id=admin_chat_id, photo=fh, caption=caption, reply_markup=markup)
            else:
                await bot_app.bot.send_message(chat_id=admin_chat_id, text=caption, reply_markup=markup)
            sent += 1
        except Exception as exc:
            logger.debug("Admin order alert failed for %s: %s", admin_chat_id, exc)
    return sent


async def notify_admin_telegram_escalation(
    app_state: Any,
    db: Session,
    *,
    ticket: SupportTicket,
    user: User,
    recent_context: str = "",
) -> int:
    """Forward /human escalation alert with user context to Admin Telegram IDs."""
    admin_ids = get_admin_telegram_ids(db)
    tg_apps = getattr(app_state, "telegram_apps", None) or {}
    bot_app = tg_apps.get("support") or tg_apps.get("alina") or tg_apps.get("ryan") or tg_apps.get("default")
    if not admin_ids or not bot_app:
        return 0

    acct = user.telegram_account
    uname = f"@{acct.username}" if acct and acct.username else f"id:{acct.telegram_user_id if acct else user.id[:8]}"
    msg = (
        f"🚨 Human Support Escalation #{ticket.id[:8]}\n"
        f"• User: {user.display_name} ({uname})\n"
        f"• Message: {ticket.message[:500]}\n"
        + (f"\nRecent Bot Context:\n{recent_context[:400]}" if recent_context else "")
        + "\n\nReply directly from Admin Panel -> Plans & Support -> Tickets."
    )
    sent = 0
    for admin_chat_id in admin_ids:
        try:
            await bot_app.bot.send_message(chat_id=admin_chat_id, text=msg)
            sent += 1
        except Exception as exc:
            logger.debug("Admin escalation alert failed for %s: %s", admin_chat_id, exc)
    return sent


async def build_support_ai_reply(
    db: Session,
    *,
    user_message: str,
    user_snapshot: str = "",
    history: list[dict[str, str]] | None = None,
    record_hits: bool = True,
) -> dict[str, Any]:
    """Shared trilingual AI helpdesk responder used by both Telegram Support Bot and Admin Test Studio."""
    from app.config import get_settings
    from app.services.ai_engine import ai_engine
    from app.services.bot_registry import get_bot_runtime_config
    from app.services.language import detect_language
    from app.services.training_service import retrieve_training_context

    settings = get_settings()
    billing_cfg = get_billing_config(db)
    sup_cfg = get_bot_runtime_config(db, "support")
    faq_kb = get_support_faq_kb(db)
    lang = detect_language(user_message)

    plans = list(db.scalars(select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.price_usd_cents.asc())).all())
    plans_summary = "; ".join(
        f"{p.name}: {'Free' if (p.price_usd_cents == 0 and getattr(p, 'price_pkr', 0) == 0) else (f'Rs {p.price_pkr} / ${p.price_usd_cents / 100:.2f}' if getattr(p, 'price_pkr', 0) else f'${p.price_usd_cents / 100:.2f}')} ({getattr(p, 'duration_days', 30)}d, {p.daily_message_limit} msgs/day)"
        for p in plans
        if p.code not in {"admin", "unlimited"}
    )
    methods = list_payment_methods(db, active_only=True)
    methods_summary = "; ".join(
        f"{m['name']} ({m.get('currency', '')}): {m.get('account_number', '')} [{m.get('account_title', '')}]"
        for m in methods
    )

    retrieved = retrieve_training_context(
        db,
        bot_key="support",
        query=user_message,
        max_chunks=3,
        max_chars=520,
        record_hits=record_hits,
    )
    trained_text = retrieved.notes_text
    trained_example = retrieved.matched_example

    fallback_answer = (
        f"• Available Plans: {plans_summary or 'Free & Premium'}\n"
        + (f"• Payment Methods: {methods_summary}\n" if methods_summary else "")
        + "Tap 'Plans & Upgrade' to pay, upload screenshot/TRX, or use /human for admin help!"
    )

    if trained_example and len(user_message) <= 75 and any(tok in trained_example[0].lower() for tok in user_message.lower().split() if len(tok) >= 3):
        return {
            "reply": trained_example[1],
            "language": lang,
            "model_used": "faq_match",
            "latency_ms": 0,
            "ok": True,
        }

    alina_u = f"@{settings.alina_bot_username.lstrip('@')}" if settings.alina_bot_username else "Alina"
    ryan_u = f"@{settings.ryan_bot_username.lstrip('@')}" if settings.ryan_bot_username else "Ryan"

    sys_lines = [
        "You are Luvora AI's friendly, concise Customer Support & Subscription Assistant on Telegram.",
        f"Tone: {faq_kb.get('persona_note') or 'Friendly, crisp, helpful.'}",
        "Answer in 2-4 clear sentences using ONLY the verified platform facts below. Never invent prices, phone numbers, accounts, or poetic filler.",
        f"Active Plans: {plans_summary or 'Free and Premium plans'}",
        f"Active Payment Methods: {methods_summary or 'Use Plans & Upgrade button for details'}",
        f"Companions: {alina_u} (Girlfriend bot) & {ryan_u} (Boyfriend bot) — separate private memory.",
        "Payment flow: /plans -> pick plan -> pick method -> send payment screenshot or TRX ID -> Admin approves (usually 5-15 mins).",
        "Human support: /human or 'Talk to Human Admin' button sends a ticket directly to the admin.",
        "Promo/Coupon: /redeem CODE for free days/credits, or send coupon code during checkout.",
    ]
    if user_snapshot:
        sys_lines.append(f"Live User Account: {user_snapshot}")
    if faq_kb.get("knowledge_text"):
        sys_lines.append(f"Official Support FAQ:\n{faq_kb['knowledge_text'][:1100]}")
    bot_addon = str(sup_cfg.get("system_prompt_addon") or "").strip()
    if bot_addon:
        sys_lines.append(f"Admin Notes: {bot_addon[:280]}")
    if trained_text:
        sys_lines.append(f"Extra Training Knowledge: {trained_text[:450]}")

    if lang == "roman_ur":
        sys_lines.append("STRICT LANGUAGE: Reply 100% in natural Pakistani Roman Urdu. Do NOT use English sentences or poetic Hindi words like gulzaar/darya/jeevan/samay.")
    elif lang == "ur":
        sys_lines.append("STRICT LANGUAGE: Reply 100% in natural everyday Pakistani Urdu script (اردو).")
    else:
        sys_lines.append("STRICT LANGUAGE: Reply 100% in clear, friendly casual English.")

    messages: list[dict[str, str]] = [{"role": "system", "content": "\n".join(sys_lines)}]
    for item in (history or [])[-4:]:
        if isinstance(item, dict) and item.get("role") in {"user", "assistant"} and item.get("content"):
            messages.append({"role": item["role"], "content": str(item["content"])[:260]})
    messages.append({"role": "user", "content": user_message[:500]})

    from app.services.cloud_ai_router import cloud_ai_router

    cloud_ai_router.sync_from_db_if_stale()
    # Use Tier 2 Groq fast model (openai/gpt-oss-20b) when Groq Cloud is active; keep local override only for Ollama-only mode
    preferred_model = str(sup_cfg.get("model_override") or billing_cfg.get("support_ai_model") or "qwen2.5:1.5b-instruct-q4_K_M").strip()
    model_override = preferred_model if (preferred_model and (cloud_ai_router.mode == "ollama_only" or not cloud_ai_router.has_keys)) else None

    try:
        res = await ai_engine.generate_chat(
            messages,
            model_override=model_override,
            max_tokens_override=120,
            temperature_override=0.4,
            tier="support",
        )
    except Exception as exc:
        logger.warning("Support AI inference error: %s", exc)
        res = None

    if res and res.ok and res.content.strip():
        return {"reply": res.content.strip(), "language": lang, "model_used": res.model_used, "latency_ms": res.latency_ms, "ok": True}
    if trained_text:
        return {"reply": f"ℹ️ {trained_text}\n\nNeed direct help? Tap 'Talk to Human Admin' (/human).", "language": lang, "model_used": "knowledge_fallback", "latency_ms": 0, "ok": False}
    return {"reply": fallback_answer, "language": lang, "model_used": "db_fallback", "latency_ms": 0, "ok": False}
