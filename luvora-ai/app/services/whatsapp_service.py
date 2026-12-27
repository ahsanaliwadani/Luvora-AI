"""Self-hosted free WhatsApp channel powered by WAHA (NOWEB engine) with unified users, /link sync, AI replies, and payment proof orders."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import random
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.billing import Plan
from app.models.user import TelegramAccount, User, UserPreference, WhatsAppAccount
from app.security.sanitize import redact_secrets, strip_invisible_chars
from app.services.conversation_service import handle_user_message
from app.services.support_service import (
    build_support_ai_reply,
    create_subscription_order,
    list_payment_methods,
    notify_admin_telegram_order,
    save_payment_proof_bytes,
)
from app.services.usage_service import check_daily_quota, get_active_plan_for_user

logger = logging.getLogger(__name__)

# Persistent HTTP client pool to 127.0.0.1:3000 eliminates repeated TCP handshakes
_WAHA_HTTP_CLIENT: httpx.AsyncClient | None = None
_BG_TASKS: set[asyncio.Task[Any]] = set()


def _get_waha_client() -> httpx.AsyncClient:
    global _WAHA_HTTP_CLIENT
    if _WAHA_HTTP_CLIENT is None or _WAHA_HTTP_CLIENT.is_closed:
        _WAHA_HTTP_CLIENT = httpx.AsyncClient(
            timeout=httpx.Timeout(12.0, connect=3.0),
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
        )
    return _WAHA_HTTP_CLIENT


def _spawn_bg(coro: Any) -> None:
    task = asyncio.create_task(coro)
    _BG_TASKS.add(task)
    task.add_done_callback(_BG_TASKS.discard)


# Anti-ban sliding window rate limiters (default: max 12 replies/min per user, 30 replies/min global)
_WA_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)
_WA_GLOBAL_RATE_BUCKET: deque[float] = deque()

_LINK_CODE_PREF_KEY = "wa_link_code"
_WA_BOT_PREF_KEY = "wa_active_bot"
_TRX_RE = re.compile(r"\b(?:trx|tid|ref|txid|transaction)\s*[:#-]?\s*([A-Za-z0-9_-]{5,32})\b", re.IGNORECASE)


def _normalize_wa_phone(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return ""
    if "@" in val:
        local, domain = val.split("@", 1)
        digits = re.sub(r"[^0-9]", "", local)
        return f"{digits}@{domain.lower()}" if digits else ""
    digits = re.sub(r"[^0-9]", "", val)
    return f"{digits}@c.us" if digits else ""


def _wa_rate_allowed(phone: str, limit_per_min: int, global_limit_per_min: int = 30) -> bool:
    """Enforce both per-user (default 12/min) and global (default 30/min) anti-ban outgoing limits."""
    now = time.monotonic()
    cutoff = now - 60.0

    # Global outgoing limit check
    while _WA_GLOBAL_RATE_BUCKET and _WA_GLOBAL_RATE_BUCKET[0] < cutoff:
        _WA_GLOBAL_RATE_BUCKET.popleft()
    if len(_WA_GLOBAL_RATE_BUCKET) >= max(1, global_limit_per_min):
        return False

    # Per-user limit check
    bucket = _WA_RATE_BUCKETS[phone]
    while bucket and bucket[0] < cutoff:
        bucket.popleft()
    if len(bucket) >= max(1, limit_per_min):
        return False

    bucket.append(now)
    _WA_GLOBAL_RATE_BUCKET.append(now)
    return True


def compute_typing_delay_seconds(text: str) -> float:
    """Natural human typing delay clamped to 1.5s–3.0s, proportional to reply length with slight jitter."""
    length = len((text or "").strip())
    # Map 0..180 chars smoothly onto 1.5s..2.85s + tiny human jitter
    base = 1.5 + min(1.35, (length / 180.0) * 1.35)
    jitter = random.uniform(-0.12, 0.15)
    return round(max(1.5, min(3.0, base + jitter)), 2)


async def send_humanized_wa_reply(chat_id: str, text: str) -> bool:
    """Show typing indicator for 1.5s–3.0s (proportional to length), stopTyping, then send the message."""
    delay = compute_typing_delay_seconds(text)
    await waha_set_typing(chat_id, True)
    try:
        await asyncio.sleep(delay)
    finally:
        await waha_set_typing(chat_id, False)
    return await waha_send_text(chat_id, text)


def _waha_headers() -> dict[str, str]:
    settings = get_settings()
    headers = {"Accept": "application/json"}
    if settings.waha_api_key.strip():
        headers["X-Api-Key"] = settings.waha_api_key.strip()
    return headers


def _is_safe_waha_media_url(url: str) -> bool:
    """Strict SSRF guard: media URLs must match the configured WAHA host (or localhost WAHA port)."""
    settings = get_settings()
    if not url:
        return False
    parsed = urlparse(url)
    base_parsed = urlparse(settings.waha_base_url or "http://127.0.0.1:3000")
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    allowed_hosts = {(base_parsed.hostname or "").lower(), "127.0.0.1", "localhost"}
    allowed_port = base_parsed.port or (443 if base_parsed.scheme == "https" else 80)
    target_port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return parsed.hostname.lower() in allowed_hosts and target_port == allowed_port


async def waha_send_text(chat_id: str, text: str) -> bool:
    settings = get_settings()
    if not settings.waha_base_url:
        return False
    payload = {
        "session": settings.waha_session or "default",
        "chatId": chat_id,
        "text": (text or "")[:4000],
    }
    try:
        client = _get_waha_client()
        resp = await client.post(
            f"{settings.waha_base_url}/api/sendText",
            headers=_waha_headers(),
            json=payload,
        )
        if resp.status_code not in {200, 201}:
            logger.warning(
                "WAHA sendText rejected HTTP %s for %s: %s",
                resp.status_code,
                chat_id[-12:],
                redact_secrets((resp.text or "")[:200]),
            )
            return False
        return True
    except Exception as exc:
        logger.warning("WAHA sendText failed for %s: %s", chat_id[-12:], redact_secrets(str(exc)))
        return False


async def waha_send_image(chat_id: str, image_path: Path, caption: str = "") -> bool:
    settings = get_settings()
    if not settings.waha_base_url or not image_path.is_file():
        return False
    ext = image_path.suffix.lower()
    mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
    try:
        raw_bytes = image_path.read_bytes()
        if not raw_bytes or len(raw_bytes) > 6 * 1024 * 1024:
            return False
        payload = {
            "session": settings.waha_session or "default",
            "chatId": chat_id,
            "imageBase64": base64.b64encode(raw_bytes).decode("ascii"),
            "mimetype": mime,
            "caption": (caption or "")[:1000],
        }
        client = _get_waha_client()
        resp = await client.post(
            f"{settings.waha_base_url}/api/sendImage",
            headers=_waha_headers(),
            json=payload,
            timeout=20.0,
        )
        if resp.status_code not in {200, 201}:
            logger.warning(
                "WAHA sendImage rejected HTTP %s for %s: %s",
                resp.status_code,
                chat_id[-12:],
                redact_secrets((resp.text or "")[:200]),
            )
            return False
        return True
    except Exception as exc:
        logger.warning("WAHA sendImage failed for %s: %s", chat_id[-12:], redact_secrets(str(exc)))
        return False


async def waha_set_typing(chat_id: str, active: bool) -> None:
    settings = get_settings()
    if not settings.waha_base_url:
        return
    endpoint = "startTyping" if active else "stopTyping"
    try:
        client = _get_waha_client()
        await client.post(
            f"{settings.waha_base_url}/api/{endpoint}",
            headers=_waha_headers(),
            json={"session": settings.waha_session or "default", "chatId": chat_id},
            timeout=4.0,
        )
    except Exception:
        pass


async def waha_get_session_status() -> dict[str, Any]:
    settings = get_settings()
    session_name = settings.waha_session or "default"
    if not settings.waha_base_url:
        return {"reachable": False, "status": "NOT_CONFIGURED", "session": session_name}
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(
                f"{settings.waha_base_url}/api/sessions/{session_name}",
                headers=_waha_headers(),
            )
            if resp.status_code == 404:
                return {"reachable": True, "status": "STOPPED", "session": session_name, "enabled": bool(settings.whatsapp_enabled)}
            if resp.status_code != 200:
                return {"reachable": False, "status": f"HTTP_{resp.status_code}", "session": session_name, "enabled": bool(settings.whatsapp_enabled)}
            data = resp.json() if resp.content else {}
            me = data.get("me") if isinstance(data.get("me"), dict) else {}
            return {
                "reachable": True,
                "status": str(data.get("status") or "UNKNOWN"),
                "session": session_name,
                "engine": str((data.get("engine") or {}).get("engine") if isinstance(data.get("engine"), dict) else "NOWEB"),
                "me_id": str(me.get("id") or ""),
                "me_name": str(me.get("pushName") or ""),
                "enabled": bool(settings.whatsapp_enabled),
            }
    except Exception as exc:
        return {
            "reachable": False,
            "status": "OFFLINE",
            "session": session_name,
            "enabled": bool(settings.whatsapp_enabled),
            "error": redact_secrets(str(exc))[:140],
        }


async def waha_get_qr_image() -> tuple[bytes | None, str]:
    settings = get_settings()
    session_name = settings.waha_session or "default"
    if not settings.waha_base_url:
        return None, ""
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(
                f"{settings.waha_base_url}/api/{session_name}/auth/qr",
                headers={**_waha_headers(), "Accept": "image/png"},
            )
            if resp.status_code == 200 and resp.content:
                ctype = resp.headers.get("content-type", "image/png")
                return resp.content, ctype
            return None, ""
    except Exception:
        return None, ""


async def waha_restart_session() -> dict[str, Any]:
    settings = get_settings()
    session_name = settings.waha_session or "default"
    if not settings.waha_base_url:
        return {"ok": False, "error": "WAHA_BASE_URL not configured."}
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(
                f"{settings.waha_base_url}/api/sessions/{session_name}/restart",
                headers=_waha_headers(),
            )
            if resp.status_code == 404:
                resp = await client.post(
                    f"{settings.waha_base_url}/api/sessions/start",
                    headers=_waha_headers(),
                    json={"name": session_name},
                )
            ok = resp.status_code in {200, 201}
            return {"ok": ok, "status_code": resp.status_code, "session": session_name}
    except Exception as exc:
        return {"ok": False, "error": redact_secrets(str(exc))[:180]}


async def _download_waha_media(media_url: str) -> tuple[bytes, str]:
    if not _is_safe_waha_media_url(media_url):
        raise ValueError("Refused untrusted media URL outside local WAHA host.")
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(media_url, headers=_waha_headers())
        resp.raise_for_status()
        content = resp.content
        if len(content) > 5 * 1024 * 1024:
            raise ValueError("Screenshot must be 5 MB or smaller.")
        ctype = (resp.headers.get("content-type") or "").lower()
        ext = ".png" if "png" in ctype else (".webp" if "webp" in ctype else ".jpg")
        return content, ext


def get_or_register_whatsapp_user(
    db: Session,
    *,
    whatsapp_phone: str,
    push_name: str = "",
) -> tuple[User, bool]:
    """Find or create a unified User tied to a WhatsApp JID (e.g., 923001234567@c.us)."""
    norm_phone = _normalize_wa_phone(whatsapp_phone)
    if not norm_phone:
        raise ValueError("Invalid WhatsApp phone identifier.")

    user = db.scalar(select(User).where(User.whatsapp_phone == norm_phone))
    now = datetime.now(timezone.utc)
    if user:
        user.last_active_at = now
        if push_name and (not user.display_name or user.display_name.startswith("WhatsApp ")):
            user.display_name = strip_invisible_chars(push_name).strip()[:100]
        if user.whatsapp_account is None:
            wa_hash = hashlib.sha256(norm_phone.encode("utf-8")).hexdigest()
            existing_wa = db.scalar(select(WhatsAppAccount).where(WhatsAppAccount.wa_id_hash == wa_hash))
            if not existing_wa:
                db.add(WhatsAppAccount(user_id=user.id, wa_id_hash=wa_hash, active=True))
        db.flush()
        return user, False

    digits = norm_phone.split("@", 1)[0]
    display = strip_invisible_chars(push_name).strip()[:100] or f"WhatsApp {digits[-4:]}"
    user = User(
        display_name=display,
        whatsapp_phone=norm_phone,
        preferred_language="auto",
        response_mode="normal",
        status="active",
        privacy_accepted_at=now,
        last_active_at=now,
    )
    db.add(user)
    db.flush()

    wa_hash = hashlib.sha256(norm_phone.encode("utf-8")).hexdigest()
    db.add(WhatsAppAccount(user_id=user.id, wa_id_hash=wa_hash, active=True))
    db.flush()
    return user, True


def _get_pref(db: Session, user_id: str, key: str, default: str = "") -> str:
    row = db.scalar(
        select(UserPreference).where(
            UserPreference.user_id == user_id,
            UserPreference.character_id.is_(None),
            UserPreference.pref_key == key,
        )
    )
    return row.pref_value if row and row.pref_value else default


def _set_pref(db: Session, user_id: str, key: str, value: str) -> None:
    row = db.scalar(
        select(UserPreference).where(
            UserPreference.user_id == user_id,
            UserPreference.character_id.is_(None),
            UserPreference.pref_key == key,
        )
    )
    if not row:
        row = UserPreference(user_id=user_id, character_id=None, pref_key=key, pref_value=value)
        db.add(row)
    else:
        row.pref_value = value
    db.flush()


def generate_account_link_code(db: Session, user: User) -> tuple[str, datetime]:
    """Generate a 15-minute one-time code for linking Telegram <-> WhatsApp accounts."""
    code = f"LUV-{secrets.token_hex(2).upper()}"
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=15)
    _set_pref(db, user.id, _LINK_CODE_PREF_KEY, f"{code}|{expires_at.isoformat()}")
    return code, expires_at


def link_whatsapp_with_code(db: Session, *, whatsapp_phone: str, raw_code: str) -> tuple[bool, str]:
    """Link a WhatsApp JID to the Telegram User that generated `raw_code` so they share one VIP subscription."""
    norm_phone = _normalize_wa_phone(whatsapp_phone)
    clean_code = (raw_code or "").strip().upper()
    if not clean_code:
        return False, "Please provide a link code from Telegram (/link)."

    now = datetime.now(timezone.utc)
    prefs = list(db.scalars(select(UserPreference).where(UserPreference.pref_key == _LINK_CODE_PREF_KEY)).all())
    matched_pref: UserPreference | None = None
    for p in prefs:
        parts = (p.pref_value or "").split("|", 1)
        if len(parts) != 2 or parts[0].strip().upper() != clean_code:
            continue
        try:
            exp = datetime.fromisoformat(parts[1])
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if exp > now:
            matched_pref = p
            break

    if not matched_pref:
        return False, "That link code is invalid or expired. Send /link in Telegram to generate a fresh code."

    target_user = db.get(User, matched_pref.user_id)
    if not target_user:
        return False, "Target account could not be found."

    # Release whatsapp_phone if previously attached to a standalone WhatsApp-only user
    old_wa_user = db.scalar(select(User).where(User.whatsapp_phone == norm_phone))
    if old_wa_user and old_wa_user.id != target_user.id:
        old_wa_user.whatsapp_phone = None
        if old_wa_user.whatsapp_account:
            db.delete(old_wa_user.whatsapp_account)
        db.flush()

    target_user.whatsapp_phone = norm_phone
    wa_hash = hashlib.sha256(norm_phone.encode("utf-8")).hexdigest()
    existing_wa = db.scalar(select(WhatsAppAccount).where(WhatsAppAccount.wa_id_hash == wa_hash))
    if existing_wa:
        existing_wa.user_id = target_user.id
        existing_wa.active = True
    else:
        db.add(WhatsAppAccount(user_id=target_user.id, wa_id_hash=wa_hash, active=True))

    db.delete(matched_pref)
    db.flush()
    plan, _ = get_active_plan_for_user(db, target_user.id)
    return True, (
        f"✅ Accounts linked! Your WhatsApp is now synced with your Telegram account (*{target_user.display_name}*).\n"
        f"Active Plan: *{plan.name}* · Credits: *{target_user.credit_balance}*"
    )


def format_whatsapp_menu(active_bot: str = "alina") -> str:
    label = "Alina 💕" if active_bot == "alina" else "Ryan 😎"
    return (
        f"✨ *Luvora AI — WhatsApp Menu*\n"
        f"Active Companion: *{label}*\n\n"
        "1. Chat with Alina (*alina*)\n"
        "2. Chat with Ryan (*ryan*)\n"
        "3. View VIP Plans (*plans*)\n"
        "4. My Status (*status*)\n"
        "5. Support (*support <question>*)\n\n"
        "💡 Tip: Already on Telegram? Send `/link` there and reply `link LUV-XXXX` here to share one VIP subscription!"
    )


def format_whatsapp_plans_text(db: Session) -> str:
    plans = list(db.scalars(select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.price_usd_cents.asc())).all())
    lines = ["💎 *Luvora AI VIP Plans*\n"]
    for p in plans:
        if p.code in {"admin", "unlimited"}:
            continue
        pkr = int(getattr(p, "price_pkr", 0) or 0)
        usd = p.price_usd_cents / 100
        if pkr == 0 and usd == 0:
            price = "Free"
        elif pkr > 0:
            price = f"Rs {pkr} (${usd:.2f}) / {getattr(p, 'duration_days', 30)}d"
        else:
            price = f"${usd:.2f} / {getattr(p, 'duration_days', 30)}d"
        lines.append(f"• *{p.name}*: {price} — {p.daily_message_limit} msgs/day")

    methods = list_payment_methods(db, active_only=True)
    if methods:
        lines.append("\n💳 *Payment Methods*")
        for m in methods:
            acct = f"`{m['account_number']}`" if m.get("account_number") else ""
            lines.append(f"• *{m['name']}* ({m.get('currency', '')}): {acct} — {m.get('account_title', '')}")

    lines.append(
        "\n📸 *How to Upgrade:*\n"
        "Send your fee using any method above, then simply *send the payment screenshot image* (or reply `TRX <id>`) right here!"
    )
    return "\n".join(lines)


async def handle_whatsapp_incoming(
    db: Session,
    app_state: Any,
    payload: dict[str, Any],
    *,
    send_reply: bool = True,
    engine_client: Any = None,
) -> dict[str, Any]:
    """Process a WAHA webhook event (`message`) end-to-end safely."""
    event = str(payload.get("event") or "message").lower()
    if event != "message":
        return {"ok": True, "ignored": f"event:{event}"}

    msg = payload.get("payload") if isinstance(payload.get("payload"), dict) else payload
    if not isinstance(msg, dict):
        return {"ok": True, "ignored": "invalid_payload"}

    if bool(msg.get("fromMe")) or (isinstance(msg.get("key"), dict) and bool(msg["key"].get("fromMe"))):
        return {"ok": True, "ignored": "from_me"}

    msg_type = str(msg.get("type") or "").strip().lower()
    if msg_type in {"call", "call_log", "protocol", "reaction", "revoked", "gp2", "notification_template"} or msg.get("call"):
        return {"ok": True, "ignored": f"non_chat_type:{msg_type or 'call'}"}

    raw_from = str(msg.get("from") or "").strip().lower()
    if (
        not raw_from
        or raw_from.endswith("@g.us")
        or raw_from.endswith("@newsletter")
        or raw_from.endswith("@broadcast")
        or raw_from == "status@broadcast"
    ):
        return {"ok": True, "ignored": "group_or_status"}

    norm_phone = _normalize_wa_phone(raw_from)
    if not norm_phone:
        return {"ok": True, "ignored": "invalid_phone"}

    settings = get_settings()
    global_limit = int(getattr(settings, "waha_global_rate_limit_per_minute", 30) or 30)
    if not _wa_rate_allowed(norm_phone, settings.waha_rate_limit_per_user_per_minute, global_limit):
        return {"ok": True, "ignored": "rate_limited"}

    raw_text = strip_invisible_chars(str(msg.get("body") or msg.get("caption") or msg.get("text") or "")).strip()
    has_media = bool(msg.get("hasMedia"))
    media_obj = msg.get("media") if isinstance(msg.get("media"), dict) else {}
    media_url = str(media_obj.get("url") or "").strip()
    push_name = str(((msg.get("_data") or {}).get("notifyName") if isinstance(msg.get("_data"), dict) else "") or "")

    user, _ = get_or_register_whatsapp_user(db, whatsapp_phone=norm_phone, push_name=push_name)
    active_bot = _get_pref(db, user.id, _WA_BOT_PREF_KEY, "alina")
    if active_bot not in {"alina", "ryan"}:
        active_bot = "alina"

    last_sent = {"ok": False}

    async def _reply(text: str, *, humanized: bool = False) -> str:
        if send_reply:
            if humanized:
                last_sent["ok"] = await send_humanized_wa_reply(norm_phone, text)
            else:
                last_sent["ok"] = await waha_send_text(norm_phone, text)
            if not last_sent["ok"]:
                logger.warning("Failed to deliver WhatsApp reply to %s (len=%d)", norm_phone[-12:], len(text or ""))
        return text

    # 1) Payment Screenshot Image Upload -> auto pending order + Telegram Admin alert
    if has_media and (media_url or isinstance(msg.get("media_bytes"), (bytes, bytearray))):
        try:
            if isinstance(msg.get("media_bytes"), (bytes, bytearray)):
                raw_bytes = bytes(msg["media_bytes"])
                ext = ".png" if raw_bytes.startswith(b"\x89PNG") else ".jpg"
            else:
                raw_bytes, ext = await _download_waha_media(media_url)
            saved_filename = save_payment_proof_bytes(raw_bytes, extension=ext)
        except Exception as exc:
            err_txt = await _reply(f"⚠️ Couldn't accept that image ({exc}). Please send a clear JPG/PNG payment screenshot under 5 MB.")
            return {"ok": False, "action": "proof_rejected", "reply": err_txt}

        ref = raw_text[:120] if raw_text else "WHATSAPP_SCREENSHOT"
        order = create_subscription_order(
            db,
            user_id=user.id,
            bot_key="whatsapp",
            telegram_chat_id=user.telegram_account.chat_id if user.telegram_account else None,
            plan_code="premium",
            duration_days=30,
            payment_method="WhatsApp Screenshot",
            payment_reference=ref,
            proof_image_path=saved_filename,
        )
        db.commit()
        await notify_admin_telegram_order(app_state, db, order=order, user=user)
        reply_txt = await _reply(
            f"✅ Receipt received! Verification takes 5-15 mins.\nOrder Ref: *#{order.id[:8]}*"
        )
        return {"ok": True, "action": "order_created", "order_id": order.id, "reply": reply_txt}

    low = raw_text.lower().strip()
    if not low:
        return {"ok": True, "ignored": "empty_text"}

    # 2) Menu / Help
    if low in {"menu", "/menu", "help", "/help", "start", "/start"}:
        return {"ok": True, "action": "menu", "reply": await _reply(format_whatsapp_menu(active_bot))}

    # 3) Instant persona switching
    if low in {"1", "alina", "/alina"}:
        _set_pref(db, user.id, _WA_BOT_PREF_KEY, "alina")
        db.commit()
        return {
            "ok": True,
            "action": "switch_alina",
            "reply": await _reply("Hey! Main Alina hoon 😊 Kaise ho yaar? Batao aaj kya scene chal raha hai — English, Urdu ya Roman Urdu kisi mein bhi baat karo!"),
        }
    if low in {"2", "ryan", "/ryan"}:
        _set_pref(db, user.id, _WA_BOT_PREF_KEY, "ryan")
        db.commit()
        return {
            "ok": True,
            "action": "switch_ryan",
            "reply": await _reply("Hey! Main Ryan hoon 😊 Kaisi ho? Chalo batao aaj kya scene hai — English, Urdu ya Roman Urdu mein aram se baat karo!"),
        }

    # 4) Plans & Payment details
    if low in {"3", "plans", "/plans", "vip", "subscribe", "/subscribe"}:
        return {"ok": True, "action": "plans", "reply": await _reply(format_whatsapp_plans_text(db))}

    # 5) Status check
    if low in {"4", "status", "/status", "my status"}:
        allowed, used, limit, plan = check_daily_quota(db, user.id)
        tg_linked = "Yes ✅" if user.telegram_account else "No (send /link in Telegram)"
        txt = (
            f"📊 *Your Luvora AI Status*\n"
            f"• Plan: *{plan.name}*\n"
            f"• Messages Today: *{used}/{limit}* {'(active)' if allowed else '(limit reached)'}\n"
            f"• Credits: *{user.credit_balance}*\n"
            f"• Companion: *{active_bot.title()}*\n"
            f"• Telegram Linked: *{tg_linked}*"
        )
        return {"ok": True, "action": "status", "reply": await _reply(txt)}

    # 6) Support prompt or AI Helpdesk
    if low == "5" or low in {"support", "/support"}:
        return {
            "ok": True,
            "action": "support_help",
            "reply": await _reply(
                "🛠 *Luvora AI Support*\nAsk any question by replying:\n`support <your question>`\nExample: `support easypaisa payment kaise karni ha?`"
            ),
        }
    if low.startswith("support ") or low.startswith("/support "):
        question = raw_text.split(" ", 1)[1].strip()
        sup_res = await build_support_ai_reply(db, user_message=question, record_hits=True)
        return {"ok": True, "action": "support_ai", "reply": await _reply(sup_res["reply"])}

    # 7) Account linking (`link LUV-XXXX`)
    if low.startswith("link ") or low.startswith("/link "):
        code_arg = raw_text.split(" ", 1)[1].strip()
        ok_link, link_msg = link_whatsapp_with_code(db, whatsapp_phone=norm_phone, raw_code=code_arg)
        db.commit()
        return {"ok": ok_link, "action": "account_link", "reply": await _reply(link_msg)}

    # 7b) 18+ Age Verification & Mature Romance vibe (strictly non-explicit)
    if low in {"ageverify", "/ageverify"} or low.startswith("ageverify ") or low.startswith("/ageverify "):
        from app.services.age_verification import get_age_verification_status, verify_user_dob

        parts = raw_text.split(None, 1)
        if len(parts) < 2:
            st = get_age_verification_status(db, user.id)
            if st["verified"]:
                msg = f"✅ Already 18+ verified! Send `/vibe mature` anytime (bold & flirty, non-explicit)."
            elif st["under_18_blocked"]:
                msg = "🔒 18+ Mature Romance mode is restricted on this account (marked under 18)."
            else:
                msg = (
                    "🔞 *18+ Age Verification*\n"
                    "Send your Date of Birth like:\n"
                    "`/ageverify 15-08-2002`\n\n"
                    "_Mature Romance is bold & flirty — strictly non-explicit (no nudity/NSFW)._"
                )
            return {"ok": True, "action": "age_verify_prompt", "reply": await _reply(msg)}
        res = verify_user_dob(db, user.id, parts[1].strip(), source="whatsapp_dob")
        db.commit()
        prefix = "✅ " if res.get("verified") else "🔒 "
        return {"ok": bool(res.get("ok")), "action": "age_verify", "reply": await _reply(prefix + str(res.get("message") or ""))}

    if low.startswith("vibe ") or low.startswith("/vibe "):
        from app.services.age_verification import get_age_verification_status
        from app.services.conversation_service import get_active_character_for_user, get_or_create_conversation
        from app.services.relationship_service import VALID_DYNAMIC_MODES

        mode_arg = raw_text.split(None, 1)[1].strip().lower()
        if mode_arg not in VALID_DYNAMIC_MODES:
            return {
                "ok": True,
                "action": "vibe_help",
                "reply": await _reply("Vibes: `/vibe romantic`, `/vibe playful`, `/vibe deep`, `/vibe friendly`, `/vibe mature` (18+ verified, non-explicit)."),
            }
        if mode_arg == "mature":
            st = get_age_verification_status(db, user.id)
            if not st["verified"]:
                msg = (
                    "🔒 18+ Mature Romance is restricted on this account."
                    if st["under_18_blocked"]
                    else "🔞 Verify your age first to unlock Mature Romance (18+):\n`/ageverify 15-08-2002`"
                )
                return {"ok": True, "action": "vibe_age_locked", "reply": await _reply(msg)}
        user.default_relationship_mode = mode_arg
        char = get_active_character_for_user(db, user, bot_key=active_bot)
        if char:
            conv = get_or_create_conversation(db, user_id=user.id, character_id=char.id, channel="whatsapp", bot_key=active_bot, default_dynamic=mode_arg)
            conv.dynamic_mode = mode_arg
        db.commit()
        lbl = "Mature Romance (18+)" if mode_arg == "mature" else mode_arg.title()
        return {"ok": True, "action": "vibe_updated", "reply": await _reply(f"✅ Vibe updated to *{lbl}*!")}

    # 8) Text TRX / TID order submission
    trx_match = _TRX_RE.search(raw_text)
    if trx_match:
        ref_id = trx_match.group(1)
        order = create_subscription_order(
            db,
            user_id=user.id,
            bot_key="whatsapp",
            telegram_chat_id=user.telegram_account.chat_id if user.telegram_account else None,
            plan_code="premium",
            duration_days=30,
            payment_method="WhatsApp TRX",
            payment_reference=ref_id,
        )
        db.commit()
        await notify_admin_telegram_order(app_state, db, order=order, user=user)
        return {
            "ok": True,
            "action": "order_created",
            "order_id": order.id,
            "reply": await _reply(f"✅ Receipt received! Verification takes 5-15 mins.\nOrder Ref: *#{order.id[:8]}* (TRX: `{ref_id}`)"),
        }

    # 9) Instant photo reply (`/photo` or natural-language pic request — strictly SFW & safety-gated)
    from app.security.sanitize import detect_unsafe_request
    from app.services.age_verification import is_age_verified
    from app.services.media_gallery import is_photo_request, pick_random_media

    if (
        (low in {"/photo", "photo", "pic", "selfie"} or is_photo_request(raw_text))
        and not detect_unsafe_request(raw_text)
        and user.status not in {"blocked", "suspended", "deleted"}
    ):
        allowed_q, used_q, limit_q, _ = check_daily_quota(db, user.id)
        if allowed_q:
            picked = pick_random_media(
                db,
                bot_key=active_bot,
                media_type="photo",
                allow_mature=is_age_verified(db, user.id),
                user_id=user.id,
                hint_text=raw_text,
            )
            if picked:
                item, img_path = picked
                caption = str(item.get("caption") or "").strip() or "Yeh lo ek fresh pic 😊"
                sent_ok = False
                if send_reply:
                    sent_ok = await waha_send_image(norm_phone, img_path, caption=caption)
                    if not sent_ok:
                        await waha_send_text(norm_phone, caption)
                last_sent["ok"] = sent_ok
                return {
                    "ok": True,
                    "action": "send_photo",
                    "bot_key": active_bot,
                    "filename": img_path.name,
                    "sent": sent_ok,
                    "reply": caption,
                }
        else:
            return {
                "ok": True,
                "action": "quota_exceeded",
                "reply": await _reply(f"Aaj ki daily limit ({used_q}/{limit_q}) puri ho gayi hai. Midnight UTC par reset hogi!"),
            }

    # 10) Instant greeting fast-path (<20ms, zero Ollama wait)
    from app.services.conversation_service import (
        build_instant_greeting_reply,
        get_active_character_for_user,
        get_or_create_conversation,
    )
    from app.services.language import detect_language
    from app.services.prompt_manager import estimate_tokens
    from app.services.training_service import is_short_greeting
    from app.services.usage_service import record_usage
    from app.models.conversation import Message

    if engine_client is None and is_short_greeting(raw_text) and user.status not in {"blocked", "suspended", "deleted"}:
        detected_lang = detect_language(raw_text, preferred=user.preferred_language)
        instant_text = build_instant_greeting_reply(
            bot_key=active_bot,
            character_name=active_bot.title(),
            gender="female" if active_bot == "alina" else "male",
            detected_language=detected_lang,
            text=raw_text,
        )
        character = get_active_character_for_user(db, user, bot_key=active_bot)
        if character:
            conv = get_or_create_conversation(db, user_id=user.id, character_id=character.id, channel="whatsapp", bot_key=active_bot)
            conv.detected_language = detected_lang
            conv.updated_at = datetime.now(timezone.utc)
            db.add(Message(conversation_id=conv.id, user_id=user.id, character_id=character.id, bot_key=active_bot, role="user", content=raw_text, language=detected_lang, token_estimate=estimate_tokens(raw_text)))
            db.add(Message(conversation_id=conv.id, user_id=user.id, character_id=character.id, bot_key=active_bot, role="assistant", content=instant_text, language=detected_lang, model_name="instant-fastpath", latency_ms=1, token_estimate=estimate_tokens(instant_text)))
            conv.message_count += 2
            record_usage(db, user_id=user.id, succeeded=True, latency_ms=1, tokens_estimated=estimate_tokens(raw_text) + estimate_tokens(instant_text))
            db.commit()
        reply_out = await _reply(instant_text, humanized=True)
        return {
            "ok": True,
            "action": "chat",
            "bot_key": active_bot,
            "detected_language": detected_lang,
            "fastpath": True,
            "sent": last_sent["ok"],
            "reply": reply_out,
        }

    # 10) Natural AI companion chat with humanized typing delay (startTyping -> 1.5s–3.0s -> stopTyping -> send)
    turn = await handle_user_message(
        db,
        user=user,
        text=raw_text,
        bot_key=active_bot,
        engine_client=engine_client,
        channel="whatsapp",
    )
    db.commit()

    reply_out = await _reply(turn.reply_text, humanized=True)
    logger.info(
        "WhatsApp chat handled from=%s bot=%s ok=%s lang=%s send_reply=%s sent=%s",
        norm_phone[-12:],
        active_bot,
        turn.ok,
        turn.detected_language,
        send_reply,
        last_sent["ok"],
    )
    return {
        "ok": turn.ok,
        "action": "chat",
        "bot_key": active_bot,
        "detected_language": turn.detected_language,
        "sent": last_sent["ok"],
        "reply": reply_out,
    }
