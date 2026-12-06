from __future__ import annotations

import hashlib
import os
import sys
import uuid
from pathlib import Path
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import create_engine, delete, inspect, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

SERVER_SOURCE = Path(__file__).resolve().parents[1] / "apps" / "server"
sys.path.insert(0, str(SERVER_SOURCE))

from app.schema_guard import get_database_migration_heads, get_expected_migration_heads
from app.models import (
    AuditEvent,
    CashbookEntry,
    InventoryBatch,
    InventoryDispense,
    InventoryItem,
    InventoryReceipt,
    InventoryUnitConversion,
    Owner,
    Pet,
    StockMovement,
    SupplierReturn,
    SupplierReturnLine,
    SupplierCreditSettlement,
    InventoryAdjustment,
    User,
    Vaccination,
    Visit,
)



def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def expect_append_only_rejection(
    session: Session,
    model: type,
    row_id: int,
    label: str,
    update_values: dict[str, object],
) -> int:
    rejected = 0
    for operation in ("UPDATE", "DELETE"):
        try:
            with session.begin_nested():
                if operation == "UPDATE":
                    session.execute(
                        update(model).where(model.id == row_id).values(**update_values)
                    )
                else:
                    session.execute(delete(model).where(model.id == row_id))
        except DBAPIError as exc:
            detail = str(getattr(exc, "orig", exc)).lower()
            require(
                "append-only" in detail,
                f"{label} {operation} failed for an unexpected reason: {detail}",
            )
            rejected += 1
        else:
            raise RuntimeError(
                f"{label} {operation} was accepted; the PostgreSQL append-only trigger is missing or ineffective."
            )
    return rejected


def expect_conversion_guard_rejection(session: Session, model, row_id: int, field_values: dict[str, object] | None, operation: str, expected_text: str) -> int:
    try:
        with session.begin_nested():
            if operation == "UPDATE":
                session.execute(update(model).where(model.id == row_id).values(**(field_values or {})))
            else:
                session.execute(delete(model).where(model.id == row_id))
    except DBAPIError as exc:
        detail = str(getattr(exc, "orig", exc)).lower()
        require(expected_text in detail, f"Package conversion {operation} failed for an unexpected reason: {detail}")
        return 1
    raise RuntimeError(f"Package conversion {operation} unexpectedly succeeded.")


