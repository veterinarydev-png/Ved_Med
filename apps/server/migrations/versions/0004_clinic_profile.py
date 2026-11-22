"""Add editable singleton clinic profile.

Revision ID: 0004_clinic_profile
Revises: 0003_user_profile_photos
Create Date: 2026-11-21
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0004_clinic_profile"
down_revision = "0003_user_profile_photos"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if inspect(bind).has_table("clinic_profile"):
        return
    op.create_table(
        "clinic_profile",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("phone", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("email", sa.String(length=160), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("license_number", sa.String(length=100), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="EGP"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_clinic_profile_singleton"),
    )


def downgrade():
    bind = op.get_bind()
    if inspect(bind).has_table("clinic_profile"):
        op.drop_table("clinic_profile")
