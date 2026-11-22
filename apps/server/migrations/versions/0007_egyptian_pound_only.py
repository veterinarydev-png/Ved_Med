"""Lock clinic finance to Egyptian Pound without relabeling old foreign invoices.

Revision ID: 0007_egyptian_pound_only
Revises: 0006_invoice_clinic_snapshot
Create Date: 2026-11-22
"""
from alembic import op
from sqlalchemy import inspect, text

revision = "0007_egyptian_pound_only"
down_revision = "0006_invoice_clinic_snapshot"
branch_labels = None
depends_on = None


def _check_exists(bind, table_name: str, constraint_name: str) -> bool:
    return any(
        item.get("name") == constraint_name
        for item in inspect(bind).get_check_constraints(table_name)
    )


def upgrade():
    bind = op.get_bind()
    inspector = inspect(bind)

    if inspector.has_table("invoices"):
        invoice_columns = {column["name"] for column in inspector.get_columns("invoices")}
        if "currency" in invoice_columns:
            foreign_invoice_count = bind.execute(
                text("SELECT COUNT(*) FROM invoices WHERE currency IS NULL OR UPPER(currency) <> 'EGP'")
            ).scalar_one()
            if foreign_invoice_count:
                raise RuntimeError(
                    f"Vet med EGP-only migration stopped: found {foreign_invoice_count} invoice(s) "
                    "recorded in a non-EGP currency. No amounts or currency labels were changed. "
                    "Back up the database, reconcile those invoices using documented historical "
                    "exchange rates, then rerun the migration."
                )
            if not _check_exists(bind, "invoices", "ck_invoice_currency_egp"):
                with op.batch_alter_table("invoices") as batch_op:
                    batch_op.create_check_constraint("ck_invoice_currency_egp", "currency = 'EGP'")

    if inspector.has_table("clinic_profile"):
        clinic_columns = {column["name"] for column in inspector.get_columns("clinic_profile")}
        if "currency" in clinic_columns:
            # This profile value is a current preference, not an issued monetary record.
            # Once all invoice snapshots are confirmed EGP, it is safe to pin it to EGP.
            bind.execute(text("UPDATE clinic_profile SET currency = 'EGP' WHERE currency <> 'EGP' OR currency IS NULL"))
            if not _check_exists(bind, "clinic_profile", "ck_clinic_profile_currency_egp"):
                with op.batch_alter_table("clinic_profile") as batch_op:
                    batch_op.create_check_constraint(
                        "ck_clinic_profile_currency_egp", "currency = 'EGP'"
                    )


def downgrade():
    bind = op.get_bind()
    inspector = inspect(bind)
    if inspector.has_table("clinic_profile") and _check_exists(bind, "clinic_profile", "ck_clinic_profile_currency_egp"):
        with op.batch_alter_table("clinic_profile") as batch_op:
            batch_op.drop_constraint("ck_clinic_profile_currency_egp", type_="check")
    if inspector.has_table("invoices") and _check_exists(bind, "invoices", "ck_invoice_currency_egp"):
        with op.batch_alter_table("invoices") as batch_op:
            batch_op.drop_constraint("ck_invoice_currency_egp", type_="check")
