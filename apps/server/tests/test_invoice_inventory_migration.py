from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app import config as app_config


SERVER_ROOT = Path(__file__).resolve().parents[1]


def _alembic_config(database_url: str) -> Config:
    cfg = Config(str(SERVER_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVER_ROOT / "migrations"))
    cfg.set_main_option("prepend_sys_path", str(SERVER_ROOT))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def test_0014_adds_invoice_inventory_foreign_keys_and_keeps_append_only_guards(tmp_path, monkeypatch):
    database_url = f"sqlite:///{tmp_path / 'invoice-inventory.db'}"
    monkeypatch.setattr(app_config, "DATABASE_URL", database_url)
    cfg = _alembic_config(database_url)
    command.upgrade(cfg, "head")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        invoice_item_fks = {
            tuple(row["constrained_columns"]): row["referred_table"]
            for row in inspector.get_foreign_keys("invoice_items")
        }
        assert invoice_item_fks[("inventory_item_id",)] == "inventory_items"
        assert invoice_item_fks[("unit_conversion_id",)] == "inventory_unit_conversions"

        dispense_fks = {
            tuple(row["constrained_columns"]): row["referred_table"]
            for row in inspector.get_foreign_keys("inventory_dispenses")
        }
        assert dispense_fks[("invoice_item_id",)] == "invoice_items"

        dispense_unique = {
            tuple(row.get("column_names") or [])
            for row in inspector.get_unique_constraints("inventory_dispenses")
        }
        dispense_unique.update(
            tuple(row.get("column_names") or [])
            for row in inspector.get_indexes("inventory_dispenses")
            if row.get("unique")
        )
        assert ("invoice_item_id",) in dispense_unique

        dispense_checks = {
            row["name"]: row.get("sqltext", "")
            for row in inspector.get_check_constraints("inventory_dispenses")
        }
        assert "invoice_item_id" in dispense_checks["ck_inventory_dispense_single_source"]

        stock_checks = {
            row["name"]: row.get("sqltext", "")
            for row in inspector.get_check_constraints("stock_movements")
        }
        assert "'invoice'" in stock_checks["ck_stock_movement_source_type"]

        with engine.connect() as connection:
            triggers = set(
                connection.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
                ).scalars()
            )
        assert {
            "stock_movements_no_update",
            "stock_movements_no_delete",
            "inventory_dispenses_no_update",
            "inventory_dispenses_no_delete",
        } <= triggers
    finally:
        engine.dispose()



def test_0014_downgrade_removes_invoice_stock_schema_and_restores_append_only_guards(tmp_path, monkeypatch):
    database_url = f"sqlite:///{tmp_path / 'invoice-inventory-downgrade.db'}"
    monkeypatch.setattr(app_config, "DATABASE_URL", database_url)
    cfg = _alembic_config(database_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0013_primary_admin_policy")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        invoice_columns = {column["name"] for column in inspector.get_columns("invoices")}
        invoice_item_columns = {column["name"] for column in inspector.get_columns("invoice_items")}
        dispense_columns = {column["name"] for column in inspector.get_columns("inventory_dispenses")}
        assert {"idempotency_key", "request_fingerprint"}.isdisjoint(invoice_columns)
        assert {
            "inventory_item_id", "unit_conversion_id", "inventory_sku_snapshot",
            "inventory_name_snapshot", "inventory_unit_label", "base_units_per_sale_unit",
        }.isdisjoint(invoice_item_columns)
        assert "invoice_item_id" not in dispense_columns

        stock_checks = {
            row["name"]: row.get("sqltext", "")
            for row in inspector.get_check_constraints("stock_movements")
        }
        assert "'invoice'" not in stock_checks["ck_stock_movement_source_type"]
        dispense_checks = {
            row["name"]: row.get("sqltext", "")
            for row in inspector.get_check_constraints("inventory_dispenses")
        }
        assert "invoice_item_id" not in dispense_checks["ck_inventory_dispense_single_source"]

        with engine.connect() as connection:
            current = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            triggers = set(
                connection.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
                ).scalars()
            )
        assert current == "0013_primary_admin_policy"
        assert {
            "stock_movements_no_update", "stock_movements_no_delete",
            "inventory_dispenses_no_update", "inventory_dispenses_no_delete",
        } <= triggers
    finally:
        engine.dispose()
