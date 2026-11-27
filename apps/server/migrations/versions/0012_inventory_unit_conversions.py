"""Add versioned package-unit conversions and immutable batch snapshots.

Revision ID: 0012_inventory_unit_conversions
Revises: 0011_supplier_credit_settlements
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa


revision = "0012_inventory_unit_conversions"
down_revision = "0011_supplier_credit_settlements"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()

    op.create_table(
        "inventory_unit_conversions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("inventory_item_id", sa.Integer(), sa.ForeignKey("inventory_items.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("unit_label", sa.String(length=80), nullable=False),
        sa.Column("base_units_per_package", sa.Numeric(12, 6), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("inventory_item_id", "unit_label", "version", name="uq_inventory_unit_conversion_version"),
        sa.CheckConstraint("base_units_per_package > 0", name="ck_inventory_unit_conversion_factor_positive"),
        sa.CheckConstraint("version > 0", name="ck_inventory_unit_conversion_version_positive"),
    )
    op.create_index("ix_inventory_unit_conversions_inventory_item_id", "inventory_unit_conversions", ["inventory_item_id"])

    # SQLite cannot ALTER TABLE ADD CONSTRAINT for a foreign key. Use
    # Alembic batch mode for this one column; PostgreSQL can add it directly.
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("inventory_batches", recreate="always") as batch:
            batch.add_column(sa.Column(
                "unit_conversion_id", sa.Integer(),
                sa.ForeignKey("inventory_unit_conversions.id", ondelete="RESTRICT", name="fk_inventory_batches_unit_conversion_id_inventory_unit_conversions"), nullable=True,
            ))
    else:
        op.add_column("inventory_batches", sa.Column(
            "unit_conversion_id", sa.Integer(),
            sa.ForeignKey("inventory_unit_conversions.id", ondelete="RESTRICT", name="fk_inventory_batches_unit_conversion_id_inventory_unit_conversions"), nullable=True,
        ))
    op.add_column("inventory_batches", sa.Column("receipt_unit_label", sa.String(length=80), nullable=True))
    op.add_column("inventory_batches", sa.Column("receipt_quantity", sa.Numeric(12, 3), nullable=True))
    op.add_column("inventory_batches", sa.Column("base_units_per_receipt_unit", sa.Numeric(12, 6), nullable=True))
    op.add_column("inventory_batches", sa.Column("receipt_unit_cost", sa.Numeric(12, 2), nullable=True))
    op.create_index("ix_inventory_batches_unit_conversion_id", "inventory_batches", ["unit_conversion_id"])

    # Existing batches were received in the item's stock/base unit. Snapshot that
    # fact explicitly; no historic stock quantity or cost is reinterpreted.
    bind.exec_driver_sql(
        "UPDATE inventory_batches SET "
        "receipt_unit_label = (SELECT stock_unit FROM inventory_items WHERE inventory_items.id = inventory_batches.item_id), "
        "receipt_quantity = received_quantity, "
        "base_units_per_receipt_unit = 1, "
        "receipt_unit_cost = unit_cost"
    )

    for table in ("inventory_batches", "stock_movements", "supplier_return_lines"):
        with op.batch_alter_table(table) as batch:
            batch.alter_column(
                "unit_cost",
                existing_type=sa.Numeric(12, 2),
                type_=sa.Numeric(18, 8),
                existing_nullable=False,
            )
    with op.batch_alter_table("inventory_batches") as batch:
        batch.alter_column("receipt_unit_label", existing_type=sa.String(length=80), nullable=False)
        batch.alter_column("receipt_quantity", existing_type=sa.Numeric(12, 3), nullable=False)
        batch.alter_column("base_units_per_receipt_unit", existing_type=sa.Numeric(12, 6), nullable=False)
        batch.alter_column("receipt_unit_cost", existing_type=sa.Numeric(12, 2), nullable=False)

    # SQLite batch-alter rebuilds these tables, which drops their custom
    # append-only triggers. Recreate the guards after widening the cost columns.
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql(
            "CREATE TRIGGER stock_movements_no_update BEFORE UPDATE ON stock_movements "
            "BEGIN SELECT RAISE(ABORT, 'stock_movements are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER stock_movements_no_delete BEFORE DELETE ON stock_movements "
            "BEGIN SELECT RAISE(ABORT, 'stock_movements are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER supplier_return_lines_no_update BEFORE UPDATE ON supplier_return_lines "
            "BEGIN SELECT RAISE(ABORT, 'supplier_return_lines are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER supplier_return_lines_no_delete BEFORE DELETE ON supplier_return_lines "
            "BEGIN SELECT RAISE(ABORT, 'supplier_return_lines are append-only'); END"
        )

    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql(
            "CREATE TRIGGER inventory_unit_conversions_immutable_update "
            "BEFORE UPDATE ON inventory_unit_conversions "
            "WHEN NEW.inventory_item_id IS NOT OLD.inventory_item_id "
            "OR NEW.unit_label IS NOT OLD.unit_label "
            "OR NEW.base_units_per_package IS NOT OLD.base_units_per_package "
            "OR NEW.version IS NOT OLD.version "
            "OR NEW.created_by IS NOT OLD.created_by "
            "OR NEW.created_at IS NOT OLD.created_at "
            "OR (OLD.is_active = 0 AND NEW.is_active <> OLD.is_active) "
            "BEGIN SELECT RAISE(ABORT, 'inventory unit conversion definitions are immutable'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER inventory_unit_conversions_no_delete "
            "BEFORE DELETE ON inventory_unit_conversions "
            "BEGIN SELECT RAISE(ABORT, 'inventory unit conversions cannot be deleted'); END"
        )
    elif bind.dialect.name == "postgresql":
        bind.exec_driver_sql(
            "CREATE FUNCTION vetmed_guard_inventory_unit_conversion() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ BEGIN "
            "IF NEW.inventory_item_id IS DISTINCT FROM OLD.inventory_item_id "
            "OR NEW.unit_label IS DISTINCT FROM OLD.unit_label "
            "OR NEW.base_units_per_package IS DISTINCT FROM OLD.base_units_per_package "
            "OR NEW.version IS DISTINCT FROM OLD.version "
            "OR NEW.created_by IS DISTINCT FROM OLD.created_by "
            "OR NEW.created_at IS DISTINCT FROM OLD.created_at "
            "OR (OLD.is_active = false AND NEW.is_active IS DISTINCT FROM OLD.is_active) "
            "THEN RAISE EXCEPTION 'inventory unit conversion definitions are immutable'; END IF; "
            "RETURN NEW; END; $$"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER inventory_unit_conversions_immutable_update "
            "BEFORE UPDATE ON inventory_unit_conversions "
            "FOR EACH ROW EXECUTE FUNCTION vetmed_guard_inventory_unit_conversion()"
        )
        bind.exec_driver_sql(
            "CREATE FUNCTION vetmed_reject_inventory_unit_conversion_delete() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'inventory unit conversions cannot be deleted'; RETURN OLD; END; $$"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER inventory_unit_conversions_no_delete "
            "BEFORE DELETE ON inventory_unit_conversions "
            "FOR EACH ROW EXECUTE FUNCTION vetmed_reject_inventory_unit_conversion_delete()"
        )


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS inventory_unit_conversions_immutable_update")
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS inventory_unit_conversions_no_delete")
    elif bind.dialect.name == "postgresql":
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS inventory_unit_conversions_immutable_update ON inventory_unit_conversions")
        bind.exec_driver_sql("DROP FUNCTION IF EXISTS vetmed_guard_inventory_unit_conversion()")
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS inventory_unit_conversions_no_delete ON inventory_unit_conversions")
        bind.exec_driver_sql("DROP FUNCTION IF EXISTS vetmed_reject_inventory_unit_conversion_delete()")

    with op.batch_alter_table("supplier_return_lines") as batch:
        batch.alter_column("unit_cost", existing_type=sa.Numeric(18, 8), type_=sa.Numeric(12, 2))
    with op.batch_alter_table("stock_movements") as batch:
        batch.alter_column("unit_cost", existing_type=sa.Numeric(18, 8), type_=sa.Numeric(12, 2))
    with op.batch_alter_table("inventory_batches") as batch:
        batch.alter_column("unit_cost", existing_type=sa.Numeric(18, 8), type_=sa.Numeric(12, 2))
        batch.drop_column("receipt_unit_label")
        batch.drop_column("receipt_quantity")
        batch.drop_column("base_units_per_receipt_unit")
        batch.drop_column("receipt_unit_cost")
        batch.drop_column("unit_conversion_id")
    # Rebuilding these tables on SQLite also removes the guards established
    # by earlier migrations; restore those guards before returning to 0011.
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql(
            "CREATE TRIGGER stock_movements_no_update BEFORE UPDATE ON stock_movements "
            "BEGIN SELECT RAISE(ABORT, 'stock_movements are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER stock_movements_no_delete BEFORE DELETE ON stock_movements "
            "BEGIN SELECT RAISE(ABORT, 'stock_movements are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER supplier_return_lines_no_update BEFORE UPDATE ON supplier_return_lines "
            "BEGIN SELECT RAISE(ABORT, 'supplier_return_lines are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER supplier_return_lines_no_delete BEFORE DELETE ON supplier_return_lines "
            "BEGIN SELECT RAISE(ABORT, 'supplier_return_lines are append-only'); END"
        )

    op.drop_index("ix_inventory_unit_conversions_inventory_item_id", table_name="inventory_unit_conversions")
    op.drop_table("inventory_unit_conversions")
