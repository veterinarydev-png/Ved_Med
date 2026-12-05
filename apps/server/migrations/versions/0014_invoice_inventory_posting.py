"""Add atomic invoice-to-inventory posting and invoice request idempotency.

Revision ID: 0014_invoice_inventory_posting
Revises: 0013_primary_admin_policy
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa


revision = "0014_invoice_inventory_posting"
down_revision = "0013_primary_admin_policy"
branch_labels = None
depends_on = None

_SINGLE_SOURCE_CHECK = (
    "(prescription_id IS NOT NULL AND vaccination_id IS NULL AND invoice_item_id IS NULL) OR "
    "(prescription_id IS NULL AND vaccination_id IS NOT NULL AND invoice_item_id IS NULL) OR "
    "(prescription_id IS NULL AND vaccination_id IS NULL AND invoice_item_id IS NOT NULL)"
)
_STOCK_SOURCE_CHECK = "source_type IN ('receipt', 'prescription', 'vaccination', 'adjustment', 'invoice')"


def _columns(bind, table_name: str) -> set[str]:
    return {column["name"] for column in sa.inspect(bind).get_columns(table_name)}


def _add_columns(bind, table_name: str, definitions: list[sa.Column]) -> None:
    missing = [column for column in definitions if column.name not in _columns(bind, table_name)]
    if not missing:
        return
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(table_name, recreate="always") as batch:
            for column in missing:
                batch.add_column(column)
    else:
        for column in missing:
            op.add_column(table_name, column)


def _has_unique(bind, table_name: str, column_name: str) -> bool:
    inspector = sa.inspect(bind)
    if any(column_name in item.get("column_names", []) for item in inspector.get_unique_constraints(table_name)):
        return True
    return any(
        index.get("unique") and column_name in index.get("column_names", [])
        for index in inspector.get_indexes(table_name)
    )


def _check_sql(bind, table_name: str, constraint_name: str) -> str | None:
    for item in sa.inspect(bind).get_check_constraints(table_name):
        if item.get("name") == constraint_name:
            return item.get("sqltext", "")
    return None


def upgrade():
    bind = op.get_bind()

    _add_columns(bind, "invoices", [
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=True),
    ])
    if not _has_unique(bind, "invoices", "idempotency_key"):
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table("invoices", recreate="always") as batch:
                batch.create_unique_constraint("uq_invoices_idempotency_key", ["idempotency_key"])
        else:
            op.create_unique_constraint("uq_invoices_idempotency_key", "invoices", ["idempotency_key"])

    invoice_item_definitions = [
        sa.Column("inventory_item_id", sa.Integer(), nullable=True),
        sa.Column("unit_conversion_id", sa.Integer(), nullable=True),
        sa.Column("inventory_sku_snapshot", sa.String(length=48), nullable=True),
        sa.Column("inventory_name_snapshot", sa.String(length=180), nullable=True),
        sa.Column("inventory_unit_label", sa.String(length=80), nullable=True),
        sa.Column("base_units_per_sale_unit", sa.Numeric(12, 6), nullable=True),
    ]
    invoice_item_columns = _columns(bind, "invoice_items")
    invoice_item_foreign_keys = {
        tuple(item.get("constrained_columns", []))
        for item in sa.inspect(bind).get_foreign_keys("invoice_items")
    }
    add_inventory_item_fk = ("inventory_item_id",) not in invoice_item_foreign_keys
    add_unit_conversion_fk = ("unit_conversion_id",) not in invoice_item_foreign_keys
    invoice_item_missing = [column for column in invoice_item_definitions if column.name not in invoice_item_columns]
    if invoice_item_missing or add_inventory_item_fk or add_unit_conversion_fk:
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table("invoice_items", recreate="always") as batch:
                for column in invoice_item_missing:
                    batch.add_column(column)
                if add_inventory_item_fk:
                    batch.create_foreign_key(
                        "fk_invoice_items_inventory_item_id", "inventory_items",
                        ["inventory_item_id"], ["id"], ondelete="RESTRICT",
                    )
                if add_unit_conversion_fk:
                    batch.create_foreign_key(
                        "fk_invoice_items_unit_conversion_id", "inventory_unit_conversions",
                        ["unit_conversion_id"], ["id"], ondelete="RESTRICT",
                    )
        else:
            for column in invoice_item_missing:
                op.add_column("invoice_items", column)
            if add_inventory_item_fk:
                op.create_foreign_key(
                    "fk_invoice_items_inventory_item_id", "invoice_items", "inventory_items",
                    ["inventory_item_id"], ["id"], ondelete="RESTRICT",
                )
            if add_unit_conversion_fk:
                op.create_foreign_key(
                    "fk_invoice_items_unit_conversion_id", "invoice_items", "inventory_unit_conversions",
                    ["unit_conversion_id"], ["id"], ondelete="RESTRICT",
                )
    for index_name, column_name in (
        ("ix_invoice_items_inventory_item_id", "inventory_item_id"),
        ("ix_invoice_items_unit_conversion_id", "unit_conversion_id"),
    ):
        if index_name not in {item["name"] for item in sa.inspect(bind).get_indexes("invoice_items")}:
            op.create_index(index_name, "invoice_items", [column_name])

    dispense_columns = _columns(bind, "inventory_dispenses")
    dispense_checks = _check_sql(bind, "inventory_dispenses", "ck_inventory_dispense_single_source")
    dispense_needs_rebuild = (
        "invoice_item_id" not in dispense_columns
        or "invoice_item_id" not in (dispense_checks or "")
        or not _has_unique(bind, "inventory_dispenses", "invoice_item_id")
    )
    if dispense_needs_rebuild:
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table("inventory_dispenses", recreate="always") as batch:
                if "invoice_item_id" not in dispense_columns:
                    batch.add_column(sa.Column("invoice_item_id", sa.Integer(), nullable=True))
                    batch.create_foreign_key(
                        "fk_inventory_dispenses_invoice_item_id", "invoice_items",
                        ["invoice_item_id"], ["id"], ondelete="RESTRICT",
                    )
                if dispense_checks is not None:
                    batch.drop_constraint("ck_inventory_dispense_single_source", type_="check")
                if not _has_unique(bind, "inventory_dispenses", "invoice_item_id"):
                    batch.create_unique_constraint("uq_inventory_dispense_invoice_item", ["invoice_item_id"])
                batch.create_check_constraint("ck_inventory_dispense_single_source", _SINGLE_SOURCE_CHECK)
        else:
            if "invoice_item_id" not in dispense_columns:
                op.add_column("inventory_dispenses", sa.Column("invoice_item_id", sa.Integer(), nullable=True))
                op.create_foreign_key(
                    "fk_inventory_dispenses_invoice_item_id", "inventory_dispenses", "invoice_items",
                    ["invoice_item_id"], ["id"], ondelete="RESTRICT",
                )
            if not _has_unique(bind, "inventory_dispenses", "invoice_item_id"):
                op.create_unique_constraint("uq_inventory_dispense_invoice_item", "inventory_dispenses", ["invoice_item_id"])
            if dispense_checks is not None:
                op.drop_constraint("ck_inventory_dispense_single_source", "inventory_dispenses", type_="check")
            op.create_check_constraint("ck_inventory_dispense_single_source", "inventory_dispenses", _SINGLE_SOURCE_CHECK)

    stock_check = _check_sql(bind, "stock_movements", "ck_stock_movement_source_type")
    if stock_check is None or "'invoice'" not in stock_check:
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table("stock_movements", recreate="always") as batch:
                if stock_check is not None:
                    batch.drop_constraint("ck_stock_movement_source_type", type_="check")
                batch.create_check_constraint("ck_stock_movement_source_type", _STOCK_SOURCE_CHECK)
            bind.exec_driver_sql("DROP TRIGGER IF EXISTS stock_movements_no_update")
            bind.exec_driver_sql("DROP TRIGGER IF EXISTS stock_movements_no_delete")
            bind.exec_driver_sql(
                "CREATE TRIGGER stock_movements_no_update BEFORE UPDATE ON stock_movements "
                "BEGIN SELECT RAISE(ABORT, 'stock_movements are append-only'); END"
            )
            bind.exec_driver_sql(
                "CREATE TRIGGER stock_movements_no_delete BEFORE DELETE ON stock_movements "
                "BEGIN SELECT RAISE(ABORT, 'stock_movements are append-only'); END"
            )
        else:
            if stock_check is not None:
                op.drop_constraint("ck_stock_movement_source_type", "stock_movements", type_="check")
            op.create_check_constraint("ck_stock_movement_source_type", "stock_movements", _STOCK_SOURCE_CHECK)

    if dispense_needs_rebuild and bind.dialect.name == "sqlite":
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS inventory_dispenses_no_update")
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS inventory_dispenses_no_delete")
        bind.exec_driver_sql(
            "CREATE TRIGGER inventory_dispenses_no_update BEFORE UPDATE ON inventory_dispenses "
            "BEGIN SELECT RAISE(ABORT, 'inventory_dispenses are append-only'); END"
        )
        bind.exec_driver_sql(
            "CREATE TRIGGER inventory_dispenses_no_delete BEFORE DELETE ON inventory_dispenses "
            "BEGIN SELECT RAISE(ABORT, 'inventory_dispenses are append-only'); END"
        )


def downgrade():
    bind = op.get_bind()
    invoice_movements = bind.execute(
        sa.text("SELECT COUNT(*) FROM stock_movements WHERE source_type = 'invoice'")
    ).scalar_one()
    if invoice_movements:
        raise RuntimeError("Cannot downgrade invoice inventory posting while invoice stock movements exist")

    dispense_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM inventory_dispenses WHERE invoice_item_id IS NOT NULL")
    ).scalar_one()
    if dispense_count:
        raise RuntimeError("Cannot downgrade invoice inventory posting while invoice dispense records exist")

    for index_name in ("ix_invoice_items_inventory_item_id", "ix_invoice_items_unit_conversion_id"):
        index_names = {item["name"] for item in sa.inspect(bind).get_indexes("invoice_items")}
        if index_name in index_names:
            op.drop_index(index_name, table_name="invoice_items")

    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("stock_movements", recreate="always") as batch:
            batch.drop_constraint("ck_stock_movement_source_type", type_="check")
            batch.create_check_constraint(
                "ck_stock_movement_source_type",
                "source_type IN ('receipt', 'prescription', 'vaccination', 'adjustment')",
            )
        with op.batch_alter_table("inventory_dispenses", recreate="always") as batch:
            batch.drop_constraint("ck_inventory_dispense_single_source", type_="check")
            batch.drop_constraint("uq_inventory_dispense_invoice_item", type_="unique")
            batch.drop_constraint("fk_inventory_dispenses_invoice_item_id", type_="foreignkey")
            batch.drop_column("invoice_item_id")
            batch.create_check_constraint(
                "ck_inventory_dispense_single_source",
                "(prescription_id IS NOT NULL AND vaccination_id IS NULL) OR "
                "(prescription_id IS NULL AND vaccination_id IS NOT NULL)",
            )

        invoice_item_fks = {
            item.get("name")
            for item in sa.inspect(bind).get_foreign_keys("invoice_items")
            if "inventory_item_id" in item.get("constrained_columns", [])
            or "unit_conversion_id" in item.get("constrained_columns", [])
        }
        with op.batch_alter_table("invoice_items", recreate="always") as batch:
            for constraint_name in sorted(name for name in invoice_item_fks if name):
                batch.drop_constraint(constraint_name, type_="foreignkey")
            for column_name in (
                "base_units_per_sale_unit",
                "inventory_unit_label",
                "inventory_name_snapshot",
                "inventory_sku_snapshot",
                "unit_conversion_id",
                "inventory_item_id",
            ):
                if column_name in _columns(bind, "invoice_items"):
                    batch.drop_column(column_name)

        with op.batch_alter_table("invoices", recreate="always") as batch:
            batch.drop_constraint("uq_invoices_idempotency_key", type_="unique")
            batch.drop_column("request_fingerprint")
            batch.drop_column("idempotency_key")

        bind.exec_driver_sql("DROP TRIGGER IF EXISTS stock_movements_no_update")
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS stock_movements_no_delete")
        bind.exec_driver_sql("CREATE TRIGGER stock_movements_no_update BEFORE UPDATE ON stock_movements BEGIN SELECT RAISE(ABORT, 'stock_movements are append-only'); END")
        bind.exec_driver_sql("CREATE TRIGGER stock_movements_no_delete BEFORE DELETE ON stock_movements BEGIN SELECT RAISE(ABORT, 'stock_movements are append-only'); END")
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS inventory_dispenses_no_update")
        bind.exec_driver_sql("DROP TRIGGER IF EXISTS inventory_dispenses_no_delete")
        bind.exec_driver_sql("CREATE TRIGGER inventory_dispenses_no_update BEFORE UPDATE ON inventory_dispenses BEGIN SELECT RAISE(ABORT, 'inventory_dispenses are append-only'); END")
        bind.exec_driver_sql("CREATE TRIGGER inventory_dispenses_no_delete BEFORE DELETE ON inventory_dispenses BEGIN SELECT RAISE(ABORT, 'inventory_dispenses are append-only'); END")
    else:
        op.drop_constraint("ck_stock_movement_source_type", "stock_movements", type_="check")
        op.create_check_constraint(
            "ck_stock_movement_source_type", "stock_movements",
            "source_type IN ('receipt', 'prescription', 'vaccination', 'adjustment')",
        )
        op.drop_constraint("ck_inventory_dispense_single_source", "inventory_dispenses", type_="check")
        op.drop_constraint("uq_inventory_dispense_invoice_item", "inventory_dispenses", type_="unique")
        op.drop_constraint("fk_inventory_dispenses_invoice_item_id", "inventory_dispenses", type_="foreignkey")
        op.drop_column("inventory_dispenses", "invoice_item_id")
        for constraint_name in (
            "fk_invoice_items_inventory_item_id",
            "fk_invoice_items_unit_conversion_id",
        ):
            op.drop_constraint(constraint_name, "invoice_items", type_="foreignkey")
        op.drop_constraint("uq_invoices_idempotency_key", "invoices", type_="unique")
        for column_name in (
            "base_units_per_sale_unit",
            "inventory_unit_label",
            "inventory_name_snapshot",
            "inventory_sku_snapshot",
            "unit_conversion_id",
            "inventory_item_id",
        ):
            op.drop_column("invoice_items", column_name)
        op.drop_column("invoices", "request_fingerprint")
        op.drop_column("invoices", "idempotency_key")
