"""Protect anesthesia records from visit deletion.

Revision ID: 0014_restrict_anesthesia_visit
Revises: 0013_primary_admin_policy
"""
from alembic import op

from app.database import SQLITE_VISIT_ANESTHESIA_GUARD

revision = "0014_restrict_anesthesia_visit"
down_revision = "0013_primary_admin_policy"
branch_labels = None
depends_on = None


def _replace_visit_foreign_key(ondelete):
    name = "anesthesia_records_visit_id_fkey"
    op.drop_constraint(name, "anesthesia_records", type_="foreignkey")
    op.create_foreign_key(name, "anesthesia_records", "visits", ["visit_id"], ["id"], ondelete=ondelete)


def upgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        _replace_visit_foreign_key("RESTRICT")
    elif dialect == "sqlite":
        op.execute(SQLITE_VISIT_ANESTHESIA_GUARD)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        _replace_visit_foreign_key("CASCADE")
    elif dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS visit_anesthesia_no_delete")
