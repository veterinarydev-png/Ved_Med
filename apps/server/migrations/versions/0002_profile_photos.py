"""Add owner and pet profile photos.

Revision ID: 0002_profile_photos
Revises: 0001_initial
Create Date: 2026-11-21
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0002_profile_photos"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    # 0001_initial currently creates the registered metadata in one pass. On a
    # fresh database that may already include this table; on a previously
    # migrated database, create it here.
    bind = op.get_bind()
    if inspect(bind).has_table("profile_photos"):
        return
    op.create_table(
        "profile_photos",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("owners.id", ondelete="CASCADE"), nullable=True),
        sa.Column("pet_id", sa.Integer(), sa.ForeignKey("pets.id", ondelete="CASCADE"), nullable=True),
        sa.Column("stored_name", sa.String(length=255), nullable=False, unique=True),
        sa.Column("content_type", sa.String(length=40), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.CheckConstraint(
            "(owner_id IS NOT NULL AND pet_id IS NULL) OR (owner_id IS NULL AND pet_id IS NOT NULL)",
            name="ck_profile_photo_single_parent",
        ),
        sa.UniqueConstraint("owner_id", name="uq_profile_photo_owner"),
        sa.UniqueConstraint("pet_id", name="uq_profile_photo_pet"),
    )
    op.create_index("ix_profile_photos_owner_id", "profile_photos", ["owner_id"])
    op.create_index("ix_profile_photos_pet_id", "profile_photos", ["pet_id"])


def downgrade():
    bind = op.get_bind()
    if inspect(bind).has_table("profile_photos"):
        op.drop_table("profile_photos")
