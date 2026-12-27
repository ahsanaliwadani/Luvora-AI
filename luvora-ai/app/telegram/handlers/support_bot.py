"""Dedicated AI-Powered Subscription & Support Telegram Bot handlers (/start, /plans, /redeem, /ticket, /human, /status, Photo Proofs & Admin Approvals)."""

from __future__ import annotations

import html
import logging
from typing import Any

from sqlalchemy import select
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes

from app.config import get_settings
from app.database import session_scope
from app.models.billing import Plan
from app.models.support import SubscriptionOrder, SupportTicket
from app.models.user import User
from app.security.sanitize import strip_invisible_chars
from app.services.bot_registry import get_bot_runtime_config
from app.services.conversation_service import get_or_register_telegram_user
from app.services.support_service import (
    build_support_ai_reply,
    create_subscription_order,
    create_support_ticket,
    evaluate_discount_coupon,
    get_admin_telegram_ids,
    get_billing_config,
    get_payment_method,
    list_payment_methods,
    notify_admin_telegram_escalation,
    notify_admin_telegram_order,
    notify_telegram_user_all_bots,
    redeem_promo_code,
    review_subscription_order,
    save_payment_proof_bytes,
)
from app.services.usage_service import check_daily_quota, get_active_plan_for_user

logger = logging.getLogger(__name__)


def _format_plan_price(plan: Plan) -> str:
    pkr = int(getattr(plan, "price_pkr", 0) or 0)
    usd = int(plan.price_usd_cents or 0)
    if pkr <= 0 and usd <= 0:
        return "Free"
    parts = []
    if pkr > 0:
        parts.append(f"Rs {pkr:,}")
    if usd > 0:
        parts.append(f"${usd / 100:.2f}")
    return " / ".join(parts)


def support_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            ["💎 Plans & Upgrade", "💳 Pay & Activate"],
            ["🎟️ Redeem Promo", "🧑‍💼 Talk to Human Admin"],
            ["📋 My Status", "💕 Companions"],
        ],
        resize_keyboard=True,
        input_field_placeholder="Ask any question (EN / اردو / Roman Urdu)...",
    )


def support_home_inline_keyboard(
    plans: list[Plan],
    *,
    allow_orders: bool = True,
    allow_promo: bool = True,
    allow_tickets: bool = True,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if allow_orders:
        for plan in plans:
            if plan.code in {"admin", "free"} or not plan.is_active:
                continue
            price_txt = _format_plan_price(plan)
            days = int(getattr(plan, "duration_days", 30) or 30)
            rows.append([InlineKeyboardButton(f"💎 {plan.name} · {days}d ({price_txt})", callback_data=f"sup:buy:{plan.code}")])
    row2: list[InlineKeyboardButton] = []
    if allow_promo:
        row2.append(InlineKeyboardButton("🎟️ Redeem Promo", callback_data="sup:redeem_prompt"))
    if allow_tickets:
        row2.append(InlineKeyboardButton("🧑‍💼 Talk to Human Admin", callback_data="sup:human_prompt"))
    if row2:
        rows.append(row2)
    rows.append(
        [
            InlineKeyboardButton("📋 Account & Orders", callback_data="sup:status"),
            InlineKeyboardButton("💕 Meet Alina & Ryan", callback_data="sup:companions"),
        ]
    )
    return InlineKeyboardMarkup(rows)


def _cancel_keyboard(back_cb: str = "sup:home") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("❌ Cancel", callback_data="sup:cancel"), InlineKeyboardButton("🏠 Main Menu", callback_data=back_cb)]]
    )


