"""Persist least-privilege staff role templates.

Revision ID: 0016_staff_user_roles
Revises: 0015_restrict_anesthesia_visit
"""
from alembic import op
import sqlalchemy as sa

revision = "0016_staff_user_roles"
down_revision = "0015_restrict_anesthesia_visit"
branch_labels = None
depends_on = None


def upgrade():
    dialect = op.get_bind().dialect.name
    op.add_column(
        "users",
        sa.Column(
            "staff_role",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'custom'"),
        ),
    )
    # Do not silently rewrite existing employee permissions. Existing non-admin
    # accounts are marked custom so their individually granted permissions remain.
    op.execute(
        "UPDATE users SET staff_role = CASE "
        "WHEN is_admin = true THEN 'admin' ELSE 'custom' END"
    )
    # PostgreSQL receives a native constraint. SQLite migration smoke uses
    # triggers because SQLite cannot ALTER TABLE ADD CONSTRAINT.
    if dialect == "sqlite":
        op.execute(
            "CREATE TRIGGER users_staff_role_insert_check "
            "BEFORE INSERT ON users WHEN NEW.staff_role NOT IN "
            "('admin', 'doctor', 'reception', 'custom') "
            "BEGIN SELECT RAISE(ABORT, 'invalid users.staff_role'); END"
        )
        op.execute(
            "CREATE TRIGGER users_staff_role_update_check "
            "BEFORE UPDATE OF staff_role ON users WHEN NEW.staff_role NOT IN "
            "('admin', 'doctor', 'reception', 'custom') "
            "BEGIN SELECT RAISE(ABORT, 'invalid users.staff_role'); END"
        )
    else:
        op.create_check_constraint(
            "ck_users_staff_role",
            "users",
            "staff_role IN ('admin', 'doctor', 'reception', 'custom')",
        )


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS users_staff_role_insert_check")
        op.execute("DROP TRIGGER IF EXISTS users_staff_role_update_check")
    else:
        op.drop_constraint("ck_users_staff_role", "users", type_="check")
    op.drop_column("users", "staff_role")
