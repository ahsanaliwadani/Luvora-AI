"""Add training_documents, training_chunks, subscription_orders, promo_codes, and support_tickets tables.

Revision ID: 0004_training_sub_support
Revises: 0003_two_bots_isolation
Create Date: 2026-12-26
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0004_training_sub_support"
down_revision = "0003_two_bots_isolation"
branch_labels = None
depends_on = None


def _existing_tables() -> set[str]:
    bind = op.get_bind()
    return set(sa.inspect(bind).get_table_names())


def upgrade() -> None:
    tables = _existing_tables()

    if "training_documents" not in tables:
        op.create_table(
            "training_documents",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("title", sa.String(140), nullable=False),
            sa.Column("filename", sa.String(180), nullable=False),
            sa.Column("bot_key", sa.String(32), nullable=False, server_default="all"),
            sa.Column("category", sa.String(32), nullable=False, server_default="dialogue"),
            sa.Column("file_size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("priority", sa.Integer(), nullable=False, server_default="5"),
            sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("raw_preview", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_training_docs_bot_enabled", "training_documents", ["bot_key", "is_enabled"])

    if "training_chunks" not in tables:
        op.create_table(
            "training_chunks",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("document_id", sa.String(36), sa.ForeignKey("training_documents.id", ondelete="CASCADE"), nullable=False),
            sa.Column("bot_key", sa.String(36), nullable=False, server_default="all"),
            sa.Column("chunk_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("user_prompt", sa.Text(), nullable=False, server_default=""),
            sa.Column("assistant_reply", sa.Text(), nullable=False, server_default=""),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("keywords", sa.Text(), nullable=False, server_default=""),
            sa.Column("hit_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_training_chunks_doc", "training_chunks", ["document_id"])
        op.create_index("ix_training_chunks_bot_enabled", "training_chunks", ["bot_key", "is_enabled"])

    if "subscription_orders" not in tables:
        op.create_table(
            "subscription_orders",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("bot_key", sa.String(32), nullable=False, server_default="support"),
            sa.Column("telegram_chat_id", sa.Integer(), nullable=True),
            sa.Column("plan_code", sa.String(32), nullable=False, server_default="premium"),
            sa.Column("duration_days", sa.Integer(), nullable=False, server_default="30"),
            sa.Column("payment_method", sa.String(48), nullable=False, server_default="manual"),
            sa.Column("payment_reference", sa.String(255), nullable=False, server_default=""),
            sa.Column("amount_label", sa.String(64), nullable=False, server_default=""),
            sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
            sa.Column("admin_note", sa.Text(), nullable=False, server_default=""),
            sa.Column("reviewed_by", sa.String(36), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_sub_orders_status_created", "subscription_orders", ["status", "created_at"])

    if "promo_codes" not in tables:
        op.create_table(
            "promo_codes",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("code", sa.String(48), unique=True, nullable=False),
            sa.Column("reward_type", sa.String(24), nullable=False, server_default="plan_days"),
            sa.Column("plan_code", sa.String(32), nullable=False, server_default="premium"),
            sa.Column("days", sa.Integer(), nullable=False, server_default="30"),
            sa.Column("credits_amount", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("max_uses", sa.Integer(), nullable=False, server_default="25"),
            sa.Column("used_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("note", sa.String(180), nullable=False, server_default=""),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )

    if "support_tickets" not in tables:
        op.create_table(
            "support_tickets",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("bot_key", sa.String(32), nullable=False, server_default="support"),
            sa.Column("telegram_chat_id", sa.Integer(), nullable=True),
            sa.Column("subject", sa.String(120), nullable=False, server_default="General Support"),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("status", sa.String(24), nullable=False, server_default="open"),
            sa.Column("admin_reply", sa.Text(), nullable=False, server_default=""),
            sa.Column("replied_by", sa.String(36), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_support_tickets_status_created", "support_tickets", ["status", "created_at"])


def downgrade() -> None:
    tables = _existing_tables()
    for tbl in ("support_tickets", "promo_codes", "subscription_orders", "training_chunks", "training_documents"):
        if tbl in tables:
            op.drop_table(tbl)
