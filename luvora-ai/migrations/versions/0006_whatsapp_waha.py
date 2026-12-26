"""Add whatsapp_phone column on users for unified Telegram + WhatsApp accounts and shared VIP subscriptions.

Revision ID: 0006_whatsapp_waha
Revises: 0005_pillar2_pillar3_upgrade
Create Date: 2026-12-26
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0006_whatsapp_waha"
down_revision = "0005_pillar2_pillar3_upgrade"
branch_labels = None
depends_on = None


def _cols(table: str) -> set[str]:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if table not in insp.get_table_names():
        return set()
    return {col["name"] for col in insp.get_columns(table)}


def _indexes(table: str) -> set[str]:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if table not in insp.get_table_names():
        return set()
    return {idx["name"] for idx in insp.get_indexes(table)}


def upgrade() -> None:
    cols = _cols("users")
    if cols and "whatsapp_phone" not in cols:
        with op.batch_alter_table("users") as batch_op:
            batch_op.add_column(sa.Column("whatsapp_phone", sa.String(64), nullable=True))
    idxs = _indexes("users")
    if "ix_users_whatsapp_phone" not in idxs:
        op.create_index("ix_users_whatsapp_phone", "users", ["whatsapp_phone"], unique=True)


def downgrade() -> None:
    idxs = _indexes("users")
    if "ix_users_whatsapp_phone" in idxs:
        op.drop_index("ix_users_whatsapp_phone", table_name="users")
    cols = _cols("users")
    if "whatsapp_phone" in cols:
        with op.batch_alter_table("users") as batch_op:
            batch_op.drop_column("whatsapp_phone")
