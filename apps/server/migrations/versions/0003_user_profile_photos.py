"""Add profile photos for staff users.

Revision ID: 0003_user_profile_photos
Revises: 0002_profile_photos
Create Date: 2026-11-21
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0003_user_profile_photos"
down_revision = "0002_profile_photos"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if inspect(bind).has_table("user_profile_photos"):
        return
    op.create_table(
        "user_profile_photos",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("stored_name", sa.String(length=255), nullable=False, unique=True),
        sa.Column("content_type", sa.String(length=40), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.UniqueConstraint("user_id", name="uq_user_profile_photo_user"),
    )
    op.create_index("ix_user_profile_photos_user_id", "user_profile_photos", ["user_id"])


def downgrade():
    bind = op.get_bind()
    if inspect(bind).has_table("user_profile_photos"):
        op.drop_table("user_profile_photos")
