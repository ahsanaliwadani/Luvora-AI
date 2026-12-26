"""Dedicated Subscription & Support Telegram Bot handlers (/start, /plans, /redeem, /ticket, /status & FAQ AI)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, Update
from telegram.ext import ContextTypes

from app.config import get_settings
from app.database import session_scope
from app.models.billing import Plan
from app.models.support import SubscriptionOrder, SupportTicket
from app.services.ai_engine import ai_engine
from app.services.bot_registry import get_bot_runtime_config
from app.services.conversation_service import get_or_register_telegram_user
from app.services.language import detect_language
from app.services.support_service import (
    create_subscription_order,
    create_support_ticket,
    get_billing_config,
    redeem_promo_code,
)
from app.services.training_service import retrieve_training_context
from app.services.usage_service import check_daily_quota, get_active_plan_for_user

logger = logging.getLogger(__name__)


def support_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            ["Plans & Subscribe", "My Subscription"],
            ["Submit Payment", "Redeem Code"],
            ["Open Support Ticket", "Our Companions"],
        ],
        resize_keyboard=True,
        input_field_placeholder="Ask support or choose an option...",
    )


def support_home_inline_keyboard(plans: list[Plan], *, allow_orders: bool = True, allow_promo: bool = True, allow_tickets: bool = True) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if allow_orders:
        for plan in plans:
            if plan.code == "admin" or not plan.is_active:
                continue
            if plan.code == "free":
                continue
            price_txt = f"${plan.price_usd_cents / 100:.2f}/mo" if plan.price_usd_cents else "Special"
            rows.append([InlineKeyboardButton(f"Upgrade to {plan.name} ({price_txt})", callback_data=f"sup:buy:{plan.code}")])
    row2: list[InlineKeyboardButton] = []
    if allow_promo:
        row2.append(InlineKeyboardButton("Redeem Promo Code", callback_data="sup:redeem_prompt"))
    if allow_tickets:
        row2.append(InlineKeyboardButton("Open Support Ticket", callback_data="sup:ticket_prompt"))
    if row2:
        rows.append(row2)
    rows.append(
        [
            InlineKeyboardButton("My Status & Credits", callback_data="sup:status"),
            InlineKeyboardButton("Meet Alina & Ryan", callback_data="sup:companions"),
        ]
    )
    return InlineKeyboardMarkup(rows)


def _format_plans_text(plans: list[Plan], active_plan: Plan, sub_expiry: str, billing_cfg: dict) -> str:
    lines = [
        f"💎 Luvora AI Plans & Subscriptions",
        f"Your active plan: {active_plan.name} ({sub_expiry})\n",
    ]
    for p in plans:
        if p.code == "admin" or not p.is_active:
            continue
        price = "Free" if p.price_usd_cents == 0 else f"${p.price_usd_cents / 100:.2f} ({billing_cfg.get('currency_label', 'USD')})"
        lines.append(
            f"• {p.name} — {price}\n"
            f"  Daily limit: {p.daily_message_limit} msgs/day · Memory: {p.memory_item_limit} items"
            f"{' · All Premium Companions' if p.allow_premium_characters else ''}"
        )
    pay_note = str(billing_cfg.get("payment_instructions") or "").strip()
    if pay_note:
        lines.append(f"\n💳 Payment Info:\n{pay_note}")
    return "\n".join(lines)


async def cmd_support_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    context.user_data.pop("sup_state", None)
    settings = get_settings()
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
        bot_cfg = get_bot_runtime_config(db, "support")
        billing_cfg = get_billing_config(db)
        plans = list(db.scalars(select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.price_usd_cents.asc())).all())
        plan, _ = get_active_plan_for_user(db, user.id)

    custom_welcome = str(bot_cfg.get("welcome_message") or "").strip()
    intro = custom_welcome or str(billing_cfg.get("support_welcome") or "Welcome to Luvora AI Subscription & Support Desk!")
    alina_u = f"@{settings.alina_bot_username.lstrip('@')}" if settings.alina_bot_username else "Alina"
    ryan_u = f"@{settings.ryan_bot_username.lstrip('@')}" if settings.ryan_bot_username else "Ryan"

    text = (
        f"{intro}\n\n"
        f"Active Plan: {plan.name} · Credits: {user.credit_balance}\n"
        f"Companions: {alina_u} (Girlfriend vibe) & {ryan_u} (Boyfriend vibe)\n\n"
        "Use the buttons below or type any question directly!"
    )
    await update.effective_message.reply_text(text, reply_markup=support_reply_keyboard())
    await update.effective_message.reply_text(
        "Quick Desk Actions:",
        reply_markup=support_home_inline_keyboard(
            plans,
            allow_orders=billing_cfg["allow_order_submissions"],
            allow_promo=billing_cfg["allow_promo_redemption"],
            allow_tickets=billing_cfg["allow_support_tickets"],
        ),
    )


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
        plan, sub = get_active_plan_for_user(db, user.id)
        expiry = sub.expires_at.strftime("%Y-%m-%d UTC") if sub and sub.expires_at else "Active"
        text = _format_plans_text(plans, plan, expiry, billing_cfg)

    await update.effective_message.reply_text(
        text,
        reply_markup=support_home_inline_keyboard(
            plans,
            allow_orders=billing_cfg["allow_order_submissions"],
            allow_promo=billing_cfg["allow_promo_redemption"],
            allow_tickets=billing_cfg["allow_support_tickets"],
        ),
    )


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
        _, used_today, daily_limit, plan = check_daily_quota(db, user.id)
        _, sub = get_active_plan_for_user(db, user.id)
        expiry = sub.expires_at.strftime("%Y-%m-%d UTC") if sub and sub.expires_at else "No expiry"
        pending_orders = db.scalars(
            select(SubscriptionOrder).where(SubscriptionOrder.user_id == user.id, SubscriptionOrder.status == "pending")
        ).all()
        open_tickets = db.scalars(
            select(SupportTicket).where(SupportTicket.user_id == user.id, SupportTicket.status == "open")
        ).all()

    text = (
        "📋 My Subscription & Account\n\n"
        f"Plan: {plan.name} ({expiry})\n"
        f"Daily Usage: {used_today} / {daily_limit} messages\n"
        f"Credits: {user.credit_balance}\n"
        f"Pending Payment Orders: {len(pending_orders)}\n"
        f"Open Support Tickets: {len(open_tickets)}"
    )
    await update.effective_message.reply_text(text, reply_markup=support_reply_keyboard())


async def cmd_support_redeem(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    arg_code = " ".join(context.args or []).strip()
    if not arg_code:
        context.user_data["sup_state"] = "awaiting_promo"
        await update.effective_message.reply_text(
            "🎟️ Send your Promo / Voucher code now (e.g. LUVORA30):",
            reply_markup=support_reply_keyboard(),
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
            "🎫 Write your support question or issue in one message — I'll send it straight to the Luvora team:",
            reply_markup=support_reply_keyboard(),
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
                f"✅ Support Ticket created (#{ticket.id[:8]}). Our admin will reply right here soon!",
                reply_markup=support_reply_keyboard(),
            )
        except ValueError as exc:
            await update.effective_message.reply_text(f"⚠️ {exc}", reply_markup=support_reply_keyboard())


async def handle_support_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not update.effective_user:
        return
    data = query.data or ""
    if data.startswith("sup:buy:"):
        plan_code = data.split(":", 2)[2]
        with session_scope() as db:
            billing_cfg = get_billing_config(db)
            plan = db.scalar(select(Plan).where(Plan.code == plan_code))
        price_txt = f"${plan.price_usd_cents / 100:.2f}" if plan and plan.price_usd_cents else "Selected Plan"
        context.user_data["sup_state"] = f"awaiting_payment:{plan_code}"
        await query.edit_message_text(
            f"💳 Subscribe to {plan.name if plan else plan_code.title()} ({price_txt})\n\n"
            f"{billing_cfg.get('payment_instructions', '')}\n\n"
            "Reply with your **Payment Method + Transaction ID / Reference** (e.g. `JazzCash 9823412` or `EasyPaisa TRX1122`)."
        )
        return

    if data == "sup:redeem_prompt":
        context.user_data["sup_state"] = "awaiting_promo"
        await query.edit_message_text("🎟️ Please type and send your Promo / Voucher code now:")
        return

    if data == "sup:ticket_prompt":
        context.user_data["sup_state"] = "awaiting_ticket"
        await query.edit_message_text("🎫 Please type your support issue or question and send it:")
        return

    if data == "sup:status":
        await cmd_support_status(update, context)
        return

    if data == "sup:companions":
        settings = get_settings()
        alina = f"@{settings.alina_bot_username.lstrip('@')}" if settings.alina_bot_username else "Alina"
        ryan = f"@{settings.ryan_bot_username.lstrip('@')}" if settings.ryan_bot_username else "Ryan"
        await query.edit_message_text(
            f"💕 Meet our Luvora AI Companions:\n\n"
            f"• Alina ({alina}) — Warm, cheerful, expressive girlfriend experience\n"
            f"• Ryan ({ryan}) — Confident, funny, caring boyfriend experience\n\n"
            "Both chat in English, Urdu, and Roman Urdu with separate private memories!"
        )


async def handle_support_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_user:
        return
    text = (update.effective_message.text or "").strip()
    if not text:
        return

    if text == "Plans & Subscribe":
        context.user_data.pop("sup_state", None)
        await cmd_support_plans(update, context)
        return
    if text == "My Subscription":
        context.user_data.pop("sup_state", None)
        await cmd_support_status(update, context)
        return
    if text == "Redeem Code":
        context.user_data["sup_state"] = "awaiting_promo"
        await update.effective_message.reply_text("🎟️ Send your Promo / Voucher code:", reply_markup=support_reply_keyboard())
        return
    if text == "Open Support Ticket":
        context.user_data["sup_state"] = "awaiting_ticket"
        await update.effective_message.reply_text("🎫 Describe your question or issue below:", reply_markup=support_reply_keyboard())
        return
    if text == "Submit Payment":
        context.user_data["sup_state"] = "awaiting_payment:premium"
        with session_scope() as db:
            billing_cfg = get_billing_config(db)
        await update.effective_message.reply_text(
            f"💳 Send your Payment Method & Transaction ID (e.g. `EasyPaisa TRX12345`):\n\n{billing_cfg.get('payment_instructions', '')}",
            reply_markup=support_reply_keyboard(),
        )
        return
    if text == "Our Companions":
        context.user_data.pop("sup_state", None)
        settings = get_settings()
        alina = f"@{settings.alina_bot_username.lstrip('@')}" if settings.alina_bot_username else "Alina"
        ryan = f"@{settings.ryan_bot_username.lstrip('@')}" if settings.ryan_bot_username else "Ryan"
        await update.effective_message.reply_text(
            f"💕 Chat with Alina ({alina}) or Ryan ({ryan}) anytime!\nEnglish, Urdu & Roman Urdu supported.",
            reply_markup=support_reply_keyboard(),
        )
        return

    sup_state = str(context.user_data.pop("sup_state", "") or "")
    chat_id = update.effective_chat.id if update.effective_chat else None

    if sup_state == "awaiting_promo":
        with session_scope() as db:
            user, _ = get_or_register_telegram_user(db, telegram_user_id=update.effective_user.id, chat_id=chat_id, username=update.effective_user.username, first_name=update.effective_user.first_name or "", bot_key="support")
            try:
                res = redeem_promo_code(db, user_id=user.id, raw_code=text)
                await update.effective_message.reply_text(f"✅ {res['summary']}", reply_markup=support_reply_keyboard())
            except ValueError as exc:
                await update.effective_message.reply_text(f"⚠️ {exc}", reply_markup=support_reply_keyboard())
        return

    if sup_state == "awaiting_ticket":
        with session_scope() as db:
            user, _ = get_or_register_telegram_user(db, telegram_user_id=update.effective_user.id, chat_id=chat_id, username=update.effective_user.username, first_name=update.effective_user.first_name or "", bot_key="support")
            try:
                ticket = create_support_ticket(db, user_id=user.id, bot_key="support", telegram_chat_id=chat_id, subject="Support Desk", message=text)
                await update.effective_message.reply_text(
                    f"✅ Ticket #{ticket.id[:8]} submitted! Our admin will reply shortly.",
                    reply_markup=support_reply_keyboard(),
                )
            except ValueError as exc:
                await update.effective_message.reply_text(f"⚠️ {exc}", reply_markup=support_reply_keyboard())
        return

    if sup_state.startswith("awaiting_payment:"):
        plan_code = sup_state.split(":", 1)[1] or "premium"
        with session_scope() as db:
            user, _ = get_or_register_telegram_user(db, telegram_user_id=update.effective_user.id, chat_id=chat_id, username=update.effective_user.username, first_name=update.effective_user.first_name or "", bot_key="support")
            billing_cfg = get_billing_config(db)
            method = "manual"
            low = text.lower()
            for candidate in ("easypaisa", "jazzcash", "sadapay", "nayapay", "bank", "usdt", "binance", "card"):
                if candidate in low:
                    method = candidate
                    break
            try:
                order = create_subscription_order(
                    db,
                    user_id=user.id,
                    bot_key="support",
                    telegram_chat_id=chat_id,
                    plan_code=plan_code,
                    duration_days=int(billing_cfg.get("default_order_days") or 30),
                    payment_method=method,
                    payment_reference=text,
                )
                await update.effective_message.reply_text(
                    f"✅ Payment request #{order.id[:8]} submitted for {order.plan_code.title()} ({order.duration_days}d).\n"
                    "Once verified by admin, your plan activates automatically!",
                    reply_markup=support_reply_keyboard(),
                )
            except ValueError as exc:
                await update.effective_message.reply_text(f"⚠️ {exc}", reply_markup=support_reply_keyboard())
        return

    # Otherwise: answer smartly from uploaded FAQ/Support .txt training files (or Ollama)
    trained_text = ""
    trained_example = None
    bot_addon = ""
    lang = "en"
    with session_scope() as db:
        get_or_register_telegram_user(db, telegram_user_id=update.effective_user.id, chat_id=chat_id, username=update.effective_user.username, first_name=update.effective_user.first_name or "", bot_key="support")
        cfg = get_bot_runtime_config(db, "support")
        if not cfg.get("enabled", True):
            await update.effective_message.reply_text("Support Bot is briefly paused. Please try again soon.")
            return
        bot_addon = str(cfg.get("system_prompt_addon") or "")
        lang = detect_language(text)
        retrieved = retrieve_training_context(db, bot_key="support", query=text, max_chunks=2, max_chars=420, record_hits=True)
        trained_text = retrieved.notes_text
        trained_example = retrieved.matched_example

    if trained_example and len(text) <= 80:
        await update.effective_message.reply_text(trained_example[1], reply_markup=support_reply_keyboard())
        return

    sys_msg = (
        "You are Luvora AI Support & Subscription Assistant. Answer helpfully, warmly, and briefly in English, Urdu, or Roman Urdu matching the user's language. "
        "Explain subscription plans (/plans), promo codes (/redeem), or invite the user to tap 'Open Support Ticket' for manual billing help."
    )
    if bot_addon:
        sys_msg += f"\nNotes: {bot_addon[:220]}"
    if trained_text:
        sys_msg += f"\nUploaded Training FAQ & Docs: {trained_text[:420]}"
    if lang == "roman_ur":
        sys_msg += "\nReply naturally in friendly Pakistani Roman Urdu."

    msgs = [{"role": "system", "content": sys_msg}, {"role": "user", "content": text[:500]}]
    res = await ai_engine.generate_chat(msgs, max_tokens_override=120)
    if res.ok and res.content.strip():
        await update.effective_message.reply_text(res.content.strip(), reply_markup=support_reply_keyboard())
    elif trained_text:
        await update.effective_message.reply_text(f"ℹ️ {trained_text}\n\nNeed more help? Tap 'Open Support Ticket'.", reply_markup=support_reply_keyboard())
    else:
        await update.effective_message.reply_text(
            "Thanks for messaging Luvora AI Support! Use the buttons below for Plans, Payment Verification, Promo Codes, or Support Tickets.",
            reply_markup=support_reply_keyboard(),
        )
