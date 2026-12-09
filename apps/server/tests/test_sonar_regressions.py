from __future__ import annotations

import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker

from app.audit import append_audit, verify_audit_chain
from app.backup_tool import (
    coordinated_backup_lock,
    coordinated_file_mutation_lock,
    create_backup,
    decrypt_backup,
    pg_env,
)
from app.database import Base
from app.models import AuditEvent, User


PASSPHRASE = "VetMed-Sonar-Regression-Tests-2026"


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


def test_login_throttle_uses_casefolded_username(client):
    variants = ["STAFF", "Staff", "sTaFf", "staff", "STAff", "stAFF", "StaFf", "STAFF"]
    for username in variants:
        response = client.post(
            "/api/auth/login",
            json={"username": username, "password": "DefinitelyWrong!2026"},
        )
        assert response.status_code == 401, response.text

    locked = client.post(
        "/api/auth/login",
        json={"username": "staff", "password": "StaffPass!2026"},
    )
    assert locked.status_code == 429, locked.text


def test_audit_patient_events_require_parent_pet_permission(client, admin_headers, staff_headers):
    _, _, visit = _create_patient_case(client, admin_headers, "Private Scope")
    user_id = _staff_id(client, admin_headers)
    _set_permissions(client, admin_headers, user_id, [
        {"permission_key": "audit.view", "allowed": True},
        {"permission_key": "visits.view", "allowed": True},
        {"permission_key": "pets.view", "allowed": False},
    ])

    response = client.get("/api/audit/events?limit=500", headers=staff_headers)
    assert response.status_code == 200, response.text
    assert not any(
        row["entity_type"] == "visit" and row["entity_id"] == str(visit["id"])
        for row in response.json()
    )


def test_inventory_audit_redaction_never_returns_hash_or_chain_values(client, admin_headers, staff_headers):
    item = client.post(
        "/api/inventory/items",
        headers=admin_headers,
        json={
            "sku": "SONAR-PRICE-001",
            "name": "Audit Price Redaction Probe",
            "category": "consumable",
            "stock_unit": "unit",
            "reorder_level": "0",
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
    assert "19.99" not in json.dumps(
        {"old_value": row["old_value"], "new_value": row["new_value"]},
        ensure_ascii=False,
    )
    assert "default_sale_price" not in json.dumps(row["new_value"], ensure_ascii=False)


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


def test_remote_postgres_backup_commands_require_verified_tls(tmp_path, monkeypatch):
    ca_file = tmp_path / "clinic-ca.pem"
    ca_file.write_text("test CA placeholder", encoding="ascii")
    monkeypatch.setenv("VETMED_DATABASE_SSL_ROOT_CERT", str(ca_file))

    _, env = pg_env("postgresql+psycopg://vetmed:secret@db.clinic.example:5432/vetmed")
    assert env["PGSSLMODE"] == "verify-full"
    assert env["PGSSLROOTCERT"] == str(ca_file.resolve())

    with pytest.raises(RuntimeError, match="verify-full"):
        pg_env(
            "postgresql+psycopg://vetmed:secret@db.clinic.example:5432/vetmed?sslmode=require"
        )

    _, local_env = pg_env("postgresql+psycopg://vetmed:secret@127.0.0.1:55432/vetmed")
    assert local_env["PGSSLMODE"] == "disable"


def test_backup_manifest_metadata_is_bounded_before_json_parse(tmp_path, monkeypatch):
    database = tmp_path / "clinic.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE probe (value TEXT NOT NULL)")
        connection.execute("INSERT INTO probe(value) VALUES ('snapshot')")
    data_dir = tmp_path / "data"
    (data_dir / "uploads").mkdir(parents=True)
    (data_dir / "uploads" / "patient.txt").write_text("attachment", encoding="utf-8")
    destination = tmp_path / "backups"
    destination.mkdir()

    archive = create_backup(
        destination,
        f"sqlite:///{database.as_posix()}",
        data_dir,
        PASSPHRASE,
    )
    monkeypatch.setattr("app.backup_tool.MAX_MANIFEST_BYTES", 16)
    with TemporaryDirectory(prefix="vetmed-manifest-limit-") as temporary:
        with pytest.raises(ValueError, match="metadata memory limit"):
            decrypt_backup(archive, PASSPHRASE, Path(temporary))


def test_sqlite_backup_waits_for_file_mutation_to_finish(tmp_path):
    database_url = f"sqlite:///{(tmp_path / 'clinic.sqlite').as_posix()}"
    mutation_entered = threading.Event()
    allow_mutation_to_finish = threading.Event()
    backup_entered = threading.Event()

    def mutate_file():
        with coordinated_file_mutation_lock(database_url):
            mutation_entered.set()
            assert allow_mutation_to_finish.wait(timeout=10)

    def take_backup():
        assert mutation_entered.wait(timeout=10)
        with coordinated_backup_lock(database_url):
            backup_entered.set()

    with ThreadPoolExecutor(max_workers=2) as executor:
        mutation_future = executor.submit(mutate_file)
        backup_future = executor.submit(take_backup)
        assert mutation_entered.wait(timeout=5)
        assert not backup_entered.wait(timeout=0.15)
        allow_mutation_to_finish.set()
        mutation_future.result(timeout=10)
        backup_future.result(timeout=10)

    assert backup_entered.is_set()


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
