from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import config as app_config
from app.models import InventoryItem, InventoryReceipt, StockMovement, User


SERVER_ROOT = Path(__file__).resolve().parents[1]


def test_0012_migration_backfills_legacy_batches_and_restores_ledger_guards(tmp_path, monkeypatch):
    database_path = tmp_path / "legacy_inventory.db"
    database_url = f"sqlite:///{database_path}"

    monkeypatch.setattr(app_config, "DATABASE_URL", database_url)
    alembic_cfg = Config(str(SERVER_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(SERVER_ROOT / "migrations"))
    alembic_cfg.set_main_option("prepend_sys_path", str(SERVER_ROOT))
    alembic_cfg.set_main_option("sqlalchemy.url", database_url)

    # Start from the schema that existed before package conversions.
    command.upgrade(alembic_cfg, "0011_supplier_credit_settlements")

    engine = create_engine(database_url)
    try:
        with Session(engine) as db:
            # This is a historical pre-sync schema. Disable the process-wide
            # transactional outbox hook so ORM writes do not query sync_nodes
            # before migrations 0015+ create that table.
            db.info["vetmed_sync_capture_disabled"] = True
            user = User(
                username="migration-legacy-user",
                full_name="Migration Legacy User",
                password_hash="not-a-real-password-hash",
                is_admin=True,
            )
            db.add(user)
            db.flush()

            item = InventoryItem(
                sku="MIGRATION-LEGACY-001",
                name="Legacy Capsule Stock",
                category="medication",
                stock_unit="capsule",
                created_by=user.id,
            )
            db.add(item)
            db.flush()

            receipt = InventoryReceipt(
                receipt_code="MIGRATION-LEGACY-RCV",
                supplier="Legacy Supplier",
                status="unpaid",
                total_cost=Decimal("27.50"),
                created_by=user.id,
            )
            db.add(receipt)
            db.flush()

            # Insert using the pre-0012 column layout: this proves that the
            # migration backfills real legacy rows rather than only new rows.
            db.execute(
                text(
                    "INSERT INTO inventory_batches "
                    "(item_id, receipt_id, batch_number, expiry_date, received_quantity, "
                    "remaining_quantity, unit_cost, received_at, created_by) "
                    "VALUES (:item_id, :receipt_id, :batch_number, :expiry_date, "
                    ":received_quantity, :remaining_quantity, :unit_cost, :received_at, :created_by)"
                ),
                {
                    "item_id": item.id,
                    "receipt_id": receipt.id,
                    "batch_number": "LEGACY-BOX",
                    "expiry_date": date(2027, 12, 31),
                    "received_quantity": "10.000",
                    "remaining_quantity": "7.000",
                    "unit_cost": "2.75",
                    "received_at": datetime.now(timezone.utc),
                    "created_by": user.id,
                },
            )
            batch_id = db.execute(
                text("SELECT id FROM inventory_batches WHERE batch_number = 'LEGACY-BOX'")
            ).scalar_one()
            db.add(
                StockMovement(
                    movement_code="MIGRATION-LEGACY-MOVE",
                    item_id=item.id,
                    batch_id=batch_id,
                    source_type="receipt",
                    source_id=receipt.id,
                    direction="in",
                    quantity=Decimal("10.000"),
                    unit_cost=Decimal("2.75"),
                    reason="Legacy receipt movement",
                    created_by=user.id,
                )
            )
            db.commit()
            item_id = item.id

        command.upgrade(alembic_cfg, "head")

        with engine.connect() as connection:
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            expected_heads = set(ScriptDirectory.from_config(alembic_cfg).get_heads())
            assert {revision} == expected_heads

            row = connection.execute(
                text(
                    "SELECT b.received_quantity, b.remaining_quantity, b.unit_cost, "
                    "b.receipt_unit_label, b.receipt_quantity, "
                    "b.base_units_per_receipt_unit, b.receipt_unit_cost, i.stock_unit "
                    "FROM inventory_batches b JOIN inventory_items i ON i.id = b.item_id "
                    "WHERE b.id = :batch_id"
                ),
                {"batch_id": batch_id},
            ).mappings().one()

            assert row["received_quantity"] == Decimal("10.000")
            assert row["remaining_quantity"] == Decimal("7.000")
            assert row["unit_cost"] == Decimal("2.75000000")
            assert row["receipt_unit_label"] == "capsule"
            assert row["receipt_quantity"] == Decimal("10.000")
            assert row["base_units_per_receipt_unit"] == Decimal("1.000000")
            assert row["receipt_unit_cost"] == Decimal("2.75")
            assert row["stock_unit"] == "capsule"

            trigger_names = set(
                connection.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
                ).scalars()
            )
            assert "stock_movements_no_update" in trigger_names
            assert "stock_movements_no_delete" in trigger_names
            assert "supplier_return_lines_no_update" in trigger_names
            assert "supplier_return_lines_no_delete" in trigger_names

        with pytest.raises(IntegrityError, match="stock_movements are append-only"):
            with engine.begin() as connection:
                connection.execute(
                    text("UPDATE stock_movements SET reason = 'tampered' WHERE movement_code = 'MIGRATION-LEGACY-MOVE'")
                )

        with engine.connect() as connection:
            conversion_count = connection.execute(
                text("SELECT COUNT(*) FROM inventory_unit_conversions WHERE inventory_item_id = :item_id"),
                {"item_id": item_id},
            ).scalar_one()
            assert conversion_count == 0
    finally:
        engine.dispose()
