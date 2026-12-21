from __future__ import annotations

import json
import threading
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.audit import _stable, append_audit, verify_audit_chain
from app.database import Base
from app.models import AuditEvent, User


def _create_patient_case(client, admin_headers, label: str):
    owner = client.post(
        "/api/owners",
        headers=admin_headers,
        json={"full_name": f"{label} Owner", "phone": "+201055500001"},
    )
    assert owner.status_code == 200, owner.text
    pet = client.post(
        f"/api/owners/{owner.json()['id']}/pets",
        headers=admin_headers,
        json={"name": f"{label} Pet", "species": "Dog"},
    )
    assert pet.status_code == 200, pet.text
    visit = client.post(
        f"/api/pets/{pet.json()['id']}/visits",
        headers=admin_headers,
        json={"chief_complaint": f"{label} clinical review"},
    )
    assert visit.status_code == 200, visit.text
    return owner.json(), pet.json(), visit.json()


def _staff_id(client, admin_headers) -> int:
    users = client.get("/api/users", headers=admin_headers)
    assert users.status_code == 200, users.text
    return next(row["id"] for row in users.json() if row["username"] == "staff")


def _set_permissions(client, admin_headers, user_id: int, permissions: list[dict]):
    response = client.put(
        f"/api/users/{user_id}/permissions",
        headers=admin_headers,
        json=permissions,
    )
    assert response.status_code == 200, response.text


def test_inventory_audit_redaction_never_returns_hash_or_chain_values(
    client, admin_headers, staff_headers
):
    item = client.post(
        "/api/inventory/items",
        headers=admin_headers,
        json={
            "sku": "SONAR-PRICE-001",
            "name": "Audit Price Redaction Probe",
            "category": "medication",
            "active_ingredient": "AuditProbe",
            "dosage_form": "tablet",
            "stock_unit": "tablet",
            "reorder_level": "2.000",
            "default_sale_price": "19.99",
        },
    )
    assert item.status_code == 200, item.text
    user_id = _staff_id(client, admin_headers)
    _set_permissions(client, admin_headers, user_id, [
        {"permission_key": "audit.view", "allowed": True},
        {"permission_key": "inventory.view", "allowed": True},
        {"permission_key": "finance.view", "allowed": False},
    ])

    response = client.get("/api/audit/events?limit=500", headers=staff_headers)
    assert response.status_code == 200, response.text
    row = next(
        entry for entry in response.json()
        if entry["entity_type"] == "inventory_item"
        and entry["entity_id"] == str(item.json()["id"])
    )
    assert row["previous_hash"] is None
    assert row["event_hash"] is None
    redacted = json.dumps(
        {"old_value": row["old_value"], "new_value": row["new_value"]},
        ensure_ascii=False,
    )
    assert "19.99" not in redacted
    assert "default_sale_price" not in redacted


def test_visit_delete_preserves_invoice_and_anesthesia_without_their_permissions(
    client, admin_headers, staff_headers
):
    _, pet, invoiced_visit = _create_patient_case(client, admin_headers, "Invoice Retention")
    invoice = client.post(
        "/api/finance/invoices",
        headers=admin_headers,
        json={
            "visit_id": invoiced_visit["id"],
            "items": [{"description": "Consultation", "quantity": "1", "unit_price": "100"}],
        },
    )
    assert invoice.status_code == 200, invoice.text
    invoice_delete = client.delete(
        f"/api/visits/{invoiced_visit['id']}", headers=admin_headers
    )
    assert invoice_delete.status_code == 409

    anesthesia_visit = client.post(
        f"/api/pets/{pet['id']}/visits",
        headers=admin_headers,
        json={"chief_complaint": "Anesthesia retention"},
    )
    assert anesthesia_visit.status_code == 200, anesthesia_visit.text
    created = client.post(
        f"/api/visits/{anesthesia_visit.json()['id']}/anesthesia",
        headers=admin_headers,
        json={"asa_status": "II", "recovery_status": "recovering"},
    )
    assert created.status_code == 200, created.text

    staff_id = _staff_id(client, admin_headers)
    _set_permissions(client, admin_headers, staff_id, [
        {"permission_key": "visits.delete", "allowed": True},
    ])
    anesthesia_delete = client.delete(
        f"/api/visits/{anesthesia_visit.json()['id']}", headers=staff_headers
    )
    assert anesthesia_delete.status_code == 409

    preserved = client.get(
        f"/api/visits/{anesthesia_visit.json()['id']}/anesthesia",
        headers=admin_headers,
    )
    assert preserved.status_code == 200, preserved.text
    assert len(preserved.json()) == 1
    patient_visits = client.get(f"/api/pets/{pet['id']}/visits", headers=admin_headers)
    assert patient_visits.status_code == 200, patient_visits.text
    assert any(row["id"] == invoiced_visit["id"] for row in patient_visits.json())
    assert any(row["id"] == anesthesia_visit.json()["id"] for row in patient_visits.json())


