"""Comprehensive offline pytest tests for Part 1 (FK fix, broadcast fix, Urdu Nastaliq), Part 2 (WAHA WhatsApp & /link), and Part 3 (PKT awareness, smart upsell, city/mood memory)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

from sqlalchemy import select, text

from app.models.billing import CreditTransaction, UsageRecord
from app.models.support import SubscriptionOrder
from app.models.user import User
from app.services.ai_engine import InferenceResult, ai_engine
from app.services.character_service import get_character_by_slug
from app.services.conversation_service import get_or_register_telegram_user, handle_user_message
from app.services.language import detect_language, language_instruction
from app.services.memory_service import extract_and_store_memories, list_user_memories
from app.services.prompt_manager import build_character_prompt
from app.services.support_service import create_subscription_order, resolve_payment_proof_path, review_subscription_order
from app.services.usage_service import assign_plan, get_active_plan_for_user
from app.services.whatsapp_service import (
    _WA_RATE_BUCKETS,
    generate_account_link_code,
    get_or_register_whatsapp_user,
    handle_whatsapp_incoming,
)

_FAKE_PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00" + b"\x00" * 30


def _bootstrap_admin(client) -> dict[str, str]:
    boot = client.post(
        "/api/admin/auth/bootstrap",
        json={"username": "admin_wa", "email": "admin_wa@example.com", "password": "StrongPassword!123"},
    )
    assert boot.status_code == 200
    return {"X-CSRF-Token": boot.json()["csrf_token"]}


def test_telegram_approval_fk_safe_credit_transaction(db):
    """Approving a subscription via actor_admin_id='tg:999001' must not fail SQLite FK constraint."""
    db.execute(text("PRAGMA foreign_keys = ON"))
    user, _ = get_or_register_telegram_user(db, telegram_user_id=91001, chat_id=91001, first_name="Kamran", bot_key="support")
    order = create_subscription_order(
        db,
        user_id=user.id,
        bot_key="support",
        telegram_chat_id=91001,
        plan_code="premium",
        duration_days=30,
        payment_method="EasyPaisa",
        payment_reference="TRX-FK-999",
    )
    db.commit()

    reviewed = review_subscription_order(
        db,
        order.id,
        decision="approved",
        admin_note="Approved via Telegram button",
        actor_admin_id="tg:999001",
    )
    db.commit()

    assert reviewed.status == "approved"
    assert reviewed.reviewed_by == "tg:999001"

    tx = db.scalar(select(CreditTransaction).where(CreditTransaction.reference_id == f"order:{order.id}"))
    assert tx is not None
    assert tx.actor_admin_id is None
    assert "[approved by tg:999001]" in tx.reason


def test_language_nastaliq_and_three_script_detection():
    """Confirm Urdu Nastaliq instruction and accurate EN/Urdu/Roman Urdu detection."""
    assert "Nastaliq" in language_instruction("ur")
    assert "Roman Urdu" in language_instruction("roman_ur")
    assert "conversational English" in language_instruction("en")
    assert detect_language("How is your day going?") == "en"
    assert detect_language("آج موسم بہت اچھا ہے") == "ur"
    assert detect_language("kkrh jan msla kya ha") == "roman_ur"


def test_pkt_time_awareness_and_extended_memory_extraction(db):
    """Prompt includes PKT time-of-day vibe and memory extraction stores city & mood."""
    user, _ = get_or_register_telegram_user(db, telegram_user_id=91002, chat_id=91002, first_name="Adeel", bot_key="alina")
    alina = get_character_by_slug(db, "alina")
    assert alina is not None

    extract_and_store_memories(
        db,
        user=user,
        character_id=alina.id,
        user_text="I live in Lahore and I'm feeling happy today!",
        bot_key="alina",
    )
    db.commit()
    mems = list_user_memories(db, user_id=user.id, bot_key="alina")
    keys = {m.memory_key: m.memory_value for m in mems}
    assert keys.get("city") == "Lahore"
    assert keys.get("recent_mood") == "happy"

    prompt = build_character_prompt(
        character=alina,
        user=user,
        memories=mems,
        summary=None,
        recent_messages=[],
        user_message="Hey!",
        detected_language="en",
        bot_key="alina",
        channel="whatsapp",
    )
    assert "Local time vibe (PKT" in prompt.system_prompt
    assert "WhatsApp Texting Scene" in prompt.system_prompt


def test_smart_upsell_on_free_quota_exceeded(db):
    """Free users hitting daily limit get warm upsell pointing to /plans (Telegram) or plans (WhatsApp)."""
    user, _ = get_or_register_telegram_user(db, telegram_user_id=91003, chat_id=91003, first_name="Zoha", bot_key="alina")
    today = datetime.now(timezone.utc).date()
    db.add(UsageRecord(user_id=user.id, usage_date=today, messages_sent=25, messages_failed=0))
    db.commit()

    tg_res = asyncio.run(handle_user_message(db, user=user, text="Hi again", bot_key="alina", channel="telegram"))
    wa_res = asyncio.run(handle_user_message(db, user=user, text="Hi again", bot_key="alina", channel="whatsapp"))
    assert tg_res.error_code == "quota_exceeded" and "/plans" in tg_res.reply_text
    assert wa_res.error_code == "quota_exceeded" and "Reply plans" in wa_res.reply_text


def test_whatsapp_webhook_flows_and_account_link(db, monkeypatch):
    """Verify WAHA ignores groups/status, switches personas, lists plans, links Telegram VIP, and creates screenshot orders."""
    _WA_RATE_BUCKETS.clear()

    async def fake_chat(messages, **kwargs):
        return InferenceResult(ok=True, content="Main bilkul theek hoon, tum sunao!", model_used="mock-3b", latency_ms=10)

    monkeypatch.setattr(ai_engine, "generate_chat", fake_chat)

    fake_tg_bot = SimpleNamespace(send_message=AsyncMock(), send_photo=AsyncMock())
    app_state = SimpleNamespace(telegram_apps={"support": SimpleNamespace(bot=fake_tg_bot)})

    # 1) Ignore group chats, status broadcasts, and self-sent messages
    assert asyncio.run(handle_whatsapp_incoming(db, app_state, {"event": "message", "payload": {"from": "123@g.us", "body": "hi"}}, send_reply=False))["ignored"] == "group_or_status"
    assert asyncio.run(handle_whatsapp_incoming(db, app_state, {"event": "message", "payload": {"from": "status@broadcast", "body": "hi"}}, send_reply=False))["ignored"] == "group_or_status"
    assert asyncio.run(handle_whatsapp_incoming(db, app_state, {"event": "message", "payload": {"from": "923001234567@c.us", "fromMe": True, "body": "hi"}}, send_reply=False))["ignored"] == "from_me"

    phone = "923001234567@c.us"

    # 2) Menu
    menu = asyncio.run(handle_whatsapp_incoming(db, app_state, {"event": "message", "payload": {"from": phone, "body": "menu"}}, send_reply=False))
    assert menu["action"] == "menu" and "Chat with Alina" in menu["reply"] and "Chat with Ryan" in menu["reply"]

    # 3) Persona switches
    sw_r = asyncio.run(handle_whatsapp_incoming(db, app_state, {"event": "message", "payload": {"from": phone, "body": "ryan"}}, send_reply=False))
    assert sw_r["action"] == "switch_ryan" and "Ryan" in sw_r["reply"]
    sw_a = asyncio.run(handle_whatsapp_incoming(db, app_state, {"event": "message", "payload": {"from": phone, "body": "alina"}}, send_reply=False))
    assert sw_a["action"] == "switch_alina" and "Alina" in sw_a["reply"]

    # 4) Plans
    pl = asyncio.run(handle_whatsapp_incoming(db, app_state, {"event": "message", "payload": {"from": phone, "body": "plans"}}, send_reply=False))
    assert pl["action"] == "plans" and "EasyPaisa" in pl["reply"] and "JazzCash" in pl["reply"]

    # 5) Support AI routing
    sup = asyncio.run(handle_whatsapp_incoming(db, app_state, {"event": "message", "payload": {"from": phone, "body": "support easypaisa kaise bhejun?"}}, send_reply=False))
    assert sup["action"] == "support_ai" and sup["ok"] is True

    # 6) Companion AI chat
    chat = asyncio.run(handle_whatsapp_incoming(db, app_state, {"event": "message", "payload": {"from": phone, "body": "kasi ho alina"}}, send_reply=False))
    assert chat["action"] == "chat" and chat["detected_language"] == "roman_ur"

    # 7) Payment screenshot image -> auto pending order in SQLite
    shot = asyncio.run(
        handle_whatsapp_incoming(
            db,
            app_state,
            {"event": "message", "payload": {"from": phone, "hasMedia": True, "media_bytes": _FAKE_PNG, "caption": "JazzCash payment"}},
            send_reply=False,
        )
    )
    assert shot["action"] == "order_created" and "Receipt received! Verification takes 5-15 mins" in shot["reply"]
    order = db.get(SubscriptionOrder, shot["order_id"])
    assert order is not None and order.status == "pending"
    assert resolve_payment_proof_path(order.proof_image_path) is not None

    # 8) Account Linking: Telegram VIP user shares plan with WhatsApp
    tg_user, _ = get_or_register_telegram_user(db, telegram_user_id=91009, chat_id=91009, first_name="VIPOwner", bot_key="alina")
    assign_plan(db, user_id=tg_user.id, plan_code="premium", days=30)
    code, _ = generate_account_link_code(db, tg_user)
    db.commit()

    link_res = asyncio.run(
        handle_whatsapp_incoming(db, app_state, {"event": "message", "payload": {"from": phone, "body": f"link {code}"}}, send_reply=False)
    )
    assert link_res["ok"] is True and "Accounts linked" in link_res["reply"]
    wa_user = db.scalar(select(User).where(User.whatsapp_phone == phone))
    assert wa_user is not None and wa_user.id == tg_user.id
    plan, _ = get_active_plan_for_user(db, wa_user.id)
    assert plan.code == "premium"


def test_unified_broadcast_whatsapp_and_both_channels(client, db):
    """Unified broadcast endpoint accurately targets Telegram, WhatsApp, or Both."""
    headers = _bootstrap_admin(client)
    get_or_register_telegram_user(db, telegram_user_id=92001, chat_id=92001, first_name="TGUser", bot_key="alina")
    get_or_register_whatsapp_user(db, whatsapp_phone="923009998887@c.us", push_name="WAUser")
    db.commit()

    wa_dry = client.post(
        "/api/admin/telegram/broadcast",
        headers=headers,
        json={"channel": "whatsapp", "message": "WhatsApp promo!", "dry_run": True},
    )
    assert wa_dry.status_code == 200 and wa_dry.json()["recipients"] == 1

    both_dry = client.post(
        "/api/admin/telegram/broadcast",
        headers=headers,
        json={"channel": "both", "bot_key": "alina", "message": "Unified promo!", "dry_run": True},
    )
    assert both_dry.status_code == 200 and both_dry.json()["recipients"] == 2


def test_prompt_leak_cleaner_and_short_greeting_rag_skip():
    """Ensure leaked prompt instructions/prefixes are stripped and short greetings skip RAG."""
    from app.security.sanitize import sanitize_model_output
    from app.services.training_service import is_short_greeting

    leaked = (
        "Ryan: Yaar, main theek hoon. Tum sunao?\n"
        "RULES: Never break character.\n"
        "Reply in 1-2 sentences max, warm and human-like."
    )
    cleaned = sanitize_model_output(leaked)
    assert "Reply in 1-2 sentences" not in cleaned
    assert "warm and human-like" not in cleaned
    assert "RULES:" not in cleaned
    assert not cleaned.startswith("Ryan:")
    assert "Yaar, main theek hoon." in cleaned

    assert is_short_greeting("hi") is True
    assert is_short_greeting("hru jan kkrh") is True
    assert is_short_greeting("Salam!") is True
    assert is_short_greeting("Aaj office mein boss se bahut msla hua tha yaar") is False
    assert is_short_greeting("Can you explain EasyPaisa refund policy?") is False


def test_whatsapp_newsletter_and_lid_handling(db):
    """Ignore @newsletter channels and accept @lid privacy JIDs cleanly."""
    _WA_RATE_BUCKETS.clear()
    app_state = SimpleNamespace(telegram_apps={})
    res_news = asyncio.run(
        handle_whatsapp_incoming(
            db,
            app_state,
            {"event": "message", "payload": {"from": "120363999999@newsletter", "body": "update"}},
            send_reply=False,
        )
    )
    assert res_news["ignored"] == "group_or_status"

    res_lid = asyncio.run(
        handle_whatsapp_incoming(
            db,
            app_state,
            {"event": "message", "payload": {"from": "19485729104@lid", "body": "menu"}},
            send_reply=False,
        )
    )
    assert res_lid["ok"] is True and res_lid["action"] == "menu"


def test_whatsapp_instant_greeting_fastpath(db, monkeypatch):
    """Short greetings bypass Ollama and return instant natural gender/language-matched replies."""
    _WA_RATE_BUCKETS.clear()

    async def boom_chat(*args, **kwargs):
        raise AssertionError("Ollama must NOT be called for short greeting fast-path!")

    monkeypatch.setattr(ai_engine, "generate_chat", boom_chat)
    app_state = SimpleNamespace(telegram_apps={})

    res_salam = asyncio.run(
        handle_whatsapp_incoming(
            db,
            app_state,
            {"event": "message", "payload": {"from": "923001112233@c.us", "body": "Salam"}},
            send_reply=False,
        )
    )
    assert res_salam["ok"] is True
    assert res_salam["action"] == "chat"
    assert res_salam["fastpath"] is True
    assert "Walaikum Assalam" in res_salam["reply"]

    res_en = asyncio.run(
        handle_whatsapp_incoming(
            db,
            app_state,
            {"event": "message", "payload": {"from": "923001112233@c.us", "body": "hi"}},
            send_reply=False,
        )
    )
    assert res_en["ok"] is True and res_en["fastpath"] is True and res_en["detected_language"] == "en"
