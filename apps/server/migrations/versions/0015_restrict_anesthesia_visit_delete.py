"""Prevent deleting visits that still have anesthesia records.

Revision ID: 0015_restrict_anesthesia_visit
Revises: 0014_invoice_inventory_posting
"""
from alembic import op

from app.database import SQLITE_VISIT_ANESTHESIA_GUARD

revision = "0015_restrict_anesthesia_visit"
down_revision = "0014_invoice_inventory_posting"
branch_labels = None
depends_on = None


def upgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.drop_constraint(
            "anesthesia_records_visit_id_fkey",
            "anesthesia_records",
            type_="foreignkey",
        )
        op.create_foreign_key(
            "anesthesia_records_visit_id_fkey",
            "anesthesia_records",
            "visits",
            ["visit_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    elif dialect == "sqlite":
        op.execute(SQLITE_VISIT_ANESTHESIA_GUARD)


def downgrade():
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.drop_constraint(
            "anesthesia_records_visit_id_fkey",
            "anesthesia_records",
            type_="foreignkey",
        )
        op.create_foreign_key(
            "anesthesia_records_visit_id_fkey",
            "anesthesia_records",
            "visits",
            ["visit_id"],
            ["id"],
            ondelete="CASCADE",
        )
    elif dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS visit_anesthesia_no_delete")
