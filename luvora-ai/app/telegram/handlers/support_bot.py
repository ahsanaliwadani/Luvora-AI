"""Dedicated Subscription & Support Telegram Bot handlers (/start, /plans, /redeem, /ticket, /status & Smart Support AI)."""

from __future__ import annotations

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
from app.security.sanitize import redact_secrets, strip_invisible_chars
from app.services.ai_engine import ai_engine
from app.services.bot_registry import get_bot_runtime_config
from app.services.conversation_service import get_or_register_telegram_user
from app.services.language import detect_language
from app.services.support_service import (
    create_subscription_order,
    create_support_ticket,
    get_billing_config,
    get_payment_method,
    list_payment_methods,
    redeem_promo_code,
)
from app.services.training_service import retrieve_training_context
from app.services.usage_service import check_daily_quota, get_active_plan_for_user

logger = logging.getLogger(__name__)


def support_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            ["💎 Plans & Upgrade", "💳 Pay & Activate"],
            ["🎟️ Redeem Promo", "🛟 Support Ticket"],
            ["📋 My Status", "💕 Companions"],
        ],
        resize_keyboard=True,
        input_field_placeholder="Ask any question or choose an option...",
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
            price_txt = f"${plan.price_usd_cents / 100:.2f}" if plan.price_usd_cents else "Activate"
            rows.append([InlineKeyboardButton(f"💎 Upgrade to {plan.name} ({price_txt})", callback_data=f"sup:buy:{plan.code}")])
    row2: list[InlineKeyboardButton] = []
    if allow_promo:
        row2.append(InlineKeyboardButton("🎟️ Redeem Promo", callback_data="sup:redeem_prompt"))
    if allow_tickets:
        row2.append(InlineKeyboardButton("🛟 Support Ticket", callback_data="sup:ticket_prompt"))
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
        if p.code == "admin" or not p.is_active:
            continue
        price = "Free" if p.price_usd_cents == 0 else f"${p.price_usd_cents / 100:.2f} ({billing_cfg.get('currency_label', 'USD')})"
        badge = " ✓ Current" if p.code == active_plan.code else ""
        lines.append(
            f"• {p.name}{badge} — {price}\n"
            f"  {p.daily_message_limit} msgs/day · {p.memory_item_limit} memories"
            f"{' · Premium Companions Included' if p.allow_premium_characters else ''}"
        )

    if methods:
        lines.append("\n💳 Available Payment Methods:")
        for m in methods:
            acct = f" → {m['account_number']}" if m.get("account_number") else ""
            lines.append(f"• {m['name']} ({m.get('currency', '')}){acct}")

    pay_note = str(billing_cfg.get("payment_instructions") or "").strip()
    if pay_note:
        lines.append(f"\nℹ️ {pay_note}")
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
        f"💎 Plan: {plan.name} · Daily Quota: {used_today}/{daily_limit}\n"
        f"🪙 Credits: {user.credit_balance}\n"
        f"💕 Companions: {alina_u} & {ryan_u}\n\n"
        "Ask me any question right here in English, Urdu, or Roman Urdu, or choose an action below:"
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
    expiry = sub.expires_at.strftime("%Y-%m-%d UTC") if sub and sub.expires_at else "No expiry"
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
            lines.append(f"• #{o.id[:8]} · {o.plan_code.title()} ({o.payment_method}) — {o.status.upper()}")
    if tickets:
        lines.append("\n🎫 Recent Support Tickets:")
        for t in tickets:
            reply_part = f"\n  ↪ Admin: {t.admin_reply[:120]}" if t.admin_reply else ""
            lines.append(f"• #{t.id[:8]} [{t.status.upper()}]: {t.message[:70]}{reply_part}")
    if not orders and not tickets:
        lines.append("\nNo payment orders or support tickets yet.")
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
            "🛟 Write your question or issue in one message — our support team will reply right here:",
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
            ticket = create_support_ticket(
                db,
                user_id=user.id,
                bot_key="support",
                telegram_chat_id=update.effective_chat.id if update.effective_chat else None,
                subject="Telegram Support Request",
                message=arg_msg,
            )
            await update.effective_message.reply_text(
                f"✅ Ticket #{ticket.id[:8]} created! You will receive our reply directly in this chat.",
                reply_markup=support_reply_keyboard(),
            )
        except ValueError as exc:
            await update.effective_message.reply_text(f"⚠️ {exc}", reply_markup=support_reply_keyboard())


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
        "Both remember your personal chats privately and talk naturally in English, Urdu, and Roman Urdu!"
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
    price_txt = f"${plan.price_usd_cents / 100:.2f}" if plan and plan.price_usd_cents else plan_code.title()
    if not methods:
        text = (
            f"💳 Activate {plan.name if plan else plan_code.title()} ({price_txt})\n\n"
            "Please send your Payment Method + Transaction ID / Reference below:"
        )
        markup = _cancel_keyboard("sup:plans")
    else:
        text = (
            f"💳 Activate {plan.name if plan else plan_code.title()} ({price_txt})\n\n"
            "Select your preferred payment method below to view account details:"
        )
        markup = _payment_methods_keyboard(plan_code, methods)
    if edit:
        await query_or_msg.edit_message_text(text, reply_markup=markup)
    else:
        await query_or_msg.reply_text(text, reply_markup=markup)


