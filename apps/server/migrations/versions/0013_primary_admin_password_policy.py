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

INDEX_NAME = "uq_users_single_primary_admin"


def _user_columns(bind) -> set[str]:
    return {column["name"] for column in sa.inspect(bind).get_columns("users")}


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("users"):
        raise RuntimeError("Primary-administrator migration cannot continue: users table is missing")

    # The initial migration creates selected tables from the current ORM metadata.
    # On a fresh install that can mean these columns and the partial index already
    # exist before revision 0013 runs. Existing installations at 0012 do not have
    # them. Handle both layouts without duplicate-column/index failures.
    columns = _user_columns(bind)
    if "is_primary_admin" not in columns:
        op.add_column(
            "users",
            sa.Column("is_primary_admin", sa.Boolean(), server_default=sa.false(), nullable=False),
        )
    if "must_change_password" not in columns:
        op.add_column(
            "users",
            sa.Column("must_change_password", sa.Boolean(), server_default=sa.false(), nullable=False),
        )

    # Preserve an existing valid primary administrator (for local-first databases
    # whose ORM startup may already have applied this policy).
    primary = bind.execute(
        sa.text(
            "SELECT id, is_admin, is_active FROM users "
            "WHERE is_primary_admin = TRUE ORDER BY id LIMIT 2"
        )
    ).mappings().all()
    if len(primary) > 1:
        raise RuntimeError("Primary-administrator migration found more than one primary administrator")
    if primary:
        if not primary[0]["is_admin"] or not primary[0]["is_active"]:
            raise RuntimeError(
                "Primary-administrator migration found a disabled or non-administrator primary account"
            )
    else:
        user_count = bind.execute(sa.text("SELECT COUNT(*) FROM users")).scalar_one()
        active_admin_id = bind.execute(
            sa.text(
                "SELECT id FROM users WHERE is_admin = TRUE AND is_active = TRUE "
                "ORDER BY created_at ASC, id ASC LIMIT 1"
            )
        ).scalar_one_or_none()
        if user_count and active_admin_id is None:
            raise RuntimeError(
                "Primary-administrator migration stopped: users exist but no active administrator is available. "
                "Restore or reactivate an administrator before upgrading."
            )
        if active_admin_id is not None:
            bind.execute(
                sa.text("UPDATE users SET is_primary_admin = TRUE WHERE id = :user_id"),
                {"user_id": active_admin_id},
            )

    # A fresh database may already have the index because User.__table_args__
    # is included when the initial migration creates the users table.
    index_names = {index["name"] for index in sa.inspect(bind).get_indexes("users")}
    if INDEX_NAME not in index_names:
        op.create_index(
            INDEX_NAME,
            "users",
            ["is_primary_admin"],
            unique=True,
            postgresql_where=sa.text("is_primary_admin IS TRUE"),
            sqlite_where=sa.text("is_primary_admin = 1"),
        )


def downgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("users"):
        return
    index_names = {index["name"] for index in sa.inspect(bind).get_indexes("users")}
    if INDEX_NAME in index_names:
        op.drop_index(INDEX_NAME, table_name="users")
    columns = _user_columns(bind)
    if "must_change_password" in columns:
        op.drop_column("users", "must_change_password")
    if "is_primary_admin" in columns:
        op.drop_column("users", "is_primary_admin")
