"""ORM model exports so Alembic and SQLAlchemy metadata register every table."""

from app.models.admin import AdminSession, AdminUser, AuditLog, SystemSetting
from app.models.billing import CreditTransaction, Plan, Subscription, UsageRecord
from app.models.character import Character
from app.models.conversation import Conversation, ConversationSummary, MemoryRecord, Message
from app.models.support import PromoCode, SubscriptionOrder, SupportTicket
from app.models.training import TrainingChunk, TrainingDocument
from app.models.user import TelegramAccount, User, UserPreference, WhatsAppAccount

__all__ = [
    "User",
    "TelegramAccount",
    "WhatsAppAccount",
    "UserPreference",
    "Character",
    "Conversation",
    "Message",
    "MemoryRecord",
    "ConversationSummary",
    "Plan",
    "Subscription",
    "CreditTransaction",
    "UsageRecord",
    "SubscriptionOrder",
    "PromoCode",
    "SupportTicket",
    "TrainingDocument",
    "TrainingChunk",
    "AdminUser",
    "AdminSession",
    "AuditLog",
    "SystemSetting",
]
