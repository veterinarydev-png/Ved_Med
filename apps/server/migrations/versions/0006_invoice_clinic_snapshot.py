"""Snapshot clinic identity on every invoice for historical receipts.

Revision ID: 0006_invoice_clinic_snapshot
Revises: 0005_invoice_currency
Create Date: 2026-11-21
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect, text

from app.config import CLINIC_NAME

revision = "0006_invoice_clinic_snapshot"
down_revision = "0005_invoice_currency"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if not inspect(bind).has_table("invoices"):
        return
    columns = {column["name"] for column in inspect(bind).get_columns("invoices")}
    additions = [
        ("clinic_name", sa.String(length=180), False),
        ("clinic_phone", sa.String(length=40), False),
        ("clinic_email", sa.String(length=160), True),
        ("clinic_address", sa.Text(), True),
        ("clinic_license_number", sa.String(length=100), True),
    ]
    missing = [(name, col_type, nullable) for name, col_type, nullable in additions if name not in columns]
    if not missing:
        return
    for name, col_type, _nullable in missing:
        op.add_column("invoices", sa.Column(name, col_type, nullable=True))
    bind.execute(
        text("""
            UPDATE invoices SET
                clinic_name = COALESCE((SELECT name FROM clinic_profile WHERE id = 1), :fallback_name),
                clinic_phone = COALESCE((SELECT phone FROM clinic_profile WHERE id = 1), ''),
                clinic_email = (SELECT email FROM clinic_profile WHERE id = 1),
                clinic_address = (SELECT address FROM clinic_profile WHERE id = 1),
                clinic_license_number = (SELECT license_number FROM clinic_profile WHERE id = 1)
        """),
        {"fallback_name": (CLINIC_NAME or "Vet med Veterinary Clinic")[:180]},
    )
    with op.batch_alter_table("invoices") as batch_op:
        for name, col_type, nullable in missing:
            if not nullable:
                batch_op.alter_column(name, existing_type=col_type, nullable=False)


def downgrade():
    bind = op.get_bind()
    if not inspect(bind).has_table("invoices"):
        return
    columns = {column["name"] for column in inspect(bind).get_columns("invoices")}
    with op.batch_alter_table("invoices") as batch_op:
        for name in ("clinic_license_number", "clinic_address", "clinic_email", "clinic_phone", "clinic_name"):
            if name in columns:
                batch_op.drop_column(name)
