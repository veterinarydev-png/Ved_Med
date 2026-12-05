from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from decimal import Decimal
from datetime import datetime, timezone

SERVER_SOURCE = Path(__file__).resolve().parents[1] / "apps" / "server"
sys.path.insert(0, str(SERVER_SOURCE))

from cryptography.exceptions import InvalidTag
from sqlalchemy import select, text

from app.audit import append_audit, verify_audit_chain
from app.backup_tool import create_backup, decrypt_backup, restore_backup
from app.database import SessionLocal, engine
from app.models import (AuditEvent, Attachment, CashbookEntry, InventoryAdjustment, InventoryBatch, InventoryItem, InventoryReceipt, InventoryUnitConversion, Owner, Pet, SupplierCreditSettlement, SupplierReturn, SupplierReturnLine, User, Visit)
from app.security import hash_password
from app.schema_guard import get_database_migration_heads, get_expected_migration_heads


PASSPHRASE = "VetMed-PostgreSQL-CI-Backup-Restore-2026"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def command_version(command: str) -> int:
    require(shutil.which(command) is not None, f"{command} is not installed on this CI runner.")
    result = subprocess.run(
        [command, "--version"],
        check=True,
        capture_output=True,
        text=True,
    )
    match = re.search(r"\)\s+(\d+)(?:\.\d+)?", result.stdout)
    require(match is not None, f"Could not read {command} version: {result.stdout.strip()}")
    return int(match.group(1))