def _payment_methods_keyboard(plan_code: str, methods: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    """Exact signature preserved for automated tests and inline payment selection."""
    rows: list[list[InlineKeyboardButton]] = []
    for m in methods:
        curr = f" ({m['currency']})" if m.get("currency") else ""
        rows.append([InlineKeyboardButton(f"💳 {m['name']}{curr}", callback_data=f"sup:paym:{plan_code}:{m['id']}")])
    rows.append([InlineKeyboardButton("« Back to Plans", callback_data="sup:plans"), InlineKeyboardButton("🏠 Main Menu", callback_data="sup:home")])
    return InlineKeyboardMarkup(rows)


def _format_plans_text(plans: list[Plan], active_plan: Plan, sub_expiry: str, billing_cfg: dict, methods: list[dict[str, Any]]) -> str:
    lines = [
        "💎 Luvora AI Plans & Subscriptions",
        f"Active Plan: {active_plan.name} ({sub_expiry})\n",
    ]
    for p in plans:
        if p.code in {"admin", "unlimited"} or not p.is_active:
            continue
        price = _format_plan_price(p)
        badge = " ✓ Current" if p.code == active_plan.code else ""
        days = int(getattr(p, "duration_days", 30) or 30)
        perks = str(getattr(p, "perks_text", "") or "").strip()
        lines.append(
            f"• {p.name}{badge} — {price}"
            + (f" ({days}d)" if p.code != "free" else "")
            + f"\n  {p.daily_message_limit} msgs/day · {p.memory_item_limit} memories"
            + (f" · {perks}" if perks else (" · Premium Companions Included" if p.allow_premium_characters else ""))
        )

    if methods:
        lines.append("\n💳 Available Payment Methods:")
        for m in methods:
            acct = f" → {m['account_number']}" if m.get("account_number") else ""
            lines.append(f"• {m['name']} ({m.get('currency', '')}){acct}")

    pay_note = str(billing_cfg.get("payment_instructions") or "").strip()
    if pay_note:
        lines.append(f"\nℹ️ {pay_note}")
    lines.append("\n📸 Tip: After paying, send your payment screenshot or TRX ID directly here!")
    return "\n".join(lines)


def _build_home_payload(db, user) -> tuple[str, InlineKeyboardMarkup]:
    settings = get_settings()
    bot_cfg = get_bot_runtime_config(db, "support")
    billing_cfg = get_billing_config(db)
    plans = list(db.scalars(select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.price_usd_cents.asc())).all())
    _, used_today, daily_limit, plan = check_daily_quota(db, user.id)

    custom_welcome = str(bot_cfg.get("welcome_message") or "").strip()
    intro = custom_welcome or str(billing_cfg.get("support_welcome") or "Welcome to Luvora AI Subscription & Support Desk!")
    alina_u = f"@{settings.alina_bot_username.lstrip('@')}" if settings.alina_bot_username else "Alina"
    ryan_u = f"@{settings.ryan_bot_username.lstrip('@')}" if settings.ryan_bot_username else "Ryan"

    text = (
        f"✨ {intro}\n\n"
        f"👤 Account: {user.display_name}\n"
        f"💎 Plan: {plan.name} · Today: {used_today}/{daily_limit} msgs\n"
        f"🪙 Credits: {user.credit_balance}\n"
        f"💕 Companions: {alina_u} & {ryan_u}\n\n"
        "Ask me anything in English, اردو, or Roman Urdu — or choose an action below:"
    )
    markup = support_home_inline_keyboard(
        plans,
        allow_orders=billing_cfg["allow_order_submissions"],
        allow_promo=billing_cfg["allow_promo_redemption"],
        allow_tickets=billing_cfg["allow_support_tickets"],
    )
    return text, markup


def _build_status_text(db, user) -> str:
    _, used_today, daily_limit, plan = check_daily_quota(db, user.id)
    _, sub = get_active_plan_for_user(db, user.id)
    expiry = sub.expires_at.strftime("%Y-%m-%d %H:%M UTC") if sub and sub.expires_at else "No expiry"
    orders = list(
        db.scalars(select(SubscriptionOrder).where(SubscriptionOrder.user_id == user.id).order_by(SubscriptionOrder.created_at.desc()).limit(3)).all()
    )
    tickets = list(
        db.scalars(select(SupportTicket).where(SupportTicket.user_id == user.id).order_by(SupportTicket.created_at.desc()).limit(3)).all()
    )

    lines = [
        "📋 My Subscription & Support Overview\n",
        f"• Plan: {plan.name} ({expiry})",
        f"• Today's Usage: {used_today} / {daily_limit} messages",
        f"• Credit Balance: {user.credit_balance}",
    ]
    if orders:
        lines.append("\n🧾 Recent Payment Orders:")
        for o in orders:
            proof_tag = " [Proof Attached]" if getattr(o, "proof_image_path", "") else ""
            lines.append(f"• #{o.id[:8]} · {o.plan_code.title()} ({o.payment_method}) — {o.status.upper()}{proof_tag}")
    if tickets:
        lines.append("\n🎫 Recent Support Tickets:")
        for t in tickets:
            reply_part = f"\n  ↪ Admin: {t.admin_reply[:120]}" if t.admin_reply else ""
            lines.append(f"• #{t.id[:8]} [{t.status.upper()}]: {t.message[:70]}{reply_part}")
    if not orders and not tickets:
        lines.append("\nNo payment orders or support tickets yet.")
    return "\n".join(lines)


def _format_payment_instruction_html(plan: Plan | None, plan_code: str, method: dict[str, Any], coupon_info: dict[str, Any] | None = None) -> str:
    if coupon_info:
        price_parts = []
        if coupon_info["final_pkr"] > 0:
            price_parts.append(f"Rs {coupon_info['final_pkr']:,}")
        if coupon_info["final_usd_cents"] > 0:
            price_parts.append(f"${coupon_info['final_usd_cents'] / 100:.2f}")
        price_txt = (" / ".join(price_parts) if price_parts else "Free") + f" ({coupon_info['discount_label']} via {coupon_info['code']})"
    else:
        price_txt = _format_plan_price(plan) if plan else plan_code.title()

    lines = [
        f"💳 <b>Pay via {html.escape(method['name'])}</b> ({html.escape(str(method.get('currency') or ''))})",
        f"📦 Plan: <b>{html.escape(plan.name if plan else plan_code.title())}</b> — <b>{html.escape(price_txt)}</b>\n",
    ]
    if method.get("account_title"):
        lines.append(f"• Account Title: <b>{html.escape(method['account_title'])}</b>")
    if method.get("account_number"):
        acct = html.escape(str(method["account_number"]))
        lines.append(f"• Account / ID (tap to copy): <code>{acct}</code>")
    if method.get("instructions"):
        lines.append(f"\n📌 <b>Instructions:</b>\n{html.escape(method['instructions'])}")
    lines.append(
        "\n👇 <b>Next Step:</b> Send your <b>Payment Screenshot (photo)</b> (you can add TRX ID in the caption) "
        "OR reply with your <b>Transaction ID (TRX / Reference)</b>.\n"
        "<i>Verification is usually completed in 5–15 mins.</i>"
    )
    return "\n".join(lines)


