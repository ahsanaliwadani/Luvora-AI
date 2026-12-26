"""Comprehensive offline pytest suite covering Pillar 2 (Support AI, Proofs, Coupons, Scheduler) & Pillar 3 (Admin Analytics, Grant Plan, Broadcast Segments, KB)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.config import get_settings
from app.models.billing import Plan, Subscription
from app.models.support import PromoCode, SubscriptionOrder
from app.services.ai_engine import InferenceResult, ai_engine
from app.services.conversation_service import get_or_register_telegram_user
from app.services.scheduler_service import process_subscription_lifecycle_once
from app.services.support_service import (
    build_support_ai_reply,
    create_subscription_order,
    evaluate_discount_coupon,
    resolve_payment_proof_path,
    save_billing_config,
    save_payment_proof_bytes,
)
from app.services.usage_service import check_daily_quota, extend_or_grant_plan, get_active_plan_for_user
from app.telegram.handlers.support_bot import _handle_admin_order_callback


def _bootstrap_admin(client) -> dict[str, str]:
    boot = client.post(
        "/api/admin/auth/bootstrap",
        json={"username": "admin_p23", "email": "admin_p23@example.com", "password": "StrongPassword!123"},
    )
    assert boot.status_code == 200
    return {"X-CSRF-Token": boot.json()["csrf_token"]}


# Minimal valid 1x1 JPEG magic header + padding (>32 bytes)
_FAKE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + b"\x11" * 40
# Minimal valid PNG header + padding (>32 bytes)
_FAKE_PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00" + b"\x00" * 30


def test_support_ai_trilingual_script_matching_and_grounding(db, monkeypatch):
    """Support Bot AI must ground prompts in live DB plans/methods and enforce EN/Urdu/Roman Urdu scripts."""
    captured_prompts: list[str] = []

    async def fake_generate_chat(messages, **kwargs):
        captured_prompts.append(messages[0]["content"])
        assert kwargs.get("model_override") == "qwen2.5:1.5b-instruct-q4_K_M"
        user_msg = messages[-1]["content"]
        if "ایزی" in user_msg:
            return InferenceResult(ok=True, content="جی بالکل، ایزی پیسہ سے پیمنٹ کر کے اسکرین شاٹ بھیجیں۔", model_used="fake-1.5b", latency_ms=12)
        if "price" in user_msg.lower() or "kya" in user_msg.lower():
            if "kya" in user_msg.lower():
                return InferenceResult(ok=True, content="Premium plan Rs 999 mein available ha, EasyPaisa se pay kar sakte hain.", model_used="fake-1.5b", latency_ms=11)
            return InferenceResult(ok=True, content="Our Premium plan is available via EasyPaisa, JazzCash, SadaPay, or Bank transfer.", model_used="fake-1.5b", latency_ms=10)
        return InferenceResult(ok=True, content="Happy to help!", model_used="fake-1.5b", latency_ms=9)

    monkeypatch.setattr(ai_engine, "generate_chat", fake_generate_chat)

    en_res = asyncio.run(build_support_ai_reply(db, user_message="What is the price of VIP?", record_hits=False))
    ur_res = asyncio.run(build_support_ai_reply(db, user_message="ایزی پیسہ سے پیمنٹ کیسے کروں؟", record_hits=False))
    ru_res = asyncio.run(build_support_ai_reply(db, user_message="bhai premium ka kya rate ha easypaisa se?", record_hits=False))

    assert en_res["language"] == "en" and en_res["ok"] is True
    assert ur_res["language"] == "ur" and ur_res["ok"] is True
    assert ru_res["language"] == "roman_ur" and ru_res["ok"] is True

    assert "STRICT LANGUAGE: Reply 100% in clear, friendly casual English." in captured_prompts[0]
    assert "STRICT LANGUAGE: Reply 100% in natural everyday Pakistani Urdu script" in captured_prompts[1]
    assert "STRICT LANGUAGE: Reply 100% in natural Pakistani Roman Urdu." in captured_prompts[2]
    assert "SadaPay" in captured_prompts[0] and "EasyPaisa" in captured_prompts[0]


def test_payment_proof_validation_private_storage_and_auth_gate(client, db):
    """Proofs must validate magic bytes, live outside public /uploads, block traversal, and require admin auth."""
    # Reject invalid / fake non-image bytes
    with pytest.raises(ValueError):
        save_payment_proof_bytes(b"not an image at all" * 5, extension=".jpg")

    # Reject oversized payload (>5MB)
    with pytest.raises(ValueError):
        save_payment_proof_bytes(_FAKE_JPEG + b"\x00" * (5 * 1024 * 1024 + 10), extension=".jpg")

    saved_name = save_payment_proof_bytes(_FAKE_PNG, extension=".png")
    assert saved_name.startswith("proof_") and saved_name.endswith(".png")

    resolved = resolve_payment_proof_path(saved_name)
    assert resolved is not None and resolved.is_file()

    # Must NOT sit under public upload_dir
    public_uploads = get_settings().upload_dir
    assert str(public_uploads) not in str(resolved)
    assert client.get(f"/uploads/proofs/{saved_name}").status_code == 404

    # Path traversal blocked
    assert resolve_payment_proof_path(f"../{saved_name}") is None
    assert resolve_payment_proof_path("../../etc/passwd") is None

    # Create order with screenshot
    user, _ = get_or_register_telegram_user(db, telegram_user_id=82001, first_name="Bilal", bot_key="support")
    order = create_subscription_order(
        db,
        user_id=user.id,
        bot_key="support",
        telegram_chat_id=82001,
        plan_code="premium",
        duration_days=30,
        payment_method="EasyPaisa",
        payment_reference="TRX-PROOF-01",
        proof_image_path=saved_name,
    )
    db.commit()

    # Unauthenticated request rejected
    unauth = client.get(f"/api/admin/billing/orders/{order.id}/proof")
    assert unauth.status_code == 401

    # Authenticated admin can view screenshot
    _bootstrap_admin(client)
    authed = client.get(f"/api/admin/billing/orders/{order.id}/proof")
    assert authed.status_code == 200
    assert authed.headers["content-type"] == "image/png"
    assert authed.content == _FAKE_PNG


def test_coupon_percent_flat_pkr_expiry_and_limit(db):
    """Coupons support percent and flat_pkr discounts and enforce expiration & max_uses."""
    now = datetime.now(timezone.utc)
    db.add_all(
        [
            PromoCode(
                code="SAVE20",
                reward_type="percent",
                discount_type="percent",
                discount_value=20,
                max_uses=1,
                used_count=0,
                expires_at=now + timedelta(days=5),
                is_active=True,
            ),
            PromoCode(
                code="FLAT250",
                reward_type="flat_pkr",
                discount_type="flat_pkr",
                discount_value=250,
                max_uses=5,
                used_count=0,
                is_active=True,
            ),
            PromoCode(
                code="OLD50",
                reward_type="percent",
                discount_type="percent",
                discount_value=50,
                max_uses=5,
                used_count=0,
                expires_at=now - timedelta(hours=1),
                is_active=True,
            ),
        ]
    )
    db.flush()

    pct = evaluate_discount_coupon(db, raw_code="save20", plan_price_pkr=1000, plan_price_usd_cents=1000)
    assert pct["final_pkr"] == 800 and pct["final_usd_cents"] == 800 and pct["discount_label"] == "20% OFF"

    flat = evaluate_discount_coupon(db, raw_code="FLAT250", plan_price_pkr=1000, plan_price_usd_cents=1000)
    assert flat["final_pkr"] == 750 and flat["final_usd_cents"] == 750 and flat["discount_label"] == "Rs 250 OFF"

    with pytest.raises(ValueError, match="expired"):
        evaluate_discount_coupon(db, raw_code="OLD50", plan_price_pkr=1000, plan_price_usd_cents=1000)

    # Consuming max_uses=1 coupon on order creation prevents reuse
    user, _ = get_or_register_telegram_user(db, telegram_user_id=82002, first_name="Hina", bot_key="support")
    order = create_subscription_order(
        db,
        user_id=user.id,
        plan_code="premium",
        payment_method="JazzCash",
        payment_reference="TRX-COUPON-1",
        coupon_code="SAVE20",
    )
    assert order.coupon_code == "SAVE20"
    assert order.discount_applied == "20% OFF"
    with pytest.raises(ValueError, match="limit"):
        evaluate_discount_coupon(db, raw_code="SAVE20", plan_price_pkr=1000, plan_price_usd_cents=1000)


def test_telegram_admin_callback_authorization_and_approval(db, monkeypatch):
    """Inline Approve/Reject callback must reject non-admins and activate VIP for real admins."""
    save_billing_config(db, {"admin_telegram_ids": "999001"})
    user, _ = get_or_register_telegram_user(db, telegram_user_id=82003, first_name="Usman", bot_key="support")
    order = create_subscription_order(
        db,
        user_id=user.id,
        bot_key="support",
        telegram_chat_id=82003,
        plan_code="premium",
        duration_days=30,
        payment_method="SadaPay",
        payment_reference="TRX-ADM-CB",
    )
    db.commit()

    import app.telegram.handlers.support_bot as sup_mod

    # Ensure callback handler shares the test DB session
    from contextlib import contextmanager

    @contextmanager
    def _fake_session_scope():
        yield db

    monkeypatch.setattr(sup_mod, "session_scope", _fake_session_scope)

    fake_bot = SimpleNamespace(send_message=AsyncMock())
    fake_app = SimpleNamespace(bot=fake_bot)
    ctx = SimpleNamespace(application=fake_app)

    # 1) Non-admin Telegram user MUST be blocked
    bad_query = SimpleNamespace(
        data=f"adm:app:{order.id}",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
        edit_message_caption=AsyncMock(),
        message=SimpleNamespace(text="Order card", caption=None),
    )
    bad_update = SimpleNamespace(callback_query=bad_query, effective_user=SimpleNamespace(id=123456))
    asyncio.run(_handle_admin_order_callback(bad_update, ctx, f"adm:app:{order.id}"))
    db.refresh(order)
    assert order.status == "pending"
    assert "Unauthorized" in bad_query.answer.call_args.args[0]

    # 2) Configured Admin Telegram user succeeds & activates plan
    good_query = SimpleNamespace(
        data=f"adm:app:{order.id}",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
        edit_message_caption=AsyncMock(),
        message=SimpleNamespace(text="Order card", caption=None),
    )
    good_update = SimpleNamespace(callback_query=good_query, effective_user=SimpleNamespace(id=999001))
    asyncio.run(_handle_admin_order_callback(good_update, ctx, f"adm:app:{order.id}"))
    db.refresh(order)
    assert order.status == "approved"
    plan, sub = get_active_plan_for_user(db, user.id)
    assert plan.code == "premium" and sub is not None
    assert fake_bot.send_message.await_count >= 1


def test_bonus_messages_quota_and_expiry_scheduler(db):
    """Manual bonus messages expand daily quota; scheduler sends 24h warning once and auto-downgrades expired subs."""
    user_soon, _ = get_or_register_telegram_user(db, telegram_user_id=82004, first_name="Sara", bot_key="alina")
    user_exp, _ = get_or_register_telegram_user(db, telegram_user_id=82005, first_name="Omar", bot_key="ryan")

    now = datetime.now(timezone.utc)
    sub_soon = extend_or_grant_plan(db, user_id=user_soon.id, plan_code="premium", extend_days=1, bonus_messages=50)
    sub_soon.expires_at = now + timedelta(hours=12)

    sub_exp = extend_or_grant_plan(db, user_id=user_exp.id, plan_code="premium", extend_days=1, bonus_messages=0)
    sub_exp.expires_at = now - timedelta(minutes=10)
    db.flush()

    allowed, _sent, daily_limit, _plan = check_daily_quota(db, user_soon.id)
    assert allowed is True and daily_limit >= 50

    sent_msgs: list[tuple[int, str]] = []

    async def fake_send(chat_id, text):
        sent_msgs.append((chat_id, text))

    fake_state = SimpleNamespace(telegram_apps={"support": SimpleNamespace(bot=SimpleNamespace(send_message=fake_send))})

    pass1 = asyncio.run(process_subscription_lifecycle_once(fake_state, db, now=now))
    assert pass1["reminders_sent"] == 1
    assert pass1["downgraded"] == 1

    db.refresh(sub_soon)
    db.refresh(sub_exp)
    assert sub_soon.reminder_24h_sent_at is not None
    assert sub_exp.status == "expired"

    # Second run is idempotent — no duplicate reminder
    pass2 = asyncio.run(process_subscription_lifecycle_once(fake_state, db, now=now))
    assert pass2["reminders_sent"] == 0
    assert pass2["downgraded"] == 0


def test_admin_pillar3_analytics_grant_broadcast_and_kb(client, db, monkeypatch):
    """Verify analytics timeseries, grant-plan, segmented broadcast dry-run + URL validation, and Support KB endpoints."""
    headers = _bootstrap_admin(client)

    u_free, _ = get_or_register_telegram_user(db, telegram_user_id=83001, chat_id=83001, first_name="FreeUser", bot_key="alina")
    u_vip, _ = get_or_register_telegram_user(db, telegram_user_id=83002, chat_id=83002, first_name="VipUser", bot_key="alina")
    u_exp, _ = get_or_register_telegram_user(db, telegram_user_id=83003, chat_id=83003, first_name="ExpUser", bot_key="ryan")
    db.commit()

    # Grant VIP plan + bonus messages via API
    gr = client.post(
        f"/api/admin/users/{u_vip.id}/grant-plan",
        headers=headers,
        json={"plan_code": "premium", "extend_days": 30, "bonus_messages": 25},
    )
    assert gr.status_code == 200 and gr.json()["bonus_messages"] == 25

    # Mark u_exp with an expired subscription
    prem = db.query(Plan).filter_by(code="premium").first()
    assert prem is not None
    db.add(
        Subscription(
            user_id=u_exp.id,
            plan_id=prem.id,
            status="expired",
            expires_at=datetime.now(timezone.utc) - timedelta(days=2),
        )
    )
    # Add approved order today for revenue chart check
    db.add(
        SubscriptionOrder(
            user_id=u_vip.id,
            bot_key="support",
            plan_code="premium",
            duration_days=30,
            payment_method="EasyPaisa",
            payment_reference="TRX-REV-1",
            amount_pkr=999,
            amount_usd_cents=350,
            status="approved",
            reviewed_at=datetime.now(timezone.utc),
        )
    )
    db.commit()

    # Overview & timeseries (7d / 30d)
    ov = client.get("/api/admin/overview")
    assert ov.status_code == 200
    assert ov.json()["active_vip_count"] >= 1
    assert ov.json()["today_revenue_pkr"] == 999

    ts7 = client.get("/api/admin/analytics/timeseries?days=7")
    assert ts7.status_code == 200 and len(ts7.json()["labels"]) == 7
    assert sum(ts7.json()["revenue_pkr"]) == 999

    ts30 = client.get("/api/admin/analytics/timeseries?days=30")
    assert ts30.status_code == 200 and len(ts30.json()["labels"]) == 30

    # Users segment filtering
    assert len(client.get("/api/admin/users?segment=vip").json()["items"]) == 1
    assert len(client.get("/api/admin/users?segment=expired").json()["items"]) == 1

    # Broadcast segment dry-run & unsafe URL rejection
    bad_url = client.post(
        "/api/admin/telegram/broadcast",
        headers=headers,
        json={"message": "Promo test", "dry_run": True, "image_url": "http://127.0.0.1/secret.png"},
    )
    assert bad_url.status_code == 400

    bad_scheme = client.post(
        "/api/admin/telegram/broadcast",
        headers=headers,
        json={"message": "Promo test", "dry_run": True, "cta_text": "Open", "cta_url": "javascript:alert(1)"},
    )
    assert bad_scheme.status_code == 400

    dry_vip = client.post(
        "/api/admin/telegram/broadcast",
        headers=headers,
        json={"message": "Hello VIP!", "bot_key": "alina", "segment": "active_vip", "dry_run": True},
    )
    assert dry_vip.status_code == 200 and dry_vip.json()["recipients"] == 1

    dry_exp = client.post(
        "/api/admin/telegram/broadcast",
        headers=headers,
        json={"message": "Come back!", "bot_key": "ryan", "segment": "expired_vip", "dry_run": True},
    )
    assert dry_exp.status_code == 200 and dry_exp.json()["recipients"] == 1

    # Billing config saves admin_telegram_ids & support_ai_model
    bcfg = client.patch(
        "/api/admin/billing/config",
        headers=headers,
        json={"admin_telegram_ids": "555111, 555222", "support_ai_model": "qwen2.5:1.5b-instruct-q4_K_M"},
    )
    assert bcfg.status_code == 200
    assert bcfg.json()["admin_telegram_ids"] == "555111, 555222"

    # Support Bot Knowledge Base & Test Reply
    kb_upd = client.patch(
        "/api/admin/support/knowledge",
        headers=headers,
        json={"knowledge_text": "Refund policy: contact /human within 24 hours.", "persona_note": "Warm & concise."},
    )
    assert kb_upd.status_code == 200
    assert "Refund policy" in client.get("/api/admin/support/knowledge").json()["knowledge_text"]

    async def fake_test_chat(messages, **kwargs):
        return InferenceResult(ok=True, content="Contact /human within 24 hours for help.", model_used="fake-1.5b", latency_ms=8)

    monkeypatch.setattr(ai_engine, "generate_chat", fake_test_chat)
    tr = client.post("/api/admin/support/test-reply", headers=headers, json={"message": "What is your refund policy?"})
    assert tr.status_code == 200 and tr.json()["ok"] is True
