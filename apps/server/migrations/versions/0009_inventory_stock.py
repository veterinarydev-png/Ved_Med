"""Add batch-tracked clinic inventory and FEFO dispensing.

Revision ID: 0009_inventory_stock
Revises: 0008_expenses_cashbook
Create Date: 2026-11-23
"""
from alembic import op
import sqlalchemy as sa


revision = "0009_inventory_stock"
down_revision = "0008_expenses_cashbook"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "inventory_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sku", sa.String(length=48), nullable=False),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("category", sa.String(length=24), nullable=False),
        sa.Column("active_ingredient", sa.String(length=180), nullable=True),
        sa.Column("dosage_form", sa.String(length=100), nullable=True),
        sa.Column("stock_unit", sa.String(length=40), nullable=False),
        sa.Column("reorder_level", sa.Numeric(12, 3), server_default="0", nullable=False),
        sa.Column("default_sale_price", sa.Numeric(12, 2), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("sku", name="uq_inventory_items_sku"),
        sa.CheckConstraint("category IN ('medication', 'vaccine', 'consumable', 'equipment')", name="ck_inventory_item_category"),
        sa.CheckConstraint("reorder_level >= 0", name="ck_inventory_item_reorder_level"),
        sa.CheckConstraint("default_sale_price IS NULL OR default_sale_price >= 0", name="ck_inventory_item_sale_price"),
    )
    op.create_index("ix_inventory_items_name", "inventory_items", ["name"])
    op.create_index("ix_inventory_items_category", "inventory_items", ["category"])

    op.create_table(
        "inventory_receipts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("receipt_code", sa.String(length=32), nullable=False),
        sa.Column("supplier", sa.String(length=180), nullable=False),
        sa.Column("reference", sa.String(length=120), nullable=True),
        sa.Column("status", sa.String(length=12), server_default="unpaid", nullable=False),
        sa.Column("total_cost", sa.Numeric(12, 2), server_default="0", nullable=False),
        sa.Column("payment_method", sa.String(length=40), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("receipt_code", name="uq_inventory_receipts_code"),
        sa.CheckConstraint("status IN ('unpaid', 'paid')", name="ck_inventory_receipt_status"),
        sa.CheckConstraint("total_cost >= 0", name="ck_inventory_receipt_total_cost"),
        sa.CheckConstraint("payment_method IS NULL OR payment_method IN ('cash', 'card', 'bank_transfer', 'wallet')", name="ck_inventory_receipt_payment_method"),
    )

    op.create_table(
        "inventory_batches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("inventory_items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("receipt_id", sa.Integer(), sa.ForeignKey("inventory_receipts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_number", sa.String(length=100), nullable=False),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("received_quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("remaining_quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("unit_cost", sa.Numeric(12, 2), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.CheckConstraint("received_quantity > 0", name="ck_inventory_batch_received_positive"),
        sa.CheckConstraint("remaining_quantity >= 0 AND remaining_quantity <= received_quantity", name="ck_inventory_batch_remaining_range"),
        sa.CheckConstraint("unit_cost >= 0", name="ck_inventory_batch_unit_cost"),
    )
    op.create_index("ix_inventory_batches_item_id", "inventory_batches", ["item_id"])
    op.create_index("ix_inventory_batches_item_batch", "inventory_batches", ["item_id", "batch_number"])
    op.create_index("ix_inventory_batches_receipt_id", "inventory_batches", ["receipt_id"])
    op.create_index("ix_inventory_batches_expiry_date", "inventory_batches", ["expiry_date"])
    op.create_index("ix_inventory_batches_item_expiry", "inventory_batches", ["item_id", "expiry_date"])

    op.create_table(
        "inventory_adjustments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("inventory_batches.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("direction IN ('in', 'out')", name="ck_inventory_adjustment_direction"),
        sa.CheckConstraint("quantity > 0", name="ck_inventory_adjustment_quantity_positive"),
    )
    op.create_index("ix_inventory_adjustments_batch_id", "inventory_adjustments", ["batch_id"])

    op.create_table(
        "stock_movements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("movement_code", sa.String(length=32), nullable=False),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("inventory_items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("inventory_batches.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_type", sa.String(length=24), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("unit_cost", sa.Numeric(12, 2), server_default="0", nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.UniqueConstraint("movement_code", name="uq_stock_movement_code"),
        sa.UniqueConstraint("source_type", "source_id", "batch_id", name="uq_stock_movement_source_batch"),
        sa.CheckConstraint("source_type IN ('receipt', 'prescription', 'adjustment')", name="ck_stock_movement_source_type"),
        sa.CheckConstraint("direction IN ('in', 'out')", name="ck_stock_movement_direction"),
        sa.CheckConstraint("quantity > 0", name="ck_stock_movement_quantity_positive"),
    )
    op.create_index("ix_stock_movements_item_id", "stock_movements", ["item_id"])
    op.create_index("ix_stock_movements_batch_id", "stock_movements", ["batch_id"])
    op.create_index("ix_stock_movements_item_time", "stock_movements", ["item_id", "occurred_at"])

    with op.batch_alter_table("prescriptions") as batch_op:
        batch_op.add_column(sa.Column("inventory_item_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("dispensed_quantity", sa.Numeric(12, 3), nullable=True))
        batch_op.create_foreign_key(
            "fk_prescriptions_inventory_item_id_inventory_items",
            "inventory_items", ["inventory_item_id"], ["id"], ondelete="RESTRICT",
        )
        batch_op.create_index("ix_prescriptions_inventory_item_id", ["inventory_item_id"])

    # A paid stock receipt creates one cashbook expense. Unpaid receipts do not move cash.
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table("cashbook_entries") as batch_op:
            batch_op.drop_constraint("ck_cashbook_source_type", type_="check")
            batch_op.create_check_constraint(
                "ck_cashbook_source_type",
                "source_type IN ('payment', 'refund', 'expense', 'opening_balance', 'inventory_purchase')",
            )
        bind = op.get_bind()
        # SQLite table reconstruction above removes table triggers; restore the guard.
        bind.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS cashbook_entries_no_update BEFORE UPDATE ON cashbook_entries "
            "BEGIN SELECT RAISE(ABORT, 'cashbook_entries are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS cashbook_entries_no_delete BEFORE DELETE ON cashbook_entries "
            "BEGIN SELECT RAISE(ABORT, 'cashbook_entries are append-only'); END"
        )
    else:
        op.drop_constraint("ck_cashbook_source_type", "cashbook_entries", type_="check")
        op.create_check_constraint(
            "ck_cashbook_source_type", "cashbook_entries",
            "source_type IN ('payment', 'refund', 'expense', 'opening_balance', 'inventory_purchase')",
        )

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql(
            "CREATE TRIGGER stock_movements_no_update BEFORE UPDATE ON stock_movements "
            "BEGIN SELECT RAISE(ABORT, 'stock_movements are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER stock_movements_no_delete BEFORE DELETE ON stock_movements "
            "BEGIN SELECT RAISE(ABORT, 'stock_movements are append-only'); END"
        )
    elif bind.dialect.name == "postgresql":
        bind.exec_driver_sql(
            "CREATE FUNCTION vetmed_reject_stock_movement_mutation() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'stock_movements are append-only'; RETURN OLD; END; $$"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER stock_movements_append_only BEFORE UPDATE OR DELETE ON stock_movements "
            "FOR EACH ROW EXECUTE FUNCTION vetmed_reject_stock_movement_mutation()"
        )


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS stock_movements_no_update")
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS stock_movements_no_delete")
        with op.batch_alter_table("cashbook_entries") as batch_op:
            batch_op.drop_constraint("ck_cashbook_source_type", type_="check")
            batch_op.create_check_constraint(
                "ck_cashbook_source_type",
                "source_type IN ('payment', 'refund', 'expense', 'opening_balance')",
            )
        bind.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS cashbook_entries_no_update BEFORE UPDATE ON cashbook_entries "
            "BEGIN SELECT RAISE(ABORT, 'cashbook_entries are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER IF NOT EXISTS cashbook_entries_no_delete BEFORE DELETE ON cashbook_entries "
            "BEGIN SELECT RAISE(ABORT, 'cashbook_entries are append-only'); END"
        )
    elif bind.dialect.name == "postgresql":
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS stock_movements_append_only ON stock_movements")
        bind.exec_driver_sql("DROP FUNCTION IF EXISTS vetmed_reject_stock_movement_mutation()")
        op.drop_constraint("ck_cashbook_source_type", "cashbook_entries", type_="check")
        op.create_check_constraint(
            "ck_cashbook_source_type", "cashbook_entries",
            "source_type IN ('payment', 'refund', 'expense', 'opening_balance')",
        )

    with op.batch_alter_table("prescriptions") as batch_op:
        batch_op.drop_index("ix_prescriptions_inventory_item_id")
        batch_op.drop_constraint("fk_prescriptions_inventory_item_id_inventory_items", type_="foreignkey")
        batch_op.drop_column("dispensed_quantity")
        batch_op.drop_column("inventory_item_id")

    op.drop_index("ix_stock_movements_item_time", table_name="stock_movements")
    op.drop_index("ix_stock_movements_batch_id", table_name="stock_movements")
    op.drop_index("ix_stock_movements_item_id", table_name="stock_movements")
    op.drop_table("stock_movements")
    op.drop_index("ix_inventory_adjustments_batch_id", table_name="inventory_adjustments")
    op.drop_table("inventory_adjustments")
    op.drop_index("ix_inventory_batches_item_expiry", table_name="inventory_batches")
    op.drop_index("ix_inventory_batches_expiry_date", table_name="inventory_batches")
    op.drop_index("ix_inventory_batches_receipt_id", table_name="inventory_batches")
    op.drop_index("ix_inventory_batches_item_batch", table_name="inventory_batches")
    op.drop_index("ix_inventory_batches_item_id", table_name="inventory_batches")
    op.drop_table("inventory_batches")
    op.drop_table("inventory_receipts")
    op.drop_index("ix_inventory_items_category", table_name="inventory_items")
    op.drop_index("ix_inventory_items_name", table_name="inventory_items")
    op.drop_table("inventory_items")
