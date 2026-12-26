"""Add affection meters, dynamic relationship modes, emotional mood tracking, and intimate backstories.

Revision ID: 0002_affection_roleplay
Revises: 0001_initial
Create Date: 2026-12-26
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_affection_roleplay"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def _existing_columns(table_name: str) -> set[str]:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if table_name not in inspector.get_table_names():
        return set()
    return {col["name"] for col in inspector.get_columns(table_name)}


def upgrade() -> None:
    char_cols = _existing_columns("characters")
    with op.batch_alter_table("characters") as batch:
        if "gender" not in char_cols:
            batch.add_column(sa.Column("gender", sa.String(16), nullable=False, server_default="female"))
        if "backstory" not in char_cols:
            batch.add_column(sa.Column("backstory", sa.Text(), nullable=False, server_default=""))
        if "affection_style" not in char_cols:
            batch.add_column(
                sa.Column(
                    "affection_style",
                    sa.String(200),
                    nullable=False,
                    server_default="warm, attentive & playfully teasing",
                )
            )
        if "default_dynamic" not in char_cols:
            batch.add_column(sa.Column("default_dynamic", sa.String(24), nullable=False, server_default="romantic"))
        if "mood_tags" not in char_cols:
            batch.add_column(
                sa.Column(
                    "mood_tags",
                    sa.String(255),
                    nullable=False,
                    server_default="warm, affectionate, teasing, caring",
                )
            )

    user_cols = _existing_columns("users")
    with op.batch_alter_table("users") as batch:
        if "default_relationship_mode" not in user_cols:
            batch.add_column(
                sa.Column("default_relationship_mode", sa.String(24), nullable=False, server_default="romantic")
            )

    conv_cols = _existing_columns("conversations")
    with op.batch_alter_table("conversations") as batch:
        if "dynamic_mode" not in conv_cols:
            batch.add_column(sa.Column("dynamic_mode", sa.String(24), nullable=False, server_default="romantic"))
        if "affection_score" not in conv_cols:
            batch.add_column(sa.Column("affection_score", sa.Integer(), nullable=False, server_default="20"))
        if "affection_stage" not in conv_cols:
            batch.add_column(sa.Column("affection_stage", sa.String(32), nullable=False, server_default="Spark"))
        if "current_mood" not in conv_cols:
            batch.add_column(sa.Column("current_mood", sa.String(32), nullable=False, server_default="warm"))
        if "custom_backstory" not in conv_cols:
            batch.add_column(sa.Column("custom_backstory", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("conversations") as batch:
        for col in ("custom_backstory", "current_mood", "affection_stage", "affection_score", "dynamic_mode"):
            batch.drop_column(col)

    with op.batch_alter_table("users") as batch:
        batch.drop_column("default_relationship_mode")

    with op.batch_alter_table("characters") as batch:
        for col in ("mood_tags", "default_dynamic", "affection_style", "backstory", "gender"):
            batch.drop_column(col)
