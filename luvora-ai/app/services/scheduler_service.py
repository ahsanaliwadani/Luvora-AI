"""Background subscription lifecycle scheduler: 24h expiry reminders & automatic downgrade to Free tier."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import session_scope
from app.models.billing import Plan, Subscription
from app.security.sanitize import redact_secrets
from app.services.support_service import notify_telegram_user

logger = logging.getLogger(__name__)


async def process_subscription_lifecycle_once(
    app_state: Any,
    db: Session,
    *,
    now: datetime | None = None,
) -> dict[str, int]:
    """Run one idempotent pass for 24-hour renewal reminders and expired subscription downgrades."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)

    soon_cutoff = current + timedelta(hours=24)
    active_subs = list(
        db.scalars(
            select(Subscription).where(
                Subscription.status == "active",
                Subscription.expires_at.is_not(None),
            )
        ).all()
    )

    reminders_sent = 0
    downgraded = 0

    for sub in active_subs:
        exp = sub.expires_at
        if exp is None:
            continue
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        plan = db.get(Plan, sub.plan_id)
        plan_name = plan.name if plan else "VIP"

        # Auto-downgrade expired subscriptions
        if exp <= current:
            sub.status = "expired"
            downgraded += 1
            db.flush()
            msg = (
                f"⏰ Your {plan_name} subscription has expired.\n"
                "Your account is now back on the Free tier (your chat memories are safely preserved!).\n"
                "Tap /plans anytime to renew and unlock full access again."
            )
            try:
                await notify_telegram_user(
                    app_state,
                    db,
                    user_id=sub.user_id,
                    preferred_bot_key="support",
                    fallback_chat_id=None,
                    text=msg,
                )
            except Exception as exc:
                logger.debug("Expiry notify failed for %s: %s", sub.user_id, redact_secrets(str(exc)))
            continue

        # Send 24-hour reminder once
        if exp <= soon_cutoff and getattr(sub, "reminder_24h_sent_at", None) is None:
            hours_left = max(1, int((exp - current).total_seconds() // 3600))
            sub.reminder_24h_sent_at = current
            db.flush()
            msg = (
                f"🔔 Friendly Reminder: Your {plan_name} plan expires in about {hours_left} hour(s) "
                f"({exp.strftime('%Y-%m-%d %H:%M UTC')}).\n"
                "Renew via /plans so your daily message limit and VIP perks continue without interruption!"
            )
            try:
                ok = await notify_telegram_user(
                    app_state,
                    db,
                    user_id=sub.user_id,
                    preferred_bot_key="support",
                    fallback_chat_id=None,
                    text=msg,
                )
                if ok:
                    reminders_sent += 1
            except Exception as exc:
                logger.debug("24h reminder notify failed for %s: %s", sub.user_id, redact_secrets(str(exc)))

    return {"reminders_sent": reminders_sent, "downgraded": downgraded}


async def subscription_scheduler_loop(app_state: Any, interval_seconds: int = 900) -> None:
    """Periodic background loop checking subscription reminders & expirations safely."""
    await asyncio.sleep(15)
    while True:
        try:
            with session_scope() as db:
                stats = await process_subscription_lifecycle_once(app_state, db)
            if stats["reminders_sent"] or stats["downgraded"]:
                logger.info(
                    "Subscription scheduler pass: reminders=%d, downgraded=%d",
                    stats["reminders_sent"],
                    stats["downgraded"],
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Subscription scheduler error: %s", redact_secrets(str(exc)))
        await asyncio.sleep(max(60, int(interval_seconds)))
