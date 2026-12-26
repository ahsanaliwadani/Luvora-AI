"""Initial Luvora AI database schema (SQLite & PostgreSQL compatible).

Revision ID: 0001_initial
Revises: None
Create Date: 2026-12-25
"""

from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "characters",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("slug", sa.String(48), nullable=False, unique=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("tagline", sa.String(140), default=""),
        sa.Column("avatar_url", sa.String(255), default=""),
        sa.Column("description", sa.Text(), default=""),
        sa.Column("personality", sa.Text(), default=""),
        sa.Column("speaking_style", sa.Text(), default=""),
        sa.Column("interests", sa.Text(), default=""),
        sa.Column("language_preferences", sa.String(120), default="en,ur,roman_ur"),
        sa.Column("system_instructions", sa.Text(), nullable=False),
        sa.Column("welcome_message", sa.Text(), nullable=False),
        sa.Column("example_conversations", sa.Text(), default="[]"),
        sa.Column("is_enabled", sa.Boolean(), default=True),
        sa.Column("tier", sa.String(16), default="free"),
        sa.Column("sort_order", sa.Integer(), default=0),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_characters_slug", "characters", ["slug"])
    op.create_index("ix_characters_is_enabled", "characters", ["is_enabled"])

    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("display_name", sa.String(120), default=""),
        sa.Column("preferred_nickname", sa.String(80), default=""),
        sa.Column("preferred_language", sa.String(16), default="auto"),
        sa.Column("response_mode", sa.String(16), default="normal"),
        sa.Column("communication_style", sa.String(64), default="friendly"),
        sa.Column("memory_enabled", sa.Boolean(), default=True),
        sa.Column("status", sa.String(24), default="active"),
        sa.Column("status_reason", sa.String(255), default=""),
        sa.Column("selected_character_id", sa.String(36), sa.ForeignKey("characters.id", ondelete="SET NULL"), nullable=True),
        sa.Column("credit_balance", sa.BigInteger(), default=0),
        sa.Column("privacy_accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("last_active_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_users_status", "users", ["status"])
    op.create_index("ix_users_last_active_at", "users", ["last_active_at"])

    op.create_table(
        "telegram_accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False, unique=True),
        sa.Column("username", sa.String(64), nullable=True),
        sa.Column("first_name", sa.String(120), default=""),
        sa.Column("last_name", sa.String(120), default=""),
        sa.Column("language_code", sa.String(16), nullable=True),
        sa.Column("is_bot", sa.Boolean(), default=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_telegram_accounts_tg_id", "telegram_accounts", ["telegram_user_id"])

    op.create_table(
        "whatsapp_accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("wa_id_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("linked_at", sa.DateTime(timezone=True)),
        sa.Column("active", sa.Boolean(), default=False),
    )

    op.create_table(
        "user_preferences",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("character_id", sa.String(36), sa.ForeignKey("characters.id", ondelete="CASCADE"), nullable=True),
        sa.Column("pref_key", sa.String(64), nullable=False),
        sa.Column("pref_value", sa.Text(), default=""),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("user_id", "character_id", "pref_key", name="uq_user_char_pref"),
    )

    op.create_table(
        "conversations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("character_id", sa.String(36), sa.ForeignKey("characters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel", sa.String(24), default="telegram"),
        sa.Column("message_count", sa.Integer(), default=0),
        sa.Column("detected_language", sa.String(16), default="en"),
        sa.Column("is_flagged", sa.Boolean(), default=False),
        sa.Column("flag_reason", sa.String(255), default=""),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("user_id", "character_id", name="uq_conversation_user_character"),
    )

    op.create_table(
        "messages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("character_id", sa.String(36), sa.ForeignKey("characters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("language", sa.String(16), default="en"),
        sa.Column("model_name", sa.String(96), default=""),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("token_estimate", sa.Integer(), default=0),
        sa.Column("inference_failed", sa.Boolean(), default=False),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_messages_conv_created", "messages", ["conversation_id", "created_at"])

    op.create_table(
        "memories",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("character_id", sa.String(36), sa.ForeignKey("characters.id", ondelete="CASCADE"), nullable=True),
        sa.Column("category", sa.String(32), default="preference"),
        sa.Column("memory_key", sa.String(80), nullable=False),
        sa.Column("memory_value", sa.Text(), nullable=False),
        sa.Column("source", sa.String(24), default="user"),
        sa.Column("confidence", sa.Float(), default=0.8),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_memories_user_char_cat", "memories", ["user_id", "character_id", "category"])

    op.create_table(
        "conversation_summaries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("character_id", sa.String(36), sa.ForeignKey("characters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("summary_text", sa.Text(), nullable=False),
        sa.Column("covered_messages_count", sa.Integer(), default=0),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "plans",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("code", sa.String(32), nullable=False, unique=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.Text(), default=""),
        sa.Column("daily_message_limit", sa.Integer(), default=25),
        sa.Column("context_message_limit", sa.Integer(), default=8),
        sa.Column("memory_item_limit", sa.Integer(), default=20),
        sa.Column("allow_premium_characters", sa.Boolean(), default=False),
        sa.Column("monthly_credits", sa.Integer(), default=0),
        sa.Column("price_usd_cents", sa.Integer(), default=0),
        sa.Column("is_active", sa.Boolean(), default=True),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "subscriptions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("plans.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", sa.String(24), default="active"),
        sa.Column("provider", sa.String(32), default="manual"),
        sa.Column("external_ref", sa.String(128), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "admin_users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False, unique=True),
        sa.Column("email", sa.String(160), default=""),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(24), default="admin"),
        sa.Column("is_active", sa.Boolean(), default=True),
        sa.Column("failed_login_attempts", sa.Integer(), default=0),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "admin_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("admin_id", sa.String(36), sa.ForeignKey("admin_users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("csrf_token", sa.String(128), nullable=False),
        sa.Column("ip_address", sa.String(64), default=""),
        sa.Column("user_agent", sa.String(255), default=""),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "credit_transactions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("balance_after", sa.BigInteger(), nullable=False),
        sa.Column("tx_type", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("actor_admin_id", sa.String(36), sa.ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reference_id", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "usage_records",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("usage_date", sa.Date(), nullable=False),
        sa.Column("messages_sent", sa.Integer(), default=0),
        sa.Column("messages_failed", sa.Integer(), default=0),
        sa.Column("tokens_estimated", sa.Integer(), default=0),
        sa.Column("total_latency_ms", sa.BigInteger(), default=0),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("user_id", "usage_date", name="uq_usage_user_date"),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_type", sa.String(24), default="admin"),
        sa.Column("actor_id", sa.String(64), default=""),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("target_type", sa.String(48), default=""),
        sa.Column("target_id", sa.String(64), default=""),
        sa.Column("details_json", sa.Text(), default="{}"),
        sa.Column("ip_address", sa.String(64), default=""),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "system_settings",
        sa.Column("key", sa.String(96), primary_key=True),
        sa.Column("value_json", sa.Text(), default="{}"),
        sa.Column("category", sa.String(48), default="general"),
        sa.Column("description", sa.String(255), default=""),
        sa.Column("is_secret", sa.Boolean(), default=False),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    for table in (
        "system_settings",
        "audit_logs",
        "usage_records",
        "credit_transactions",
        "admin_sessions",
        "admin_users",
        "subscriptions",
        "plans",
        "conversation_summaries",
        "memories",
        "messages",
        "conversations",
        "user_preferences",
        "whatsapp_accounts",
        "telegram_accounts",
        "users",
        "characters",
    ):
        op.drop_table(table)
