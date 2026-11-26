"""Track supplier credit-note settlements in the EGP cashbook.

Revision ID: 0011_supplier_credit_settlements
Revises: 0010_supplier_returns
Create Date: 2026-11-24
"""
from alembic import op
import sqlalchemy as sa


revision = "0011_supplier_credit_settlements"
down_revision = "0010_supplier_returns"
branch_labels = None
depends_on = None


def _restore_cashbook_append_only(bind):
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql(
            "CREATE TRIGGER cashbook_entries_no_update BEFORE UPDATE ON cashbook_entries "
            "BEGIN SELECT RAISE(ABORT, 'cashbook_entries are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER cashbook_entries_no_delete BEFORE DELETE ON cashbook_entries "
            "BEGIN SELECT RAISE(ABORT, 'cashbook_entries are append-only'); END"
        )


def upgrade():
    bind = op.get_bind()

    # "partially_settled" is 17 characters; migration 0010 originally allocated
    # only 16. SQLite does not enforce VARCHAR length, while PostgreSQL does.
    if bind.dialect.name == "postgresql":
        op.alter_column(
            "supplier_returns",
            "status",
            existing_type=sa.String(length=16),
            type_=sa.String(length=24),
            existing_nullable=False,
        )

    # A supplier credit note may be collected in one or more instalments.
    # Each settlement is an immutable source record for one cashbook income row.
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("cashbook_entries", recreate="always") as batch:
            batch.drop_constraint("ck_cashbook_source_type", type_="check")
            batch.create_check_constraint(
                "ck_cashbook_source_type",
                "source_type IN ('payment', 'refund', 'expense', 'opening_balance', 'supplier_credit_settlement')",
            )
    elif bind.dialect.name == "postgresql":
        op.drop_constraint("ck_cashbook_source_type", "cashbook_entries", type_="check")
        op.create_check_constraint(
            "ck_cashbook_source_type",
            "cashbook_entries",
            "source_type IN ('payment', 'refund', 'expense', 'opening_balance', 'supplier_credit_settlement')",
        )

    op.create_table(
        "supplier_credit_settlements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "supplier_return_id",
            sa.Integer(),
            sa.ForeignKey("supplier_returns.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("method", sa.String(length=40), nullable=False),
        sa.Column("reference", sa.String(length=120), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_supplier_credit_settlement_amount"),
        sa.CheckConstraint(
            "method IN ('cash', 'card', 'bank_transfer', 'wallet')",
            name="ck_supplier_credit_settlement_method",
        ),
    )
    op.create_index(
        "ix_supplier_credit_settlements_return_id",
        "supplier_credit_settlements",
        ["supplier_return_id"],
    )

    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql(
            "CREATE TRIGGER supplier_returns_snapshot_no_update BEFORE UPDATE ON supplier_returns "
            "WHEN (NEW.return_code IS NOT OLD.return_code AND NOT (substr(OLD.return_code, 1, 8) = 'SRT-TMP-' "
            "AND NEW.return_code = 'SRT-' || printf('%06d', OLD.id))) "
            "OR NEW.supplier IS NOT OLD.supplier "
            "OR NEW.credit_note_number IS NOT OLD.credit_note_number "
            "OR NEW.reason IS NOT OLD.reason "
            "OR NEW.total_credit IS NOT OLD.total_credit "
            "OR NEW.created_by IS NOT OLD.created_by "
            "OR NEW.created_at IS NOT OLD.created_at "
            "OR NEW.status NOT IN ('issued', 'partially_settled', 'settled') "
            "OR (OLD.status = 'settled' AND NEW.status <> 'settled') "
            "OR (OLD.status = 'partially_settled' AND NEW.status = 'issued') "
            "BEGIN SELECT RAISE(ABORT, 'supplier_returns are append-only except valid settlement status transitions'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER supplier_returns_no_delete BEFORE DELETE ON supplier_returns "
            "BEGIN SELECT RAISE(ABORT, 'supplier_returns are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER supplier_return_lines_no_update BEFORE UPDATE ON supplier_return_lines "
            "BEGIN SELECT RAISE(ABORT, 'supplier_return_lines are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER supplier_return_lines_no_delete BEFORE DELETE ON supplier_return_lines "
            "BEGIN SELECT RAISE(ABORT, 'supplier_return_lines are append-only'); END"
        )
    elif bind.dialect.name == "postgresql":
        bind.exec_driver_sql(
            "CREATE FUNCTION vetmed_reject_supplier_return_snapshot_mutation() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ BEGIN "
            "IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'supplier_returns are append-only'; END IF; "
            "IF NEW.status NOT IN ('issued', 'partially_settled', 'settled') "
            "OR (OLD.status = 'settled' AND NEW.status <> 'settled') "
            "OR (OLD.status = 'partially_settled' AND NEW.status = 'issued') "
            "THEN RAISE EXCEPTION 'supplier_returns are append-only; invalid settlement status transition'; END IF; "
            "IF (NEW.return_code IS DISTINCT FROM OLD.return_code AND NOT (LEFT(OLD.return_code, 8) = 'SRT-TMP-' "
            "AND NEW.return_code = 'SRT-' || LPAD(OLD.id::text, 6, '0'))) "
            "OR NEW.supplier IS DISTINCT FROM OLD.supplier "
            "OR NEW.credit_note_number IS DISTINCT FROM OLD.credit_note_number "
            "OR NEW.reason IS DISTINCT FROM OLD.reason "
            "OR NEW.total_credit IS DISTINCT FROM OLD.total_credit "
            "OR NEW.created_by IS DISTINCT FROM OLD.created_by "
            "OR NEW.created_at IS DISTINCT FROM OLD.created_at "
            "THEN RAISE EXCEPTION 'supplier_returns are append-only except settlement status'; END IF; "
            "RETURN NEW; END; $$"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER supplier_returns_snapshot_immutable BEFORE UPDATE OR DELETE ON supplier_returns "
            "FOR EACH ROW EXECUTE FUNCTION vetmed_reject_supplier_return_snapshot_mutation()"
        )
        bind.exec_driver_sql(
            "CREATE FUNCTION vetmed_reject_supplier_return_line_mutation() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'supplier_return_lines are append-only'; RETURN OLD; END; $$"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER supplier_return_lines_append_only BEFORE UPDATE OR DELETE ON supplier_return_lines "
            "FOR EACH ROW EXECUTE FUNCTION vetmed_reject_supplier_return_line_mutation()"
        )
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql(
            "CREATE TRIGGER supplier_credit_settlements_no_update BEFORE UPDATE ON supplier_credit_settlements "
            "BEGIN SELECT RAISE(ABORT, 'supplier_credit_settlements are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER supplier_credit_settlements_no_delete BEFORE DELETE ON supplier_credit_settlements "
            "BEGIN SELECT RAISE(ABORT, 'supplier_credit_settlements are append-only'); END"
        )
        _restore_cashbook_append_only(bind)
    elif bind.dialect.name == "postgresql":
        bind.exec_driver_sql(
            "CREATE FUNCTION vetmed_reject_supplier_credit_settlement_mutation() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'supplier_credit_settlements are append-only'; RETURN OLD; END; $$"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER supplier_credit_settlements_append_only BEFORE UPDATE OR DELETE ON supplier_credit_settlements "
            "FOR EACH ROW EXECUTE FUNCTION vetmed_reject_supplier_credit_settlement_mutation()"
        )


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        too_long_status_count = bind.execute(
            sa.text("SELECT COUNT(*) FROM supplier_returns WHERE length(status) > 16")
        ).scalar_one()
        if too_long_status_count:
            raise RuntimeError(
                "Cannot downgrade supplier return status column while partially_settled rows exist."
            )

    settlement_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM supplier_credit_settlements")
    ).scalar_one()
    cashbook_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM cashbook_entries WHERE source_type = 'supplier_credit_settlement'")
    ).scalar_one()
    if settlement_count or cashbook_count:
        raise RuntimeError(
            "Cannot downgrade supplier credit settlement migration while settlement records or cashbook entries exist."
        )

    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS supplier_returns_snapshot_no_update")
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS supplier_returns_no_delete")
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS supplier_return_lines_no_update")
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS supplier_return_lines_no_delete")
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS supplier_credit_settlements_no_update")
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS supplier_credit_settlements_no_delete")
    elif bind.dialect.name == "postgresql":
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS supplier_returns_snapshot_immutable ON supplier_returns")
        bind.exec_driver_sql("DROP FUNCTION IF EXISTS vetmed_reject_supplier_return_snapshot_mutation()")
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS supplier_return_lines_append_only ON supplier_return_lines")
        bind.exec_driver_sql("DROP FUNCTION IF EXISTS vetmed_reject_supplier_return_line_mutation()")
        bind.exec_driver_sql(
            "DROP TRIGGER IF EXISTS supplier_credit_settlements_append_only ON supplier_credit_settlements"
        )
        bind.exec_driver_sql("DROP FUNCTION IF EXISTS vetmed_reject_supplier_credit_settlement_mutation()")

    op.drop_index("ix_supplier_credit_settlements_return_id", table_name="supplier_credit_settlements")
    op.drop_table("supplier_credit_settlements")
    if bind.dialect.name == "postgresql":
        op.alter_column(
            "supplier_returns",
            "status",
            existing_type=sa.String(length=24),
            type_=sa.String(length=16),
            existing_nullable=False,
        )
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("cashbook_entries", recreate="always") as batch:
            batch.drop_constraint("ck_cashbook_source_type", type_="check")
            batch.create_check_constraint(
                "ck_cashbook_source_type",
                "source_type IN ('payment', 'refund', 'expense', 'opening_balance')",
            )
        _restore_cashbook_append_only(bind)
    elif bind.dialect.name == "postgresql":
        op.drop_constraint("ck_cashbook_source_type", "cashbook_entries", type_="check")
        op.create_check_constraint(
            "ck_cashbook_source_type",
            "cashbook_entries",
            "source_type IN ('payment', 'refund', 'expense', 'opening_balance')",
        )
