"""Add Pillar 2 & Pillar 3 columns for payment proofs, PKR pricing, coupons, expiry reminders, bonus messages, and referrals.

Revision ID: 0005_pillar2_pillar3_upgrade
Revises: 0004_training_sub_support
Create Date: 2026-12-26
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0005_pillar2_pillar3_upgrade"
down_revision = "0004_training_sub_support"
branch_labels = None
depends_on = None


def _cols(table: str) -> set[str]:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if table not in insp.get_table_names():
        return set()
    return {col["name"] for col in insp.get_columns(table)}


def _add_if_missing(table: str, column: sa.Column) -> None:
    cols = _cols(table)
    if cols and column.name not in cols:
        with op.batch_alter_table(table) as batch_op:
            batch_op.add_column(column)


def upgrade() -> None:
    _add_if_missing("plans", sa.Column("price_pkr", sa.Integer(), nullable=False, server_default="0"))
    _add_if_missing("plans", sa.Column("duration_days", sa.Integer(), nullable=False, server_default="30"))
    _add_if_missing("plans", sa.Column("perks_text", sa.Text(), nullable=False, server_default=""))

    _add_if_missing("subscriptions", sa.Column("reminder_24h_sent_at", sa.DateTime(timezone=True), nullable=True))
    _add_if_missing("subscriptions", sa.Column("bonus_messages", sa.Integer(), nullable=False, server_default="0"))

    _add_if_missing("subscription_orders", sa.Column("proof_image_path", sa.String(255), nullable=False, server_default=""))
    _add_if_missing("subscription_orders", sa.Column("amount_pkr", sa.Integer(), nullable=False, server_default="0"))
    _add_if_missing("subscription_orders", sa.Column("amount_usd_cents", sa.Integer(), nullable=False, server_default="0"))
    _add_if_missing("subscription_orders", sa.Column("coupon_code", sa.String(48), nullable=False, server_default=""))
    _add_if_missing("subscription_orders", sa.Column("discount_applied", sa.String(80), nullable=False, server_default=""))

    _add_if_missing("promo_codes", sa.Column("discount_type", sa.String(24), nullable=False, server_default="none"))
    _add_if_missing("promo_codes", sa.Column("discount_value", sa.Integer(), nullable=False, server_default="0"))

    _add_if_missing("users", sa.Column("referral_count", sa.Integer(), nullable=False, server_default="0"))
    _add_if_missing("users", sa.Column("referred_by_id", sa.String(36), nullable=True))


def downgrade() -> None:
    for table, col_names in (
        ("users", ("referred_by_id", "referral_count")),
        ("promo_codes", ("discount_value", "discount_type")),
        ("subscription_orders", ("discount_applied", "coupon_code", "amount_usd_cents", "amount_pkr", "proof_image_path")),
        ("subscriptions", ("bonus_messages", "reminder_24h_sent_at")),
        ("plans", ("perks_text", "duration_days", "price_pkr")),
    ):
        existing = _cols(table)
        to_drop = [c for c in col_names if c in existing]
        if to_drop:
            with op.batch_alter_table(table) as batch_op:
                for c in to_drop:
                    batch_op.drop_column(c)