def test_concurrent_sqlite_receipt_payment_posts_one_cashbook_expense(
    client, admin_headers
):
    item = client.post(
        "/api/inventory/items",
        headers=admin_headers,
        json={
            "sku": "SONAR-PAY-RACE-001",
            "name": "Concurrent Payment Probe",
            "category": "medication",
            "active_ingredient": "RaceProbe",
            "dosage_form": "tablet",
            "stock_unit": "tablet",
            "reorder_level": "2.000",
            "default_sale_price": "3.50",
        },
    )
    assert item.status_code == 200, item.text

    receipt = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Concurrent Payment Supplier",
            "reference": "SONAR-RACE-001",
            "paid": False,
            "items": [{
                "inventory_item_id": item.json()["id"],
                "batch_number": "SONAR-RACE-BATCH",
                "expiry_date": "2028-01-01",
                "quantity": "4.000",
                "unit_cost": "12.50",
            }],
        },
    )
    assert receipt.status_code == 200, receipt.text
    receipt_id = receipt.json()["id"]

    def pay(method: str) -> int:
        response = client.post(
            f"/api/inventory/receipts/{receipt_id}/pay",
            headers=admin_headers,
            json={"payment_method": method},
        )
        return response.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(pay, "cash"),
            executor.submit(pay, "bank_transfer"),
        ]
        statuses = sorted(future.result(timeout=20) for future in futures)

    assert statuses == [200, 409]
    cashbook = client.get("/api/finance/cashbook", headers=admin_headers)
    assert cashbook.status_code == 200, cashbook.text
    assert cashbook.json()["summary"]["total_expenses"] == "50.00"
    receipt_expenses = [
        row for row in cashbook.json()["entries"]
        if row["source_type"] == "expense" and row["category"] == "medicines"
    ]
    assert len(receipt_expenses) == 1


def test_concurrent_sqlite_audit_writers_keep_a_single_hash_chain(tmp_path):
    database_url = f"sqlite:///{(tmp_path / 'audit-concurrency.sqlite').as_posix()}"
    engine = create_engine(
        database_url,
        connect_args={"check_same_thread": False, "timeout": 20},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection, _record):
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=20000")
        finally:
            cursor.close()

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as db:
        actor = User(
            username="audit-concurrency",
            full_name="Audit Concurrency",
            password_hash="not-used-in-this-test",
            is_admin=True,
        )
        db.add(actor)
        db.commit()
        actor_id = actor.id

    writers = 8
    barrier = threading.Barrier(writers)

    def append_event(index: int):
        with factory() as db:
            actor = db.get(User, actor_id)
            barrier.wait(timeout=15)
            append_audit(
                db,
                actor=actor,
                action="CONCURRENCY_PROBE",
                entity_type="clinic",
                entity_id=index,
                new_value={"writer": index},
            )
            db.commit()

    try:
        with ThreadPoolExecutor(max_workers=writers) as executor:
            futures = [executor.submit(append_event, index) for index in range(writers)]
            for future in futures:
                future.result(timeout=30)

        with factory() as db:
            rows = db.scalars(select(AuditEvent).order_by(AuditEvent.id.asc())).all()
            assert len(rows) == writers
            assert verify_audit_chain(db) == (True, None)
            assert rows[0].previous_hash == "0" * 64
            assert all(
                rows[index].previous_hash == rows[index - 1].event_hash
                for index in range(1, len(rows))
            )
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()

def test_audit_decimal_serialization_preserves_exact_financial_and_inventory_precision():
    assert _stable(Decimal("0.00000008")) == '"0.00000008"'
    assert _stable(Decimal("123.45000000")) == '"123.45000000"'
    assert _stable({"unit_cost": Decimal("0.00000008")}) == '{"unit_cost": "0.00000008"}'

