"""Add bot_key and memory namespace columns for independent Alina and Ryan bots.

Revision ID: 0003_two_bots_isolation
Revises: 0002_affection_roleplay
Create Date: 2026-12-26
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_two_bots_isolation"
down_revision = "0002_affection_roleplay"
branch_labels = None
depends_on = None


def _existing_columns(table_name: str) -> set[str]:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if table_name not in inspector.get_table_names():
        return set()
    return {col["name"] for col in inspector.get_columns(table_name)}


def _existing_unique_names(table_name: str) -> set[str]:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if table_name not in inspector.get_table_names():
        return set()
    return {uc["name"] for uc in inspector.get_unique_constraints(table_name) if uc.get("name")}


def _existing_index_names(table_name: str) -> set[str]:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if table_name not in inspector.get_table_names():
        return set()
    return {ix["name"] for ix in inspector.get_indexes(table_name) if ix.get("name")}


def upgrade() -> None:
    conv_cols = _existing_columns("conversations")
    conv_ucs = _existing_unique_names("conversations")
    conv_ix = _existing_index_names("conversations")
    with op.batch_alter_table("conversations", recreate="always") as batch:
        if "bot_key" not in conv_cols:
            batch.add_column(sa.Column("bot_key", sa.String(32), nullable=False, server_default="default"))
        if "uq_conversation_user_character" in conv_ucs:
            batch.drop_constraint("uq_conversation_user_character", type_="unique")
        if "uq_conversation_user_char_bot" not in conv_ucs:
            batch.create_unique_constraint("uq_conversation_user_char_bot", ["user_id", "character_id", "bot_key"])
        if "ix_conversations_bot_key" not in conv_ix:
            batch.create_index("ix_conversations_bot_key", ["bot_key"])

    msg_cols = _existing_columns("messages")
    msg_ix = _existing_index_names("messages")
    with op.batch_alter_table("messages") as batch:
        if "bot_key" not in msg_cols:
            batch.add_column(sa.Column("bot_key", sa.String(32), nullable=False, server_default="default"))
        if "ix_messages_bot_key" not in msg_ix:
            batch.create_index("ix_messages_bot_key", ["bot_key"])

    mem_cols = _existing_columns("memories")
    mem_ix = _existing_index_names("memories")
    with op.batch_alter_table("memories") as batch:
        if "bot_key" not in mem_cols:
            batch.add_column(sa.Column("bot_key", sa.String(32), nullable=False, server_default="default"))
        if "namespace" not in mem_cols:
            batch.add_column(sa.Column("namespace", sa.String(128), nullable=False, server_default=""))
        if "ix_memories_bot_key" not in mem_ix:
            batch.create_index("ix_memories_bot_key", ["bot_key"])
        if "ix_memories_namespace" not in mem_ix:
            batch.create_index("ix_memories_namespace", ["namespace"])


def downgrade() -> None:
    mem_cols = _existing_columns("memories")
    with op.batch_alter_table("memories") as batch:
        if "namespace" in mem_cols:
            batch.drop_column("namespace")
        if "bot_key" in mem_cols:
            batch.drop_column("bot_key")

    msg_cols = _existing_columns("messages")
    with op.batch_alter_table("messages") as batch:
        if "bot_key" in msg_cols:
            batch.drop_column("bot_key")

    conv_cols = _existing_columns("conversations")
    conv_ucs = _existing_unique_names("conversations")
    with op.batch_alter_table("conversations", recreate="always") as batch:
        if "uq_conversation_user_char_bot" in conv_ucs:
            batch.drop_constraint("uq_conversation_user_char_bot", type_="unique")
        if "bot_key" in conv_cols:
            batch.drop_column("bot_key")
        batch.create_unique_constraint("uq_conversation_user_character", ["user_id", "character_id"])