def main() -> None:
    database_url = os.environ.get("VETMED_DATABASE_URL", "").strip()
    require(
        database_url.startswith(("postgresql://", "postgresql+psycopg://")),
        "VETMED_DATABASE_URL must point to PostgreSQL.",
    )

    with engine.connect() as connection:
        server_version = int(connection.execute(text("SHOW server_version_num")).scalar_one())
        require(170000 <= server_version < 180000, f"Expected PostgreSQL 17, got {server_version}.")
        expected_heads = get_expected_migration_heads(SERVER_SOURCE)
        current_heads = get_database_migration_heads(connection)
        require(
            current_heads == expected_heads,
            f"Unexpected Alembic heads before backup: expected {sorted(expected_heads)}, received {sorted(current_heads)}",
        )

    dump_major = command_version("pg_dump")
    restore_major = command_version("pg_restore")
    require(dump_major == 17, f"Expected pg_dump 17, got major version {dump_major}.")
    require(restore_major == 17, f"Expected pg_restore 17, got major version {restore_major}.")

    suffix = uuid.uuid4().hex[:12]
    owner_code = f"PGB-OWN-{suffix}"
    pet_code = f"PGB-PET-{suffix}"
    visit_code = f"PGB-VIS-{suffix}"
    attachment_name = f"pg-backup-{suffix}.txt"
    after_snapshot_owner_code = f"AFTER-{suffix}"
    original_owner_name = f"Backup Restore Probe {suffix}"
    original_attachment = f"original attachment bytes {suffix}".encode("utf-8")

    with tempfile.TemporaryDirectory(prefix="vetmed-postgres-backup-restore-") as temporary:
        root = Path(temporary)
        backup_dir = root / "backups"
        data_dir = root / "clinic-data"
        uploads = data_dir / "uploads"
        backup_dir.mkdir(parents=True)
        uploads.mkdir(parents=True)
        attachment_path = uploads / attachment_name
        attachment_path.write_bytes(original_attachment)

        with SessionLocal() as db:
            user = User(
                username=f"pg-backup-{suffix}",
                full_name="PostgreSQL Backup Restore Probe",
                password_hash=hash_password(f"CI-only-{uuid.uuid4().hex}-Strong!"),
                is_admin=True,
                is_active=True,
            )
            owner = Owner(
                owner_code=owner_code,
                full_name=original_owner_name,
                phone="01000000000",
            )
            pet = Pet(
                pet_code=pet_code,
                owner=owner,
                name="Backup Restore Patient",
                species="Dog",
                medical_history={"backup_restore_probe": suffix},
            )
            db.add_all([user, owner, pet])
            db.flush()

            visit = Visit(
                visit_code=visit_code,
                pet=pet,
                chief_complaint=f"PostgreSQL backup/restore probe {suffix}",
                visited_at=datetime.now(timezone.utc),
                created_by=user.id,
            )
            db.add(visit)
            db.flush()

            db.add(
                Attachment(
                    pet_id=pet.id,
                    visit_id=visit.id,
                    original_name="PostgreSQL backup restore probe.txt",
                    stored_name=attachment_name,
                    content_type="text/plain",
                    size_bytes=len(original_attachment),
                    sha256=hashlib.sha256(original_attachment).hexdigest(),
                    uploaded_by=user.id,
                )
            )

            inventory_item = InventoryItem(
                sku=f"PGB-SKU-{suffix}",
                name="PostgreSQL Backup Restore Inventory Probe",
                category="consumable",
                stock_unit="unit",
                created_by=user.id,
            )
            receipt = InventoryReceipt(
                receipt_code=f"PGB-RCV-{suffix}",
                supplier=f"PostgreSQL Backup Supplier {suffix}",
                status="unpaid",
                total_cost=Decimal("0.00"),
                created_by=user.id,
            )
            db.add_all([inventory_item, receipt])
            db.flush()

            package_conversion = InventoryUnitConversion(
                inventory_item_id=inventory_item.id,
                unit_label=f"box-{suffix}",
                base_units_per_package=Decimal("5.000000"),
                version=1,
                is_active=True,
                created_by=user.id,
            )
            db.add(package_conversion)
            db.flush()

            batch = InventoryBatch(
                item_id=inventory_item.id,
                receipt_id=receipt.id,
                unit_conversion_id=package_conversion.id,
                receipt_unit_label=package_conversion.unit_label,
                receipt_quantity=Decimal("1.000"),
                base_units_per_receipt_unit=Decimal("5.000000"),
                receipt_unit_cost=Decimal("10.00"),
                batch_number=f"PGB-LOT-{suffix}",
                received_quantity=Decimal("5.000"),
                remaining_quantity=Decimal("4.000"),
                unit_cost=Decimal("2.00000000"),
                created_by=user.id,
            )
            db.add(batch)
            db.flush()

            adjustment = InventoryAdjustment(
                batch_id=batch.id,
                direction="out",
                quantity=Decimal("1.000"),
                reason="Backup restore probe supplier return",
                created_by=user.id,
            )
            db.add(adjustment)
            db.flush()

            supplier_return = SupplierReturn(
                return_code=f"PGB-SRT-{suffix}",
                supplier=receipt.supplier,
                credit_note_number=f"PGB-CN-{suffix}",
                reason="Backup restore probe return",
                total_credit=Decimal("2.00"),
                status="partially_settled",
                created_by=user.id,
            )
            db.add(supplier_return)
            db.flush()

            return_line = SupplierReturnLine(
                supplier_return_id=supplier_return.id,
                batch_id=batch.id,
                adjustment_id=adjustment.id,
                sku=inventory_item.sku,
                item_name=inventory_item.name,
                batch_number=batch.batch_number,
                quantity=Decimal("1.000"),
                unit_cost=Decimal("2.00"),
                credit_total=Decimal("2.00"),
            )
            settlement = SupplierCreditSettlement(
                supplier_return_id=supplier_return.id,
                amount=Decimal("0.50"),
                method="bank_transfer",
                reference=f"PGB-SETTLE-{suffix}",
                received_at=datetime.now(timezone.utc),
                created_by=user.id,
            )
            db.add_all([return_line, settlement])
            db.flush()
            cashbook_settlement = CashbookEntry(
                entry_code=f"PGB-CB-{suffix}",
                direction="income",
                source_type="supplier_credit_settlement",
                source_id=settlement.id,
                category="supplier_refund",
                description=f"Supplier refund {supplier_return.return_code}",
                amount=Decimal("0.50"),
                currency="EGP",
                method="bank_transfer",
                reference=settlement.reference,
                occurred_at=settlement.received_at,
                created_by=user.id,
            )
            db.add(cashbook_settlement)

            append_audit(
                db,
                actor=user,
                action="POSTGRES_BACKUP_RESTORE_PROBE",
                entity_type="pet",
                entity_id=pet.id,
                new_value={"probe": suffix, "checkpoint": "before-backup"},
                device_id="GITHUB_ACTIONS",
                ip_address="127.0.0.1",
            )
            db.commit()
            owner_id = owner.id
            pet_id = pet.id
            visit_id = visit.id
            user_id = user.id
            supplier_return_id = supplier_return.id
            initial_settlement_id = settlement.id
            initial_cashbook_id = cashbook_settlement.id
            inventory_batch_id = batch.id
            package_conversion_id = package_conversion.id
            valid, first_invalid = verify_audit_chain(db)
            require(valid, f"Audit chain was invalid before backup at event {first_invalid}.")

        backup_path = create_backup(backup_dir, database_url, data_dir, PASSPHRASE)
        require(backup_path.is_file() and backup_path.stat().st_size > 128, "Encrypted backup file was not created.")

        with tempfile.TemporaryDirectory(prefix="vetmed-postgres-backup-verify-") as verify_dir:
            manifest = decrypt_backup(backup_path, PASSPHRASE, Path(verify_dir))
            manifest_paths = {item["path"] for item in manifest["files"]}
            require("database.dump" in manifest_paths, "PostgreSQL custom-format dump is missing from backup.")
            require(f"uploads/{attachment_name}" in manifest_paths, "Probe attachment is missing from backup.")
            info_path = Path(verify_dir) / "payload" / "backup-info.json"
            info = json.loads(info_path.read_text(encoding="utf-8"))
            require(info.get("database_engine") == "postgresql", "Backup metadata does not identify PostgreSQL.")

        with tempfile.TemporaryDirectory(prefix="vetmed-postgres-wrong-passphrase-") as wrong_dir:
            try:
                decrypt_backup(backup_path, "Wrong-PostgreSQL-Passphrase-2026", Path(wrong_dir))
            except InvalidTag:
                pass
            else:
                raise RuntimeError("An incorrect backup passphrase was accepted.")

        # Mutate the live state after the snapshot: change a patient-owner field,
        # remove a clinical visit, add a post-snapshot owner and alter both the
        # original attachment and the upload directory contents.
        with SessionLocal() as db:
            owner = db.get(Owner, owner_id)
            visit = db.get(Visit, visit_id)
            supplier_return = db.get(SupplierReturn, supplier_return_id)
            require(owner is not None and visit is not None, "Probe rows disappeared before mutation.")
            require(supplier_return is not None, "Supplier credit note disappeared before mutation.")
            owner.full_name = "Changed After Backup"
            db.delete(visit)
            supplier_return.status = "settled"
            late_settlement = SupplierCreditSettlement(
                supplier_return_id=supplier_return.id,
                amount=Decimal("1.50"),
                method="cash",
                reference=f"PGB-LATE-SETTLE-{suffix}",
                received_at=datetime.now(timezone.utc),
                created_by=user_id,
            )
            db.add(late_settlement)
            db.flush()
            late_cashbook_entry = CashbookEntry(
                entry_code=f"PGB-LATE-CB-{suffix}",
                direction="income",
                source_type="supplier_credit_settlement",
                source_id=late_settlement.id,
                category="supplier_refund",
                description=f"Late supplier refund {supplier_return.return_code}",
                amount=Decimal("1.50"),
                currency="EGP",
                method="cash",
                reference=late_settlement.reference,
                occurred_at=late_settlement.received_at,
                created_by=user_id,
            )
            db.add(late_cashbook_entry)
            db.add(
                Owner(
                    owner_code=after_snapshot_owner_code,
                    full_name="Must disappear after restore",
                    phone="01000000001",
                )
            )
            db.commit()
            late_settlement_id = late_settlement.id
            late_cashbook_id = late_cashbook_entry.id

        attachment_path.write_bytes(b"corrupted after backup")
        (uploads / f"late-{suffix}.txt").write_text("must not survive restore", encoding="utf-8")

        # The API is not running in this disposable CI job. Dispose SQLAlchemy's
        # pooled connections before the destructive maintenance restore.
        engine.dispose()
        restore_backup(backup_path, database_url, data_dir, PASSPHRASE, confirm=True)
        engine.dispose()

        with SessionLocal() as db:
            restored_owner = db.scalar(select(Owner).where(Owner.owner_code == owner_code))
            restored_pet = db.scalar(select(Pet).where(Pet.pet_code == pet_code))
            restored_visit = db.scalar(select(Visit).where(Visit.visit_code == visit_code))
            restored_attachment = db.scalar(
                select(Attachment).where(Attachment.stored_name == attachment_name)
            )
            late_owner = db.scalar(select(Owner).where(Owner.owner_code == after_snapshot_owner_code))
            revision = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
            valid, first_invalid = verify_audit_chain(db)
            probe_event = db.scalar(
                select(AuditEvent).where(AuditEvent.action == "POSTGRES_BACKUP_RESTORE_PROBE")
            )
            restored_return = db.get(SupplierReturn, supplier_return_id)
            restored_batch = db.get(InventoryBatch, inventory_batch_id)
            restored_package_conversion = db.get(InventoryUnitConversion, package_conversion_id)
            restored_return_line = db.scalar(
                select(SupplierReturnLine).where(SupplierReturnLine.supplier_return_id == supplier_return_id)
            )
            restored_settlements = db.scalars(
                select(SupplierCreditSettlement)
                .where(SupplierCreditSettlement.supplier_return_id == supplier_return_id)
                .order_by(SupplierCreditSettlement.id)
            ).all()
            restored_initial_cashbook = db.get(CashbookEntry, initial_cashbook_id)
            missing_late_settlement = db.get(SupplierCreditSettlement, late_settlement_id)
            missing_late_cashbook = db.get(CashbookEntry, late_cashbook_id)

            require(
                {revision} == expected_heads,
                f"Restore changed Alembic revision: received {revision!r}, expected {sorted(expected_heads)}.",
            )
            require(restored_owner is not None and restored_owner.id == owner_id, "Original owner row was not restored.")
            require(restored_owner.full_name == original_owner_name, "Owner field did not return to its backup value.")
            require(restored_pet is not None and restored_pet.id == pet_id, "Original patient row was not restored.")
            require(
                restored_pet.medical_history == {"backup_restore_probe": suffix},
                "Patient medical history did not return to its backup value.",
            )
            require(restored_visit is not None and restored_visit.id == visit_id, "Deleted clinical visit was not restored.")
            require(restored_attachment is not None, "Attachment metadata row was not restored.")
            require(late_owner is None, "A row created after the snapshot incorrectly survived restore.")
            require(probe_event is not None and probe_event.actor_user_id == user_id, "Audit event was not restored.")
            require(restored_batch is not None, "Inventory batch was not restored.")
            require(restored_package_conversion is not None, "Package-unit conversion was not restored.")
            require(restored_batch.unit_conversion_id == package_conversion_id, "Batch package-unit reference was not restored.")
            require(restored_batch.receipt_unit_label == f"box-{suffix}", "Batch package-unit label snapshot was not restored.")
            require(restored_batch.receipt_quantity == Decimal("1.000"), "Batch package quantity snapshot was not restored.")
            require(restored_batch.base_units_per_receipt_unit == Decimal("5.000000"), "Batch conversion factor snapshot was not restored.")
            require(restored_batch.receipt_unit_cost == Decimal("10.00"), "Batch package cost snapshot was not restored.")
            require(restored_package_conversion.base_units_per_package == Decimal("5.000000"), "Package conversion definition factor was not restored.")
            require(restored_return is not None, "Supplier credit note was not restored.")
            require(restored_return.status == "partially_settled", "Supplier credit status did not revert to the backup snapshot.")
            require(restored_return.total_credit == Decimal("2.00"), "Supplier credit-note total did not restore.")
            require(restored_return_line is not None and restored_return_line.quantity == Decimal("1.000"), "Supplier return line snapshot was not restored.")
            require(len(restored_settlements) == 1, "Supplier settlement history does not match the backup snapshot.")
            require(restored_settlements[0].id == initial_settlement_id and restored_settlements[0].amount == Decimal("0.50"), "Original partial settlement did not restore.")
            require(restored_initial_cashbook is not None and restored_initial_cashbook.amount == Decimal("0.50"), "Original supplier refund cashbook row did not restore.")
            require(missing_late_settlement is None, "A post-snapshot supplier settlement incorrectly survived restore.")
            require(missing_late_cashbook is None, "A post-snapshot supplier cashbook entry incorrectly survived restore.")
            require(valid, f"Audit hash chain failed after restore at event {first_invalid}.")

        restored_bytes = attachment_path.read_bytes()
        require(
            restored_bytes == original_attachment,
            "Attachment contents were not restored byte-for-byte.",
        )
        require(
            not (uploads / f"late-{suffix}.txt").exists(),
            "A post-snapshot upload incorrectly survived restore.",
        )
        require(backup_path.is_file(), "The original encrypted backup was removed during restore.")

    print("PostgreSQL 17 encrypted backup creation: PASS")
    print("VMBK02 manifest + SHA-256 verification: PASS")
    print("Wrong-passphrase rejection: PASS")
    print("PostgreSQL 17 database restore: PASS")
    print("Owner, patient, medical history and deleted clinical visit restored: PASS")
    print("Attachment metadata + byte-for-byte file restore: PASS")
    print("Post-snapshot database rows and uploads removed: PASS")
    print("Audit event + hash-chain verification after restore: PASS")
    print("PostgreSQL backup/restore acceptance: PASS")


if __name__ == "__main__":
    main()