async def cmd_support_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    context.user_data.pop("sup_state", None)
    with session_scope() as db:
        user, _ = get_or_register_telegram_user(
            db,
            telegram_user_id=update.effective_user.id,
            chat_id=update.effective_chat.id if update.effective_chat else None,
            username=update.effective_user.username,
            first_name=update.effective_user.first_name or "",
            last_name=update.effective_user.last_name or "",
            language_code=update.effective_user.language_code,
            is_bot=bool(update.effective_user.is_bot),
            bot_key="support",
        )
        text, markup = _build_home_payload(db, user)

    await update.effective_message.reply_text("Luvora AI Support Desk Ready 👇", reply_markup=support_reply_keyboard())
    await update.effective_message.reply_text(text, reply_markup=markup)


async def cmd_support_plans(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    with session_scope() as db:
        user, _ = get_or_register_telegram_user(
            db,
            telegram_user_id=update.effective_user.id,
            chat_id=update.effective_chat.id if update.effective_chat else None,
            username=update.effective_user.username,
            first_name=update.effective_user.first_name or "",
            bot_key="support",
        )
        billing_cfg = get_billing_config(db)
        plans = list(db.scalars(select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.price_usd_cents.asc())).all())
        methods = list_payment_methods(db, active_only=True)
        plan, sub = get_active_plan_for_user(db, user.id)
        expiry = sub.expires_at.strftime("%Y-%m-%d UTC") if sub and sub.expires_at else "Active"
        text = _format_plans_text(plans, plan, expiry, billing_cfg, methods)
        markup = support_home_inline_keyboard(
            plans,
            allow_orders=billing_cfg["allow_order_submissions"],
            allow_promo=billing_cfg["allow_promo_redemption"],
            allow_tickets=billing_cfg["allow_support_tickets"],
        )

    await update.effective_message.reply_text(text, reply_markup=markup)


async def cmd_support_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    with session_scope() as db:
        user, _ = get_or_register_telegram_user(
            db,
            telegram_user_id=update.effective_user.id,
            chat_id=update.effective_chat.id if update.effective_chat else None,
            username=update.effective_user.username,
            first_name=update.effective_user.first_name or "",
            bot_key="support",
        )
        text = _build_status_text(db, user)
    await update.effective_message.reply_text(
        text,
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("💎 View Plans", callback_data="sup:plans"), InlineKeyboardButton("🏠 Main Menu", callback_data="sup:home")]]),
    )


