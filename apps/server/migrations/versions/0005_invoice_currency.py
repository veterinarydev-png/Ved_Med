"""Snapshot currency on every invoice and backfill legacy invoices.

Revision ID: 0005_invoice_currency
Revises: 0004_clinic_profile
Create Date: 2026-11-21
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect, text

from app.config import LEGACY_CURRENCY

revision = "0005_invoice_currency"
down_revision = "0004_clinic_profile"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if not inspect(bind).has_table("invoices"):
        return
    columns = {column["name"] for column in inspect(bind).get_columns("invoices")}
    if "currency" in columns:
        return
    op.add_column("invoices", sa.Column("currency", sa.String(length=3), nullable=True))
    fallback = (LEGACY_CURRENCY or "EGP").strip().upper()[:3] or "EGP"
    bind.execute(
        text("""
            UPDATE invoices
            SET currency = COALESCE(
                (SELECT currency FROM clinic_profile WHERE id = 1),
                :fallback_currency
            )
            WHERE currency IS NULL
        """),
        {"fallback_currency": fallback},
    )
    with op.batch_alter_table("invoices") as batch_op:
        batch_op.alter_column("currency", existing_type=sa.String(length=3), nullable=False)


def downgrade():
    bind = op.get_bind()
    if inspect(bind).has_table("invoices"):
        columns = {column["name"] for column in inspect(bind).get_columns("invoices")}
        if "currency" in columns:
            op.drop_column("invoices", "currency")
