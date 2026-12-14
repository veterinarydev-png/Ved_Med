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
    op.create_check_constraint(
        "ck_users_staff_role",
        "users",
        "staff_role IN ('admin', 'doctor', 'reception', 'custom')",
    )


def downgrade():
    op.drop_constraint("ck_users_staff_role", "users", type_="check")
    op.drop_column("users", "staff_role")