async def cmd_support_redeem(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    arg_code = " ".join(context.args or []).strip()
    if not arg_code:
        context.user_data["sup_state"] = "awaiting_promo"
        await update.effective_message.reply_text(
            "🎟️ Send your Promo / Voucher code now (e.g. LUVORA30):",
            reply_markup=_cancel_keyboard(),
        )
        return
    with session_scope() as db:
        user, _ = get_or_register_telegram_user(
            db,
            telegram_user_id=update.effective_user.id,
            chat_id=update.effective_chat.id if update.effective_chat else None,
            username=update.effective_user.username,
            first_name=update.effective_user.first_name or "",
            bot_key="support",
        )
        try:
            res = redeem_promo_code(db, user_id=user.id, raw_code=arg_code)
            await update.effective_message.reply_text(f"✅ {res['summary']}", reply_markup=support_reply_keyboard())
        except ValueError as exc:
            await update.effective_message.reply_text(f"⚠️ {exc}", reply_markup=support_reply_keyboard())


async def cmd_support_ticket(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    arg_msg = " ".join(context.args or []).strip()
    if not arg_msg:
        context.user_data["sup_state"] = "awaiting_ticket"
        await update.effective_message.reply_text(
            "🧑‍💼 Write your message for our Human Admin in one message — we'll escalate it straight to them and reply here:",
            reply_markup=_cancel_keyboard(),
        )
        return
    await _submit_human_ticket(update, context, message_text=arg_msg, subject="Human Admin Request (/human)")


async def cmd_support_human(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Direct human admin escalation (/human)."""
    await cmd_support_ticket(update, context)


async def _submit_human_ticket(update: Update, context: ContextTypes.DEFAULT_TYPE, *, message_text: str, subject: str) -> None:
    chat_id = update.effective_chat.id if update.effective_chat else None
    hist_lines = [
        f"{h.get('role')}: {str(h.get('content') or '')[:120]}"
        for h in list(context.user_data.get("sup_history") or [])[-4:]
        if isinstance(h, dict)
    ]
    recent_ctx = "\n".join(hist_lines)
    ticket_id = ""
    notified_admins = 0
    with session_scope() as db:
        user, _ = get_or_register_telegram_user(
            db,
            telegram_user_id=update.effective_user.id,
            chat_id=chat_id,
            username=update.effective_user.username,
            first_name=update.effective_user.first_name or "",
            bot_key="support",
        )
        try:
            ticket = create_support_ticket(
                db,
                user_id=user.id,
                bot_key="support",
                telegram_chat_id=chat_id,
                subject=subject,
                message=message_text,
            )
            ticket_id = ticket.id
            app_state = type("S", (), {"telegram_apps": {"support": context.application}})()
            notified_admins = await notify_admin_telegram_escalation(
                app_state, db, ticket=ticket, user=user, recent_context=recent_ctx
            )
        except ValueError as exc:
            await update.effective_message.reply_text(f"⚠️ {exc}", reply_markup=support_reply_keyboard())
            return

    extra = " Our admin has been notified instantly!" if notified_admins else " You will receive our reply directly in this chat."
    await update.effective_message.reply_text(
        f"✅ Ticket #{ticket_id[:8]} sent to Human Admin!{extra}",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📋 View My Tickets", callback_data="sup:status"), InlineKeyboardButton("🏠 Main Menu", callback_data="sup:home")]]),
    )


def _companions_payload() -> tuple[str, InlineKeyboardMarkup]:
    settings = get_settings()
    alina_u = settings.alina_bot_username.strip().lstrip("@")
    ryan_u = settings.ryan_bot_username.strip().lstrip("@")
    alina_lbl = f"@{alina_u}" if alina_u else "Alina"
    ryan_lbl = f"@{ryan_u}" if ryan_u else "Ryan"
    text = (
        "💕 Meet Our Luvora AI Companions\n\n"
        f"• Alina ({alina_lbl}) — Cheerful, affectionate, romantic girlfriend vibe\n"
        f"• Ryan ({ryan_lbl}) — Confident, witty, protective boyfriend vibe\n\n"
        "Both remember your personal chats privately and talk naturally in English, اردو, and Roman Urdu!"
    )
    rows: list[list[InlineKeyboardButton]] = []
    link_row: list[InlineKeyboardButton] = []
    if alina_u:
        link_row.append(InlineKeyboardButton("💬 Chat with Alina", url=f"https://t.me/{alina_u}"))
    if ryan_u:
        link_row.append(InlineKeyboardButton("💬 Chat with Ryan", url=f"https://t.me/{ryan_u}"))
    if link_row:
        rows.append(link_row)
    rows.append([InlineKeyboardButton("🏠 Main Menu", callback_data="sup:home")])
    return text, InlineKeyboardMarkup(rows)


async def _show_payment_method_picker(query_or_msg, db, *, plan_code: str, edit: bool) -> None:
    plans = list(db.scalars(select(Plan).where(Plan.is_active.is_(True), Plan.code == plan_code)).all())
    plan = plans[0] if plans else None
    methods = list_payment_methods(db, active_only=True)
    price_txt = _format_plan_price(plan) if plan else plan_code.title()
    if not methods:
        text = (
            f"💳 Activate {plan.name if plan else plan_code.title()} ({price_txt})\n\n"
            "Send your Payment Screenshot or Transaction ID / Reference below:"
        )
        markup = _cancel_keyboard("sup:plans")
    else:
        text = (
            f"💳 Activate {plan.name if plan else plan_code.title()} ({price_txt})\n\n"
            "Select your preferred payment method below to view copyable account details:"
        )
        markup = _payment_methods_keyboard(plan_code, methods)
    if edit:
        await query_or_msg.edit_message_text(text, reply_markup=markup)
    else:
        await query_or_msg.reply_text(text, reply_markup=markup)


async def _handle_admin_order_callback(update: Update, context: ContextTypes.DEFAULT_TYPE, data: str) -> None:
    """Secure inline [Approve & Activate] / [Reject] callback strictly gated to configured admin Telegram IDs."""
    query = update.callback_query
    if not query or not update.effective_user:
        return

    parts = data.split(":", 2)
    action = parts[1] if len(parts) > 1 else ""
    order_id = parts[2] if len(parts) > 2 else ""
    decision = "approved" if action == "app" else "rejected"

    with session_scope() as db:
        admin_ids = get_admin_telegram_ids(db)
        if update.effective_user.id not in admin_ids:
            try:
                await query.answer("⛔ Unauthorized: Admin Telegram ID required.", show_alert=True)
            except Exception:
                pass
            return

        try:
            order = review_subscription_order(
                db,
                order_id,
                decision=decision,
                admin_note="Approved via Telegram Admin button" if decision == "approved" else "Rejected via Telegram Admin button",
                actor_admin_id=f"tg:{update.effective_user.id}",
            )
        except ValueError as exc:
            try:
                await query.answer(str(exc)[:180], show_alert=True)
            except Exception:
                pass
            return

        notify_msg = (
            f"🎉 Subscription Activated!\nYour {order.plan_code.title()} plan is now active for {order.duration_days} day(s).\nThank you for upgrading with Luvora AI!"
            if order.status == "approved"
            else f"⚠️ Payment request #{order.id[:8]} could not be verified.\nPlease re-check your TRX/screenshot or use /human for help."
        )
        # Send receipt via available bot apps (support + companion bots if attached)
        app_state = type("S", (), {"telegram_apps": {"support": context.application}})()
        await notify_telegram_user_all_bots(
            app_state,
            db,
            user_id=order.user_id,
            fallback_chat_id=order.telegram_chat_id,
            text=notify_msg,
        )

    status_badge = "✅ APPROVED & ACTIVATED" if decision == "approved" else "❌ REJECTED"
    try:
        if query.message and query.message.caption is not None:
            await query.edit_message_caption(caption=f"{query.message.caption}\n\n{status_badge} by admin {update.effective_user.id}")
        else:
            prev = query.message.text if query.message else ""
            await query.edit_message_text(text=f"{prev}\n\n{status_badge} by admin {update.effective_user.id}")
    except Exception:
        pass
    try:
        await query.answer(f"Order #{order_id[:8]} {decision}!")
    except Exception:
        pass


async def handle_support_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not update.effective_user:
        return
    data = query.data or ""

    if data.startswith("adm:app:") or data.startswith("adm:rej:"):
        await _handle_admin_order_callback(update, context, data)
        return

    try:
        await query.answer()
    except Exception:
        pass

    if data == "sup:cancel" or data == "sup:home":
        context.user_data.pop("sup_state", None)
        context.user_data.pop("sup_coupon", None)
        with session_scope() as db:
            user, _ = get_or_register_telegram_user(
                db,
                telegram_user_id=update.effective_user.id,
                chat_id=update.effective_chat.id if update.effective_chat else None,
                username=update.effective_user.username,
                first_name=update.effective_user.first_name or "",
                bot_key="support",
            )
            text, markup = _build_home_payload(db, user)
        await query.edit_message_text(text, reply_markup=markup)
        return

    if data == "sup:plans":
        context.user_data.pop("sup_state", None)
        context.user_data.pop("sup_coupon", None)
        with session_scope() as db:
            user, _ = get_or_register_telegram_user(
                db,
                telegram_user_id=update.effective_user.id,
                chat_id=update.effective_chat.id if update.effective_chat else None,
                username=update.effective_user.username,
                first_name=update.effective_user.first_name or "",
                bot_key="support",
            )
            billing_cfg = get_billing_config(db)
            plans = list(db.scalars(select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.price_usd_cents.asc())).all())
            methods = list_payment_methods(db, active_only=True)
            plan, sub = get_active_plan_for_user(db, user.id)
            expiry = sub.expires_at.strftime("%Y-%m-%d UTC") if sub and sub.expires_at else "Active"
            text = _format_plans_text(plans, plan, expiry, billing_cfg, methods)
            markup = support_home_inline_keyboard(
                plans,
                allow_orders=billing_cfg["allow_order_submissions"],
                allow_promo=billing_cfg["allow_promo_redemption"],
                allow_tickets=billing_cfg["allow_support_tickets"],
            )
        await query.edit_message_text(text, reply_markup=markup)
        return

    if data.startswith("sup:buy:"):
        plan_code = data.split(":", 2)[2]
        context.user_data.pop("sup_coupon", None)
        with session_scope() as db:
            methods = list_payment_methods(db, active_only=True)
            if not methods:
                context.user_data["sup_state"] = f"awaiting_payment:{plan_code}:manual"
            await _show_payment_method_picker(query, db, plan_code=plan_code, edit=True)
        return

    if data.startswith("sup:coupon:"):
        parts = data.split(":", 3)
        plan_code = parts[2] if len(parts) > 2 else "premium"
        method_id = parts[3] if len(parts) > 3 else "manual"
        context.user_data["sup_state"] = f"awaiting_coupon:{plan_code}:{method_id}"
        await query.edit_message_text(
            "🎟️ Enter your discount coupon code for this order:",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("« Back to Payment", callback_data=f"sup:paym:{plan_code}:{method_id}")]]),
        )
        return

    if data.startswith("sup:paym:"):
        parts = data.split(":", 3)
        plan_code = parts[2] if len(parts) > 2 else "premium"
        method_id = parts[3] if len(parts) > 3 else "manual"
        with session_scope() as db:
            method = get_payment_method(db, method_id)
            plan = db.scalar(select(Plan).where(Plan.code == plan_code))
        price_txt = _format_plan_price(plan) if plan else plan_code.title()
        if not method:
            context.user_data["sup_state"] = f"awaiting_payment:{plan_code}:manual"
            await query.edit_message_text(
                f"💳 Send your Payment Screenshot or Transaction ID / Reference for {plan.name if plan else plan_code.title()} ({price_txt}):",
                reply_markup=_cancel_keyboard("sup:plans"),
            )
            return

        context.user_data["sup_state"] = f"awaiting_payment:{plan_code}:{method['id']}"
        coupon_info = context.user_data.get("sup_coupon")
        text_html = _format_payment_instruction_html(plan, plan_code, method, coupon_info)
        await query.edit_message_text(
            text_html,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton("🎟️ Have a Coupon Code?", callback_data=f"sup:coupon:{plan_code}:{method['id']}")],
                    [InlineKeyboardButton("« Change Method", callback_data=f"sup:buy:{plan_code}"), InlineKeyboardButton("❌ Cancel", callback_data="sup:cancel")],
                ]
            ),
        )
        return

    if data == "sup:redeem_prompt":
        context.user_data["sup_state"] = "awaiting_promo"
        await query.edit_message_text("🎟️ Please send your Promo / Voucher code now:", reply_markup=_cancel_keyboard())
        return

    if data in {"sup:ticket_prompt", "sup:human_prompt"}:
        context.user_data["sup_state"] = "awaiting_ticket"
        await query.edit_message_text(
            "🧑‍💼 Describe your question or issue below — we will forward it directly to our Human Admin with your chat context:",
            reply_markup=_cancel_keyboard(),
        )
        return

    if data == "sup:status":
        with session_scope() as db:
            user, _ = get_or_register_telegram_user(
                db,
                telegram_user_id=update.effective_user.id,
                chat_id=update.effective_chat.id if update.effective_chat else None,
                username=update.effective_user.username,
                first_name=update.effective_user.first_name or "",
                bot_key="support",
            )
            text = _build_status_text(db, user)
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("💎 Plans", callback_data="sup:plans"), InlineKeyboardButton("🏠 Main Menu", callback_data="sup:home")]]),
        )
        return

    if data == "sup:companions":
        text, markup = _companions_payload()
        await query.edit_message_text(text, reply_markup=markup)


def _contextual_actions_for_ai(query_text: str) -> InlineKeyboardMarkup:
    low = (query_text or "").lower()
    rows: list[list[InlineKeyboardButton]] = []
    if any(w in low for w in ("pay", "payment", "easypaisa", "jazzcash", "sadapay", "nayapay", "bank", "usdt", "price", "plan", "premium", "subscribe", "package", "fee", "khareed", "upgrade")):
        rows.append([InlineKeyboardButton("💎 View Plans", callback_data="sup:plans"), InlineKeyboardButton("💳 Pay & Activate", callback_data="sup:buy:premium")])
    elif any(w in low for w in ("promo", "code", "voucher", "gift", "redeem", "discount", "coupon")):
        rows.append([InlineKeyboardButton("🎟️ Redeem Promo", callback_data="sup:redeem_prompt"), InlineKeyboardButton("💎 View Plans", callback_data="sup:plans")])
    elif any(w in low for w in ("alina", "ryan", "girlfriend", "boyfriend", "companion", "chat")):
        rows.append([InlineKeyboardButton("💕 Meet Alina & Ryan", callback_data="sup:companions"), InlineKeyboardButton("💎 View Plans", callback_data="sup:plans")])
    else:
        rows.append([InlineKeyboardButton("💎 Plans", callback_data="sup:plans"), InlineKeyboardButton("🧑‍💼 Talk to Human Admin", callback_data="sup:human_prompt")])
    rows.append([InlineKeyboardButton("🏠 Main Menu", callback_data="sup:home")])
    return InlineKeyboardMarkup(rows)


async def _finalize_payment_order(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    *,
    plan_code: str,
    method_id: str,
    trx_reference: str,
    proof_image_path: str = "",
) -> None:
    chat_id = update.effective_chat.id if update.effective_chat else None
    coupon_info = context.user_data.pop("sup_coupon", None)
    with session_scope() as db:
        user, _ = get_or_register_telegram_user(
            db,
            telegram_user_id=update.effective_user.id,
            chat_id=chat_id,
            username=update.effective_user.username,
            first_name=update.effective_user.first_name or "",
            bot_key="support",
        )
        billing_cfg = get_billing_config(db)
        method_obj = get_payment_method(db, method_id) if method_id and method_id != "manual" else None
        method_label = method_obj["name"] if method_obj else "manual"
        if method_label == "manual" and trx_reference:
            low = trx_reference.lower()
            for m in list_payment_methods(db, active_only=True):
                if m["name"].lower().split()[0] in low or m["id"].lower() in low:
                    method_label = m["name"]
                    break
        plan_obj = db.scalar(select(Plan).where(Plan.code == plan_code))
        duration_days = int(getattr(plan_obj, "duration_days", 0) or billing_cfg.get("default_order_days") or 30)
        try:
            order = create_subscription_order(
                db,
                user_id=user.id,
                bot_key="support",
                telegram_chat_id=chat_id,
                plan_code=plan_code,
                duration_days=duration_days,
                payment_method=method_label,
                payment_reference=trx_reference,
                proof_image_path=proof_image_path,
                coupon_code=str(coupon_info["code"]) if coupon_info else "",
            )
            order_id_short = order.id[:8]
            summary_txt = (
                f"✅ Payment Request #{order_id_short} Submitted!\n\n"
                f"• Plan: {order.plan_code.title()} ({order.duration_days} days)\n"
                f"• Amount: {order.amount_label}"
                + (f" ({order.discount_applied})" if order.discount_applied else "")
                + f"\n• Method: {order.payment_method}\n"
                f"• Ref / TRX: {order.payment_reference}"
                + ("\n• Proof Screenshot: Attached 📸" if order.proof_image_path else "")
                + "\n\n⏳ Verification in progress — usually 5–15 mins!\n"
                "Once approved, your plan activates automatically and you'll receive a receipt right here."
            )
            app_state = type("S", (), {"telegram_apps": {"support": context.application}})()
            await notify_admin_telegram_order(app_state, db, order=order, user=user)
        except ValueError as exc:
            await update.effective_message.reply_text(f"⚠️ {exc}", reply_markup=support_reply_keyboard())
            return

    await update.effective_message.reply_text(
        summary_txt,
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📋 Check Order Status", callback_data="sup:status"), InlineKeyboardButton("🏠 Main Menu", callback_data="sup:home")]]),
    )


async def handle_support_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle payment screenshot uploads sent to the Support Bot."""
    if not update.effective_message or not update.effective_user or not update.effective_message.photo:
        return
    sup_state = str(context.user_data.pop("sup_state", "") or "")
    caption = strip_invisible_chars(update.effective_message.caption or "").strip()[:240]

    plan_code = "premium"
    method_id = "manual"
    if sup_state.startswith("awaiting_payment:"):
        parts = sup_state.split(":", 2)
        plan_code = parts[1] if len(parts) > 1 and parts[1] else "premium"
        method_id = parts[2] if len(parts) > 2 else "manual"

    photo = update.effective_message.photo[-1]
    if getattr(photo, "file_size", 0) and photo.file_size > 5 * 1024 * 1024:
        await update.effective_message.reply_text("⚠️ Screenshot is too large (max 5 MB). Please send a smaller image.")
        return

    try:
        tg_file = await context.bot.get_file(photo.file_id)
        data = bytes(await tg_file.download_as_bytearray())
        proof_filename = save_payment_proof_bytes(data, extension=".jpg")
    except ValueError as exc:
        await update.effective_message.reply_text(f"⚠️ {exc}")
        return
    except Exception as exc:
        logger.warning("Failed downloading payment proof: %s", exc)
        await update.effective_message.reply_text("⚠️ Could not read that screenshot. Please try uploading again or send your TRX ID text.")
        return

    await _finalize_payment_order(
        update,
        context,
        plan_code=plan_code,
        method_id=method_id,
        trx_reference=caption or "SCREENSHOT_UPLOADED",
        proof_image_path=proof_filename,
    )


async def handle_support_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    text = strip_invisible_chars(update.effective_message.text or "").strip()
    if not text:
        return

    if text in {"💎 Plans & Upgrade", "Plans & Subscribe"}:
        context.user_data.pop("sup_state", None)
        await cmd_support_plans(update, context)
        return
    if text in {"📋 My Status", "My Subscription"}:
        context.user_data.pop("sup_state", None)
        await cmd_support_status(update, context)
        return
    if text in {"🎟️ Redeem Promo", "Redeem Code"}:
        context.user_data["sup_state"] = "awaiting_promo"
        await update.effective_message.reply_text("🎟️ Send your Promo / Voucher code now:", reply_markup=_cancel_keyboard())
        return
    if text in {"🧑‍💼 Talk to Human Admin", "🛟 Support Ticket", "Open Support Ticket"}:
        context.user_data["sup_state"] = "awaiting_ticket"
        await update.effective_message.reply_text("🧑‍💼 Write your question or issue below — we'll forward it directly to our Human Admin:", reply_markup=_cancel_keyboard())
        return
    if text in {"💳 Pay & Activate", "Submit Payment"}:
        context.user_data.pop("sup_state", None)
        with session_scope() as db:
            methods = list_payment_methods(db, active_only=True)
            if not methods:
                context.user_data["sup_state"] = "awaiting_payment:premium:manual"
            await _show_payment_method_picker(update.effective_message, db, plan_code="premium", edit=False)
        return
    if text in {"💕 Companions", "Our Companions"}:
        context.user_data.pop("sup_state", None)
        comp_text, comp_markup = _companions_payload()
        await update.effective_message.reply_text(comp_text, reply_markup=comp_markup)
        return

    sup_state = str(context.user_data.pop("sup_state", "") or "")
    chat_id = update.effective_chat.id if update.effective_chat else None

    if sup_state == "awaiting_promo":
        with session_scope() as db:
            user, _ = get_or_register_telegram_user(
                db,
                telegram_user_id=update.effective_user.id,
                chat_id=chat_id,
                username=update.effective_user.username,
                first_name=update.effective_user.first_name or "",
                bot_key="support",
            )
            try:
                res = redeem_promo_code(db, user_id=user.id, raw_code=text)
                await update.effective_message.reply_text(f"✅ {res['summary']}", reply_markup=support_reply_keyboard())
            except ValueError as exc:
                await update.effective_message.reply_text(f"⚠️ {exc}", reply_markup=support_reply_keyboard())
        return

    if sup_state == "awaiting_ticket":
        await _submit_human_ticket(update, context, message_text=text, subject="Human Admin Escalation")
        return

    if sup_state.startswith("awaiting_coupon:"):
        parts = sup_state.split(":", 2)
        plan_code = parts[1] if len(parts) > 1 and parts[1] else "premium"
        method_id = parts[2] if len(parts) > 2 else "manual"
        with session_scope() as db:
            plan = db.scalar(select(Plan).where(Plan.code == plan_code))
            method = get_payment_method(db, method_id)
            if not plan:
                await update.effective_message.reply_text("⚠️ Selected plan not found.", reply_markup=support_reply_keyboard())
                return
            try:
                info = evaluate_discount_coupon(
                    db,
                    raw_code=text,
                    plan_price_pkr=int(getattr(plan, "price_pkr", 0) or 0),
                    plan_price_usd_cents=int(plan.price_usd_cents or 0),
                )
            except ValueError as exc:
                context.user_data["sup_state"] = f"awaiting_payment:{plan_code}:{method_id}"
                await update.effective_message.reply_text(f"⚠️ {exc}\n\nYou can still pay and send your screenshot/TRX below.", reply_markup=_cancel_keyboard("sup:plans"))
                return

        context.user_data["sup_coupon"] = info
        context.user_data["sup_state"] = f"awaiting_payment:{plan_code}:{method_id}"
        if method:
            msg_html = f"🎉 <b>Coupon {html.escape(info['code'])} Applied ({html.escape(info['discount_label'])})!</b>\n\n" + _format_payment_instruction_html(plan, plan_code, method, info)
            await update.effective_message.reply_text(msg_html, parse_mode="HTML", reply_markup=_cancel_keyboard("sup:plans"))
        else:
            await update.effective_message.reply_text(f"🎉 Coupon {info['code']} applied ({info['discount_label']})! Now send your payment screenshot or TRX ID.")
        return

    if sup_state.startswith("awaiting_payment:"):
        parts = sup_state.split(":", 2)
        plan_code = parts[1] if len(parts) > 1 and parts[1] else "premium"
        method_id = parts[2] if len(parts) > 2 else "manual"
        await _finalize_payment_order(update, context, plan_code=plan_code, method_id=method_id, trx_reference=text)
        return

    # Full Trilingual AI Helpdesk Responder (grounded strictly in DB plans, payment methods & FAQ KB)
    if update.effective_chat:
        try:
            await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)
        except Exception:
            pass

    history = list(context.user_data.get("sup_history") or [])[-4:]
    with session_scope() as db:
        user, _ = get_or_register_telegram_user(
            db,
            telegram_user_id=update.effective_user.id,
            chat_id=chat_id,
            username=update.effective_user.username,
            first_name=update.effective_user.first_name or "",
            bot_key="support",
        )
        cfg = get_bot_runtime_config(db, "support")
        if not cfg.get("enabled", True):
            await update.effective_message.reply_text("Support Bot is briefly paused right now. Please try again soon.")
            return

        _, used_today, daily_limit, active_plan = check_daily_quota(db, user.id)
        pending_cnt = len(
            db.scalars(select(SubscriptionOrder).where(SubscriptionOrder.user_id == user.id, SubscriptionOrder.status == "pending")).all()
        )
        open_tk = len(
            db.scalars(select(SupportTicket).where(SupportTicket.user_id == user.id, SupportTicket.status == "open")).all()
        )
        user_snapshot = (
            f"User: {user.display_name} | Plan: {active_plan.name} | Used today: {used_today}/{daily_limit} | "
            f"Credits: {user.credit_balance} | Pending orders: {pending_cnt} | Open tickets: {open_tk}"
        )
        ai_res = await build_support_ai_reply(
            db,
            user_message=text,
            user_snapshot=user_snapshot,
            history=history,
            record_hits=True,
        )

    reply_text = ai_res["reply"]
    history.append({"role": "user", "content": text[:240]})
    history.append({"role": "assistant", "content": reply_text[:280]})
    context.user_data["sup_history"] = history[-6:]

    await update.effective_message.reply_text(reply_text, reply_markup=_contextual_actions_for_ai(text))
