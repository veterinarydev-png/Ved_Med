"""Add immutable customer invoice stock return records.

Revision ID: 0021_invoice_stock_returns
Revises: 0020_sync_transport
"""
from alembic import op
import sqlalchemy as sa


revision = "0021_invoice_stock_returns"
down_revision = "0020_sync_transport"
branch_labels = None
depends_on = None


RETURN_TABLES = ("invoice_stock_returns", "invoice_stock_return_lines")


def _secure_cloud_tables(bind) -> None:
    if bind.dialect.name != "postgresql":
        return
    existing_roles = {
        row[0]
        for row in bind.execute(
            sa.text(
                "SELECT rolname FROM pg_roles "
                "WHERE rolname IN ('anon', 'authenticated')"
            )
        )
    }
    role_sql = ", ".join(
        role for role in ("anon", "authenticated") if role in existing_roles
    )
    for name in RETURN_TABLES:
        table = f'public."{name}"'
        op.execute(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM PUBLIC")
        if role_sql:
            op.execute(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM {role_sql}")
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS deny_direct_api_access ON {table}")
        if role_sql:
            op.execute(
                f"CREATE POLICY deny_direct_api_access ON {table} "
                f"FOR ALL TO {role_sql} USING (false) WITH CHECK (false)"
            )


def _create_append_only_guards(bind) -> None:
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql(
            "CREATE TRIGGER invoice_stock_returns_no_update BEFORE UPDATE ON invoice_stock_returns "
            "BEGIN SELECT RAISE(ABORT, 'invoice_stock_returns are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER invoice_stock_returns_no_delete BEFORE DELETE ON invoice_stock_returns "
            "BEGIN SELECT RAISE(ABORT, 'invoice_stock_returns are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER invoice_stock_return_lines_no_update BEFORE UPDATE ON invoice_stock_return_lines "
            "BEGIN SELECT RAISE(ABORT, 'invoice_stock_return_lines are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER invoice_stock_return_lines_no_delete BEFORE DELETE ON invoice_stock_return_lines "
            "BEGIN SELECT RAISE(ABORT, 'invoice_stock_return_lines are append-only'); END"
        )
    elif bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION vetmed_reject_invoice_stock_return_mutation()
            RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
            END;
            $$
            """
        )
        for name in RETURN_TABLES:
            op.execute(
                f"CREATE TRIGGER {name}_append_only "
                f"BEFORE UPDATE OR DELETE ON public.{name} "
                "FOR EACH ROW EXECUTE FUNCTION vetmed_reject_invoice_stock_return_mutation()"
            )


def upgrade():
    bind = op.get_bind()
    op.create_table(
        "invoice_stock_returns",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("return_code", sa.String(length=24), nullable=False),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("return_code", name="uq_invoice_stock_returns_code"),
        sa.UniqueConstraint("idempotency_key", name="uq_invoice_stock_returns_idempotency"),
        sa.CheckConstraint("length(trim(reason)) > 0", name="ck_invoice_stock_returns_reason"),
    )
    op.create_index("ix_invoice_stock_returns_invoice_id", "invoice_stock_returns", ["invoice_id"])
    op.create_table(
        "invoice_stock_return_lines",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("return_id", sa.Integer(), sa.ForeignKey("invoice_stock_returns.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("invoice_item_id", sa.Integer(), sa.ForeignKey("invoice_items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_movement_id", sa.Integer(), sa.ForeignKey("stock_movements.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("inventory_batches.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("condition", sa.String(length=32), nullable=False),
        sa.Column("disposition", sa.String(length=12), nullable=False),
        sa.Column("adjustment_id", sa.Integer(), sa.ForeignKey("inventory_adjustments.id", ondelete="RESTRICT"), nullable=True),
        sa.UniqueConstraint("return_id", "source_movement_id", name="uq_invoice_stock_return_movement"),
        sa.CheckConstraint("quantity > 0", name="ck_invoice_stock_return_line_quantity"),
        sa.CheckConstraint(
            "condition IN ('unopened_intact', 'opened_or_damaged', 'temperature_excursion', 'expired')",
            name="ck_invoice_stock_return_line_condition",
        ),
        sa.CheckConstraint(
            "disposition IN ('restock', 'quarantine', 'discard')",
            name="ck_invoice_stock_return_line_disposition",
        ),
        sa.CheckConstraint(
            "(disposition = 'restock' AND condition = 'unopened_intact' AND adjustment_id IS NOT NULL) OR "
            "(disposition IN ('quarantine', 'discard') AND adjustment_id IS NULL)",
            name="ck_invoice_stock_return_line_adjustment",
        ),
    )
    op.create_index("ix_invoice_stock_return_lines_return_id", "invoice_stock_return_lines", ["return_id"])
    op.create_index("ix_invoice_stock_return_lines_invoice_item_id", "invoice_stock_return_lines", ["invoice_item_id"])
    op.create_index("ix_invoice_stock_return_lines_batch_id", "invoice_stock_return_lines", ["batch_id"])
    op.create_index("ix_invoice_stock_return_lines_source_movement", "invoice_stock_return_lines", ["source_movement_id"])
    _create_append_only_guards(bind)
    _secure_cloud_tables(bind)


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for name in RETURN_TABLES:
            op.execute(f"DROP TRIGGER IF EXISTS {name}_append_only ON public.{name}")
        op.execute("DROP FUNCTION IF EXISTS vetmed_reject_invoice_stock_return_mutation()")
    elif bind.dialect.name == "sqlite":
        for name in RETURN_TABLES:
            for suffix in ("no_update", "no_delete"):
                bind.exec_driver_sql(f"DROP TRIGGER IF EXISTS {name}_{suffix}")
    op.drop_table("invoice_stock_return_lines")
    op.drop_table("invoice_stock_returns")
