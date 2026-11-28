"""Add a single primary administrator and first-login password enforcement.

Revision ID: 0013_primary_admin_password_policy
Revises: 0012_inventory_unit_conversions
Create Date: 2026-11-28
"""
from alembic import op
import sqlalchemy as sa


revision = "0013_primary_admin_password_policy"
down_revision = "0012_inventory_unit_conversions"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users",
        sa.Column("is_primary_admin", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("must_change_password", sa.Boolean(), server_default=sa.false(), nullable=False),
    )

    # Preserve existing access: the oldest current administrator becomes the
    # single primary administrator; all existing users keep their current login.
    op.execute(
        sa.text(
            "UPDATE users SET is_primary_admin = TRUE "
            "WHERE id = ("
            "SELECT id FROM users WHERE is_admin = TRUE AND is_active = TRUE "
            "ORDER BY created_at ASC, id ASC LIMIT 1"
            ")"
        )
    )

    op.create_index(
        "uq_users_single_primary_admin",
        "users",
        ["is_primary_admin"],
        unique=True,
        postgresql_where=sa.text("is_primary_admin IS TRUE"),
        sqlite_where=sa.text("is_primary_admin = 1"),
    )


def downgrade():
    op.drop_index("uq_users_single_primary_admin", table_name="users")
    op.drop_column("users", "must_change_password")
    op.drop_column("users", "is_primary_admin")