async def handle_support_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not update.effective_user:
        return
    try:
        await query.answer()
    except Exception:
        pass

    data = query.data or ""

    if data == "sup:cancel" or data == "sup:home":
        context.user_data.pop("sup_state", None)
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
        with session_scope() as db:
            methods = list_payment_methods(db, active_only=True)
            if not methods:
                context.user_data["sup_state"] = f"awaiting_payment:{plan_code}:manual"
            await _show_payment_method_picker(query, db, plan_code=plan_code, edit=True)
        return

    if data.startswith("sup:paym:"):
        parts = data.split(":", 3)
        plan_code = parts[2] if len(parts) > 2 else "premium"
        method_id = parts[3] if len(parts) > 3 else "manual"
        with session_scope() as db:
            method = get_payment_method(db, method_id)
            plan = db.scalar(select(Plan).where(Plan.code == plan_code))
        price_txt = f"${plan.price_usd_cents / 100:.2f}" if plan and plan.price_usd_cents else plan_code.title()
        if not method:
            context.user_data["sup_state"] = f"awaiting_payment:{plan_code}:manual"
            await query.edit_message_text(
                f"💳 Send your Transaction ID / Payment Reference for {plan.name if plan else plan_code.title()} ({price_txt}):",
                reply_markup=_cancel_keyboard("sup:plans"),
            )
            return

        context.user_data["sup_state"] = f"awaiting_payment:{plan_code}:{method['id']}"
        details_lines = [
            f"💳 Pay via {method['name']} ({method.get('currency', '')})",
            f"Plan: {plan.name if plan else plan_code.title()} ({price_txt})\n",
        ]
        if method.get("account_title"):
            details_lines.append(f"• Account Title: {method['account_title']}")
        if method.get("account_number"):
            details_lines.append(f"• Account / ID: {method['account_number']}")
        if method.get("instructions"):
            details_lines.append(f"\n📌 Instructions:\n{method['instructions']}")
        details_lines.append("\n👇 Now send your Transaction ID (TRX / Reference) in your next message:")
        await query.edit_message_text(
            "\n".join(details_lines),
            reply_markup=InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton("« Change Payment Method", callback_data=f"sup:buy:{plan_code}")],
                    [InlineKeyboardButton("❌ Cancel", callback_data="sup:cancel")],
                ]
            ),
        )
        return

    if data == "sup:redeem_prompt":
        context.user_data["sup_state"] = "awaiting_promo"
        await query.edit_message_text("🎟️ Please send your Promo / Voucher code now:", reply_markup=_cancel_keyboard())
        return

    if data == "sup:ticket_prompt":
        context.user_data["sup_state"] = "awaiting_ticket"
        await query.edit_message_text(
            "🛟 Describe your question or issue below — we will deliver it to the admin and notify you when answered:",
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
    if any(w in low for w in ("pay", "payment", "easypaisa", "jazzcash", "bank", "usdt", "price", "plan", "premium", "subscribe", "package", "fee", "khareed", "upgrade")):
        rows.append([InlineKeyboardButton("💎 View Plans", callback_data="sup:plans"), InlineKeyboardButton("💳 Pay & Activate", callback_data="sup:buy:premium")])
    elif any(w in low for w in ("promo", "code", "voucher", "gift", "redeem", "discount")):
        rows.append([InlineKeyboardButton("🎟️ Redeem Promo Code", callback_data="sup:redeem_prompt"), InlineKeyboardButton("💎 View Plans", callback_data="sup:plans")])
    elif any(w in low for w in ("alina", "ryan", "girlfriend", "boyfriend", "companion", "chat")):
        rows.append([InlineKeyboardButton("💕 Meet Alina & Ryan", callback_data="sup:companions"), InlineKeyboardButton("💎 View Plans", callback_data="sup:plans")])
    else:
        rows.append([InlineKeyboardButton("💎 Plans", callback_data="sup:plans"), InlineKeyboardButton("🛟 Open Ticket", callback_data="sup:ticket_prompt")])
    rows.append([InlineKeyboardButton("🏠 Main Menu", callback_data="sup:home")])
    return InlineKeyboardMarkup(rows)


async def handle_support_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    text = strip_invisible_chars(update.effective_message.text or "").strip()
    if not text:
        return

    # Shortcut button routing (always clears pending input state cleanly)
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
    if text in {"🛟 Support Ticket", "Open Support Ticket"}:
        context.user_data["sup_state"] = "awaiting_ticket"
        await update.effective_message.reply_text("🛟 Describe your question or issue below:", reply_markup=_cancel_keyboard())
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
                    subject="Support Desk",
                    message=text,
                )
                await update.effective_message.reply_text(
                    f"✅ Ticket #{ticket.id[:8]} submitted! Our admin will reply to you directly here.",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📋 View My Tickets", callback_data="sup:status"), InlineKeyboardButton("🏠 Main Menu", callback_data="sup:home")]]),
                )
            except ValueError as exc:
                await update.effective_message.reply_text(f"⚠️ {exc}", reply_markup=support_reply_keyboard())
        return

    if sup_state.startswith("awaiting_payment:"):
        parts = sup_state.split(":", 2)
        plan_code = parts[1] if len(parts) > 1 and parts[1] else "premium"
        method_id = parts[2] if len(parts) > 2 else "manual"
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
            if method_label == "manual":
                low = text.lower()
                for m in list_payment_methods(db, active_only=True):
                    if m["name"].lower().split()[0] in low or m["id"].lower() in low:
                        method_label = m["name"]
                        break
            try:
                order = create_subscription_order(
                    db,
                    user_id=user.id,
                    bot_key="support",
                    telegram_chat_id=chat_id,
                    plan_code=plan_code,
                    duration_days=int(billing_cfg.get("default_order_days") or 30),
                    payment_method=method_label,
                    payment_reference=text,
                )
                await update.effective_message.reply_text(
                    f"✅ Payment Request #{order.id[:8]} Submitted!\n\n"
                    f"• Plan: {order.plan_code.title()} ({order.duration_days} days)\n"
                    f"• Method: {order.payment_method}\n"
                    f"• Reference: {order.payment_reference}\n\n"
                    "Once verified by Admin, your subscription activates automatically and you'll get a confirmation right here!",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📋 Check Order Status", callback_data="sup:status"), InlineKeyboardButton("🏠 Main Menu", callback_data="sup:home")]]),
                )
            except ValueError as exc:
                await update.effective_message.reply_text(f"⚠️ {exc}", reply_markup=support_reply_keyboard())
        return

    # Full Context-Aware Support AI Assistant
    if update.effective_chat:
        try:
            await context.bot.send_chat_action(chat_id=update.effective_chat.id, action=ChatAction.TYPING)
        except Exception:
            pass

    settings = get_settings()
    trained_text = ""
    trained_example = None
    bot_addon = ""
    lang = "en"
    plans_summary = ""
    methods_summary = ""
    user_snapshot = ""
    fallback_answer = ""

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

        bot_addon = str(cfg.get("system_prompt_addon") or "").strip()
        lang = detect_language(text)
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

        plans = list(db.scalars(select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.price_usd_cents.asc())).all())
        plans_summary = "; ".join(
            f"{p.name}: {'Free' if p.price_usd_cents == 0 else f'${p.price_usd_cents / 100:.2f}'}, {p.daily_message_limit} msgs/day"
            for p in plans
            if p.code != "admin"
        )
        methods = list_payment_methods(db, active_only=True)
        methods_summary = "; ".join(
            f"{m['name']} ({m.get('currency', '')}): {m.get('account_number', '')} [{m.get('account_title', '')}]"
            for m in methods
        )

        retrieved = retrieve_training_context(db, bot_key="support", query=text, max_chunks=3, max_chars=520, record_hits=True)
        trained_text = retrieved.notes_text
        trained_example = retrieved.matched_example
        fallback_answer = (
            f"• Plan: {active_plan.name} ({used_today}/{daily_limit} msgs today, {user.credit_balance} credits)\n"
            f"• Available Plans: {plans_summary or 'Free & Premium'}\n"
            + (f"• Payment Methods: {methods_summary}\n" if methods_summary else "")
            + "Tap a button below for instant action!"
        )

    # Short exact FAQ training match
    if trained_example and len(text) <= 75 and any(tok in trained_example[0].lower() for tok in text.lower().split() if len(tok) >= 3):
        await update.effective_message.reply_text(trained_example[1], reply_markup=_contextual_actions_for_ai(text))
        return

    alina_u = f"@{settings.alina_bot_username.lstrip('@')}" if settings.alina_bot_username else "Alina"
    ryan_u = f"@{settings.ryan_bot_username.lstrip('@')}" if settings.ryan_bot_username else "Ryan"

    sys_lines = [
        "You are Luvora AI's friendly, smart Customer Support & Subscription Assistant on Telegram.",
        "Always be warm, concise (2-4 crisp sentences), clear, and directly helpful using ONLY the verified platform facts below.",
        "Never invent prices, phone numbers, bank accounts, or policies.",
        f"Live User Account: {user_snapshot}",
        f"Active Plans: {plans_summary or 'Free and Premium plans'}",
        f"Active Payment Methods: {methods_summary or 'Ask user to tap Pay & Activate for payment details'}",
        f"Companions: {alina_u} (Girlfriend experience) & {ryan_u} (Boyfriend experience)",
        "How user pays: tap 'Pay & Activate' -> pick payment method -> transfer fee -> send Transaction ID -> Admin activates.",
        "How user uses promo: tap 'Redeem Promo' or send '/redeem CODE'.",
        "How user opens human ticket: tap 'Support Ticket' or '/ticket'.",
    ]
    if bot_addon:
        sys_lines.append(f"Admin Custom Notes: {bot_addon[:280]}")
    if trained_text:
        sys_lines.append(f"Uploaded Support Training Knowledge: {trained_text[:520]}")

    if lang == "roman_ur":
        sys_lines.append("Language: Reply in warm, clear, polite Pakistani Roman Urdu (e.g., 'Jee bilkul', 'Aap Pay & Activate pe click kar ke...', 'Koi masla ho to ticket open kar lein').")
    elif lang == "ur":
        sys_lines.append("Language: Reply clearly and politely in Urdu.")
    else:
        sys_lines.append("Language: Reply clearly and warmly in natural English.")

    history = list(context.user_data.get("sup_history") or [])[-4:]
    messages: list[dict[str, str]] = [{"role": "system", "content": "\n".join(sys_lines)}]
    for item in history:
        if isinstance(item, dict) and item.get("role") in {"user", "assistant"} and item.get("content"):
            messages.append({"role": item["role"], "content": str(item["content"])[:260]})
    messages.append({"role": "user", "content": text[:500]})

    try:
        res = await ai_engine.generate_chat(
            messages,
            max_tokens_override=170,
            temperature_override=0.45,
        )
    except Exception as exc:
        logger.warning("Support AI inference error: %s", redact_secrets(str(exc)))
        res = None

    reply_text = ""
    if res and res.ok and res.content.strip():
        reply_text = res.content.strip()
    elif trained_text:
        reply_text = f"ℹ️ {trained_text}\n\nNeed direct help? Tap '🛟 Support Ticket' below."
    else:
        reply_text = fallback_answer

    history.append({"role": "user", "content": text[:240]})
    history.append({"role": "assistant", "content": reply_text[:280]})
    context.user_data["sup_history"] = history[-6:]

    await update.effective_message.reply_text(reply_text, reply_markup=_contextual_actions_for_ai(text))