def main() -> None:
    database_url = os.environ.get("VETMED_DATABASE_URL", "").strip()
    require(
        database_url.startswith(("postgresql://", "postgresql+psycopg://")),
        "VETMED_DATABASE_URL must point to PostgreSQL for this acceptance check.",
    )

    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            server_version = int(connection.execute(text("SHOW server_version_num")).scalar_one())
            require(
                170000 <= server_version < 180000,
                f"Expected PostgreSQL 17, received server_version_num={server_version}.",
            )
            expected_heads = get_expected_migration_heads(SERVER_SOURCE)
            current_heads = get_database_migration_heads(connection)
            require(
                current_heads == expected_heads,
                f"Expected Alembic heads {sorted(expected_heads)}, received {sorted(current_heads)}.",
            )
            required_tables = {
                "users", "owners", "pets", "visits", "audit_events",
                "expenses", "cashbook_entries", "inventory_items",
                "inventory_receipts", "inventory_batches",
                "stock_movements", "inventory_dispenses", "supplier_returns", "supplier_return_lines", "supplier_credit_settlements", "inventory_unit_conversions",
            }
            existing_tables = set(
                connection.execute(
                    text(
                        "SELECT tablename FROM pg_tables "
                        "WHERE schemaname = current_schema()"
                    )
                ).scalars()
            )
            missing = sorted(required_tables - existing_tables)
            require(not missing, f"PostgreSQL schema is missing tables: {', '.join(missing)}")

            invoice_item_fks = {
                tuple(item.get("constrained_columns", [])): item.get("referred_table")
                for item in inspect(connection).get_foreign_keys("invoice_items")
            }
            require(
                invoice_item_fks.get(("inventory_item_id",)) == "inventory_items",
                "Invoice inventory item foreign key is missing.",
            )
            require(
                invoice_item_fks.get(("unit_conversion_id",)) == "inventory_unit_conversions",
                "Invoice package-unit foreign key is missing.",
            )
            dispense_fks = {
                tuple(item.get("constrained_columns", [])): item.get("referred_table")
                for item in inspect(connection).get_foreign_keys("inventory_dispenses")
            }
            require(
                dispense_fks.get(("invoice_item_id",)) == "invoice_items",
                "Invoice dispense foreign key is missing.",
            )
            dispense_checks = {
                item.get("name"): item.get("sqltext", "")
                for item in inspect(connection).get_check_constraints("inventory_dispenses")
            }
            require(
                "invoice_item_id" in dispense_checks.get("ck_inventory_dispense_single_source", ""),
                "Inventory dispense source check does not permit invoice lines exclusively.",
            )
            stock_checks = {
                item.get("name"): item.get("sqltext", "")
                for item in inspect(connection).get_check_constraints("stock_movements")
            }
            require(
                "'invoice'" in stock_checks.get("ck_stock_movement_source_type", ""),
                "Stock movement source check does not permit invoice posting.",
            )

        factory = sessionmaker(bind=engine, expire_on_commit=False)
        suffix = uuid.uuid4().hex[:12]
        with factory() as session:
            # All probe rows are rolled back; CI leaves no fixture data behind.
            user = User(
                username=f"pg-acceptance-{suffix}",
                full_name="PostgreSQL Acceptance Probe",
                password_hash="not-a-real-password-hash",
                is_admin=True,
                is_active=True,
            )
            owner = Owner(
                owner_code=f"PG-{suffix}",
                full_name="PostgreSQL Acceptance Owner",
                phone="+200000000000",
            )
            pet = Pet(
                pet_code=f"PG-PET-{suffix}",
                owner=owner,
                name="Acceptance Probe",
                species="Dog",
            )
            session.add_all([user, owner, pet])
            session.flush()

            visit = Visit(
                visit_code=f"PG-VIS-{suffix}",
                pet=pet,
                chief_complaint="PostgreSQL migration acceptance",
                created_by=user.id,
            )
            session.add(visit)
            session.flush()

            vaccination = Vaccination(
                visit_id=visit.id,
                pet_id=pet.id,
                vaccine_name="Acceptance probe vaccine",
                administered_at=datetime.now(timezone.utc),
            )
            item = InventoryItem(
                sku=f"PG-SKU-{suffix}",
                name="PostgreSQL Acceptance Item",
                category="medication",
                stock_unit="unit",
                created_by=user.id,
            )
            receipt = InventoryReceipt(
                receipt_code=f"PG-RCP-{suffix}",
                supplier="Acceptance probe supplier",
                status="unpaid",
                total_cost=Decimal("0.00"),
                created_by=user.id,
            )
            session.add_all([vaccination, item, receipt])
            session.flush()

            conversion = InventoryUnitConversion(
                inventory_item_id=item.id,
                unit_label=f"pack-{suffix}",
                base_units_per_package=Decimal("10.000000"),
                version=1,
                is_active=True,
                created_by=user.id,
            )
            session.add(conversion)
            session.flush()

            batch = InventoryBatch(
                item_id=item.id,
                receipt_id=receipt.id,
                unit_conversion_id=conversion.id,
                receipt_unit_label=conversion.unit_label,
                receipt_quantity=Decimal("1.000"),
                base_units_per_receipt_unit=Decimal("10.000000"),
                receipt_unit_cost=Decimal("10.00"),
                batch_number=f"PG-BATCH-{suffix}",
                received_quantity=Decimal("10.000"),
                remaining_quantity=Decimal("10.000"),
                unit_cost=Decimal("1.00000000"),
                created_by=user.id,
            )
            session.add(batch)
            session.flush()

            supplier_return = SupplierReturn(
                return_code=f"PG-SRT-{suffix}",
                supplier=receipt.supplier,
                credit_note_number=f"PG-CN-{suffix}",
                reason="PostgreSQL supplier-return acceptance probe",
                total_credit=Decimal("1.00"),
                status="issued",
                created_by=user.id,
            )
            session.add(supplier_return)
            adjustment = InventoryAdjustment(
                batch_id=batch.id,
                direction="out",
                quantity=Decimal("1.000"),
                reason="PostgreSQL supplier-return acceptance probe",
                created_by=user.id,
            )
            session.add(adjustment)
            session.flush()
            supplier_return_line = SupplierReturnLine(
                supplier_return_id=supplier_return.id,
                batch_id=batch.id,
                adjustment_id=adjustment.id,
                sku=item.sku,
                item_name=item.name,
                batch_number=batch.batch_number,
                quantity=Decimal("1.000"),
                unit_cost=Decimal("1.00"),
                credit_total=Decimal("1.00"),
            )
            settlement = SupplierCreditSettlement(
                supplier_return_id=supplier_return.id,
                amount=Decimal("0.50"),
                method="cash",
                reference=f"PG-SETTLE-{suffix}",
                received_at=datetime.now(timezone.utc),
                created_by=user.id,
            )
            session.add_all([supplier_return_line, settlement])
            session.flush()
            # Settlement state is mutable, but the source credit-note snapshot and
            # its itemized return lines must reject ordinary UPDATE/DELETE.
            supplier_return.status = "partially_settled"
            session.flush()

            audit_event = AuditEvent(
                actor_user_id=user.id,
                action="POSTGRES_ACCEPTANCE",
                entity_type="acceptance_probe",
                entity_id=suffix,
                device_id="GITHUB_ACTIONS",
                ip_address="127.0.0.1",
                previous_hash="0" * 64,
                event_hash=hashlib.sha256(uuid.uuid4().bytes).hexdigest(),
            )
            cashbook_entry = CashbookEntry(
                entry_code=f"PG-CB-{suffix}",
                direction="income",
                source_type="supplier_credit_settlement",
                source_id=settlement.id,
                category="supplier_refund",
                description="PostgreSQL supplier-credit settlement acceptance probe",
                amount=Decimal("1.00"),
                currency="EGP",
                method="cash",
                occurred_at=datetime.now(timezone.utc),
                created_by=user.id,
            )
            stock_movement = StockMovement(
                movement_code=f"PG-MOV-{suffix}",
                item_id=item.id,
                batch_id=batch.id,
                source_type="receipt",
                source_id=900000000 + int(suffix[:6], 16),
                direction="in",
                quantity=Decimal("1.000"),
                unit_cost=Decimal("1.00"),
                reason="PostgreSQL append-only acceptance probe",
                created_by=user.id,
            )
            dispense = InventoryDispense(
                vaccination_id=vaccination.id,
                inventory_item_id=item.id,
                dispensed_quantity=Decimal("1.000"),
                created_by=user.id,
            )
            session.add_all([audit_event, cashbook_entry, stock_movement, dispense])
            session.flush()

            rejected = 0
            rejected += expect_append_only_rejection(
                session, AuditEvent, audit_event.id, "audit_events",
                {"action": "POSTGRES_ACCEPTANCE_TAMPER"},
            )
            rejected += expect_append_only_rejection(
                session, CashbookEntry, cashbook_entry.id, "cashbook_entries",
                {"description": "tampered"},
            )
            rejected += expect_append_only_rejection(
                session, StockMovement, stock_movement.id, "stock_movements",
                {"reason": "tampered"},
            )
            rejected += expect_append_only_rejection(
                session, InventoryDispense, dispense.id, "inventory_dispenses",
                {"dispensed_quantity": Decimal("2.000")},
            )
            rejected += expect_append_only_rejection(
                session, SupplierCreditSettlement, settlement.id, "supplier_credit_settlements",
                {"amount": Decimal("0.75")},
            )
            rejected += expect_append_only_rejection(
                session, SupplierReturn, supplier_return.id, "supplier_returns",
                {"total_credit": Decimal("2.00")},
            )
            rejected += expect_append_only_rejection(
                session, SupplierReturn, supplier_return.id, "supplier_returns",
                {"status": "invalid"},
            )
            rejected += expect_append_only_rejection(
                session, SupplierReturnLine, supplier_return_line.id, "supplier_return_lines",
                {"quantity": Decimal("2.000")},
            )
            # Deactivation is the only allowed update. The immutable definition
            # cannot be altered, reactivated or deleted after it has been created.
            conversion.is_active = False
            session.flush()
            conversion_rejected = 0
            conversion_rejected += expect_conversion_guard_rejection(
                session, InventoryUnitConversion, conversion.id,
                {"base_units_per_package": Decimal("20.000000")}, "UPDATE", "immutable",
            )
            conversion_rejected += expect_conversion_guard_rejection(
                session, InventoryUnitConversion, conversion.id,
                {"unit_label": "tampered"}, "UPDATE", "immutable",
            )
            conversion_rejected += expect_conversion_guard_rejection(
                session, InventoryUnitConversion, conversion.id,
                {"is_active": True}, "UPDATE", "immutable",
            )
            conversion_rejected += expect_conversion_guard_rejection(
                session, InventoryUnitConversion, conversion.id, None, "DELETE", "cannot be deleted",
            )
            require(rejected == 16, f"Expected 16 rejected ledger mutations, received {rejected}.")
            require(conversion_rejected == 4, f"Expected 4 rejected package-unit definition mutations, received {conversion_rejected}.")
            session.rollback()

        print(f"PostgreSQL 17 migration: PASS (Alembic heads {sorted(get_expected_migration_heads(SERVER_SOURCE))})")
        print("PostgreSQL append-only guards: PASS (16 UPDATE/DELETE attempts rejected across 7 protected ledger tables)")
        print("PostgreSQL package-unit immutability: PASS (3 definition mutations rejected)")
        print("PostgreSQL acceptance: PASS")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
