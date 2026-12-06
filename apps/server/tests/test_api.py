from __future__ import annotations

from decimal import Decimal
from datetime import datetime, timezone
import uuid

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app.audit import verify_audit_chain
from app.database import get_db
from app import main
from app.main import app
from app.models import InventoryUnitConversion, Owner, SyncInbox, SyncCursor, SyncOutbox, SyncTombstone


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    ready = client.get("/health/ready")
    assert ready.status_code == 200, ready.text
    assert ready.json()["status"] == "ready"
    assert ready.json()["database"] == "reachable"
    assert ready.json()["storage"] == "writable"


def test_backup_verify_reports_non_destructive_restore_preflight(
    client, admin_headers, tmp_path, monkeypatch
):
    import sqlite3
    import app.backup_tool as backup_tool

    database = tmp_path / "clinic.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE preflight_probe (value TEXT NOT NULL)")
        connection.execute("INSERT INTO preflight_probe(value) VALUES ('valid')")
    data_dir = tmp_path / "data"
    uploads = data_dir / "uploads"
    uploads.mkdir(parents=True)
    (uploads / "patient.txt").write_text("attachment", encoding="utf-8")
    backup_dir = tmp_path / "backups"
    backup = backup_tool.create_backup(
        backup_dir,
        f"sqlite:///{database.as_posix()}",
        data_dir,
        "Long-Clinic-Backup-Passphrase-2026",
    )

    monkeypatch.setattr(main, "BACKUP_DIR", backup_dir)
    monkeypatch.setattr(main, "BACKUP_DIR_CONFIGURED", True)
    monkeypatch.setattr(main, "BACKUP_STORAGE_BACKEND", "local")
    monkeypatch.setattr(backup_tool, "DATABASE_URL", f"sqlite:///{database.as_posix()}")

    response = client.post(
        f"/api/backups/{backup.name}/verify",
        headers=admin_headers,
        json={"passphrase": "Long-Clinic-Backup-Passphrase-2026"},
    )

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["valid"] is True
    assert result["restore_preflight"]["ready"] is True
    assert result["restore_preflight"]["status"] == "preflight_passed"
    assert result["restore_preflight"]["database_check"] == "sqlite_integrity_ok"
    assert result["restore_preflight"]["storage_file_count"] == 1


def test_backup_download_requires_view_permission_and_is_audited(
    client, admin_headers, staff_headers, tmp_path, monkeypatch
):
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    filename = "VetMed_20261201_123456_123456.vmbak"
    payload = b"encrypted-backup-placeholder"
    (backup_dir / filename).write_bytes(payload)

    monkeypatch.setattr(main, "BACKUP_DIR", backup_dir)
    monkeypatch.setattr(main, "BACKUP_DIR_CONFIGURED", True)
    monkeypatch.setattr(main, "APP_ENV", "development")
    monkeypatch.setattr(main, "_cloud_backup_is_supported", lambda: True)

    denied = client.get(f"/api/backups/{filename}/download", headers=staff_headers)
    assert denied.status_code == 403

    response = client.get(f"/api/backups/{filename}/download", headers=admin_headers)
    assert response.status_code == 200, response.text
    assert response.content == payload
    assert filename in response.headers.get("content-disposition", "")
    assert response.headers.get("cache-control") == "no-store"

    events = client.get("/api/audit/events?limit=100", headers=admin_headers)
    assert events.status_code == 200, events.text
    assert any(
        row.get("action") == "BACKUP_DOWNLOAD"
        and row.get("entity_type") == "backup"
        and row.get("entity_id") == filename
        for row in events.json()
    )




def test_s3_backup_archive_store_create_list_and_download_api(
    client, admin_headers, tmp_path, monkeypatch
):
    import hashlib
    from datetime import datetime, timezone
    from pathlib import Path

    class MemoryArchiveStore:
        destination = "s3://vetmed-private-backups/vetmed/clinic-a/"

        def __init__(self):
            self.items = {}

        def check_health(self):
            return None

        def check_read_health(self):
            return None

        def check_write_health(self):
            return None

        def upload_file(self, source):
            data = Path(source).read_bytes()
            name = Path(source).name
            self.items[name] = data
            return {
                "filename": name,
                "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "modified_at": datetime.now(timezone.utc),
            }

        def list_backups(self):
            return [
                {
                    "filename": name,
                    "size_bytes": len(data),
                    "modified_at": datetime.now(timezone.utc),
                }
                for name, data in self.items.items()
            ]

        def download_file(self, filename, destination):
            Path(destination).parent.mkdir(parents=True, exist_ok=True)
            Path(destination).write_bytes(self.items[filename])
            return {
                "filename": filename,
                "size_bytes": len(self.items[filename]),
                "sha256": hashlib.sha256(self.items[filename]).hexdigest(),
                "modified_at": datetime.now(timezone.utc),
            }

    store = MemoryArchiveStore()
    monkeypatch.setattr(main, "BACKUP_STORAGE_BACKEND", "s3")
    monkeypatch.setattr(main, "BACKUP_S3_ENDPOINT_URL", "https://account-id.r2.cloudflarestorage.com")
    monkeypatch.setattr(main, "BACKUP_S3_BUCKET", "vetmed-private-backups")
    monkeypatch.setattr(main, "BACKUP_S3_ACCESS_KEY_ID", "server-access-key")
    monkeypatch.setattr(main, "BACKUP_S3_SECRET_ACCESS_KEY", "server-secret-key")
    monkeypatch.setattr(main, "_cloud_backup_is_supported", lambda: True)
    monkeypatch.setattr(main, "_get_s3_backup_store", lambda: store)
    monkeypatch.setattr(main, "_require_backup_storage", lambda **kwargs: store)
    monkeypatch.setattr(
        main, "get_storage_backend",
        lambda: type("LocalBackend", (), {"backend_name": "local", "is_local": True})(),
    )

    def fake_create(destination, database_url, data_dir, passphrase):
        output = Path(destination) / "VetMed_20261201_123456_123456.vmbak"
        output.write_bytes(b"VMBK02-encrypted-placeholder")
        return output

    monkeypatch.setattr(main, "create_encrypted_backup", fake_create)

    created = client.post(
        "/api/backups",
        headers=admin_headers,
        json={"passphrase": "Long-Clinic-Backup-Passphrase-2026"},
    )
    assert created.status_code == 200, created.text
    filename = created.json()["filename"]
    assert filename in store.items

    listed = client.get("/api/backups", headers=admin_headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()["storage_backend"] == "s3"
    assert listed.json()["destination"] == store.destination
    assert listed.json()["items"][0]["filename"] == filename
    assert "server-secret-key" not in listed.text
    assert "server-access-key" not in listed.text

    downloaded = client.get(
        f"/api/backups/{filename}/download",
        headers=admin_headers,
    )
    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.content == b"VMBK02-encrypted-placeholder"
    assert downloaded.headers.get("cache-control") == "no-store"


def test_owner_pet_visit_clinical_flow(client, staff_headers):
    owner = client.post("/api/owners", headers=staff_headers, json={"full_name": "Test Owner", "phone": "+201000000000"})
    assert owner.status_code == 200, owner.text
    owner_id = owner.json()["id"]
    pet = client.post(f"/api/owners/{owner_id}/pets", headers=staff_headers, json={"name": "Max", "species": "Dog", "breed": "Mixed", "sex": "Male"})
    assert pet.status_code == 200, pet.text
    pet_id = pet.json()["id"]
    visit = client.post(f"/api/pets/{pet_id}/visits", headers=staff_headers, json={"chief_complaint": "Vomiting", "history": "Started yesterday"})
    assert visit.status_code == 200, visit.text
    visit_id = visit.json()["id"]
    vital = client.post(f"/api/visits/{visit_id}/vitals", headers=staff_headers, json={"weight_kg": 12.5, "temperature_c": 38.6})
    assert vital.status_code == 200, vital.text
    diagnosis = client.post(f"/api/visits/{visit_id}/diagnoses", headers=staff_headers, json={"name": "Gastroenteritis", "status": "differential"})
    assert diagnosis.status_code == 200, diagnosis.text
    history = client.put(f"/api/pets/{pet_id}/medical-history", headers=staff_headers, json={"allergies": ["Chicken"], "chronic_conditions": []})
    assert history.status_code == 200, history.text
    detail = client.get(f"/api/pets/{pet_id}", headers=staff_headers)
    assert detail.status_code == 200
    assert detail.json()["pet"]["name"] == "Max"


def test_finance_is_denied_without_finance_permission(client, staff_headers):
    response = client.get("/api/finance/invoices", headers=staff_headers)
    assert response.status_code == 403


def test_admin_can_create_invoice_and_prevent_overpayment(client, admin_headers):
    owner = client.post("/api/owners", headers=admin_headers, json={"full_name": "Invoice Owner", "phone": "+201011111111"}).json()
    pet = client.post(f"/api/owners/{owner['id']}/pets", headers=admin_headers, json={"name": "Luna", "species": "Cat"}).json()
    visit = client.post(f"/api/pets/{pet['id']}/visits", headers=admin_headers, json={"chief_complaint": "Checkup"}).json()
    invoice = client.post("/api/finance/invoices", headers=admin_headers, json={"visit_id": visit["id"], "items": [{"description": "Consultation", "quantity": "1", "unit_price": "250"}]}).json()
    ok = client.post(f"/api/finance/invoices/{invoice['id']}/payments", headers=admin_headers, json={"amount": "200", "method": "cash"})
    assert ok.status_code == 200, ok.text
    bad = client.post(f"/api/finance/invoices/{invoice['id']}/payments", headers=admin_headers, json={"amount": "100", "method": "cash"})
    assert bad.status_code == 422



def test_invoice_detail_and_print_permissions_are_enforced_and_audited(client, admin_headers, staff_headers):
    owner = client.post("/api/owners", headers=admin_headers, json={"full_name": "Receipt Owner", "phone": "+201099999999"}).json()
    pet = client.post(f"/api/owners/{owner['id']}/pets", headers=admin_headers, json={"name": "Receipt Pet", "species": "Dog"}).json()
    visit = client.post(f"/api/pets/{pet['id']}/visits", headers=admin_headers, json={"chief_complaint": "Annual check"}).json()
    invoice = client.post("/api/finance/invoices", headers=admin_headers, json={
        "visit_id": visit["id"],
        "items": [{"description": "Consultation", "quantity": "1", "unit_price": "250.00"},
                  {"description": "Vaccine", "quantity": "1", "unit_price": "150.00"}],
        "discount": "20.00",
    }).json()
    assert client.post(f"/api/finance/invoices/{invoice['id']}/payments", headers=admin_headers, json={"amount": "100", "method": "cash", "reference": "cash-desk-1"}).status_code == 200
    assert client.post(f"/api/finance/invoices/{invoice['id']}/refunds", headers=admin_headers, json={"amount": "10", "method": "cash", "reference": "refund-1"}).status_code == 200

    denied_detail = client.get(f"/api/finance/invoices/{invoice['id']}", headers=staff_headers)
    denied_print = client.post(f"/api/finance/invoices/{invoice['id']}/print", headers=staff_headers)
    assert denied_detail.status_code == 403
    assert denied_print.status_code == 403

    detail = client.get(f"/api/finance/invoices/{invoice['id']}", headers=admin_headers)
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    assert payload["owner_phone"] == "+201099999999"
    assert payload["pet_name"] == "Receipt Pet"
    assert len(payload["items"]) == 2
    assert {row["kind"] for row in payload["payments"]} == {"payment", "refund"}
    assert payload["paid"] == "90.00"
    assert payload["outstanding"] == "290.00"

    printed = client.post(f"/api/finance/invoices/{invoice['id']}/print", headers=admin_headers)
    assert printed.status_code == 200, printed.text
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True
    events = client.get("/api/audit/events?limit=100", headers=admin_headers).json()
    matching = [event for event in events if event.get("entity_type") == "invoice" and event.get("entity_id") == str(invoice["id"])]
    assert any(event.get("action") == "VIEW_FINANCIAL_DETAIL" for event in matching)
    assert any(event.get("action") == "PRINT" for event in matching)

def test_permission_toggle_enforces_endpoint(client, admin_headers, staff_headers):
    staff = client.get("/api/users", headers=admin_headers).json()
    staff_id = next(x["id"] for x in staff if x["username"] == "staff")
    updated = client.put(f"/api/users/{staff_id}/permissions", headers=admin_headers, json=[{"permission_key": "owners.view", "allowed": False}])
    assert updated.status_code == 200
    denied = client.get("/api/owners", headers=staff_headers)
    assert denied.status_code == 403


def test_audit_chain_verifies_and_endpoint_available(client, admin_headers):
    created = client.post("/api/owners", headers=admin_headers, json={"full_name": "Audit Owner", "phone": "+201022222222"})
    assert created.status_code == 200
    endpoint = client.get("/api/audit/verify", headers=admin_headers)
    assert endpoint.status_code == 200, endpoint.text
    assert endpoint.json()["valid"] is True


def test_audit_feed_returns_actor_identity_and_incremental_events(client, admin_headers, staff_headers):
    first = client.post(
        "/api/owners",
        headers=staff_headers,
        json={"full_name": "First Staff Owner", "phone": "+201022200001"},
    )
    assert first.status_code == 200, first.text

    initial = client.get("/api/audit/events?limit=100", headers=admin_headers)
    assert initial.status_code == 200, initial.text
    rows = initial.json()
    first_event = next(
        row for row in rows
        if row["entity_type"] == "owner"
        and row["entity_id"] == str(first.json()["id"])
        and row["action"] == "CREATE"
    )
    assert first_event["actor_username"] == "staff"
    assert first_event["actor_name"] == "Clinic Staff"

    cursor = max(int(row["id"]) for row in rows)
    second = client.post(
        "/api/owners",
        headers=staff_headers,
        json={"full_name": "Second Staff Owner", "phone": "+201022200002"},
    )
    assert second.status_code == 200, second.text

    delta = client.get(
        f"/api/audit/events?after_id={cursor}&limit=100",
        headers=admin_headers,
    )
    assert delta.status_code == 200, delta.text
    new_rows = delta.json()
    assert new_rows
    assert all(int(row["id"]) > cursor for row in new_rows)
    assert any(
        row["entity_type"] == "owner"
        and row["entity_id"] == str(second.json()["id"])
        and row["actor_name"] == "Clinic Staff"
        for row in new_rows
    )


def test_admin_audit_stream_emits_staff_activity_as_server_sent_event(client, admin_headers, staff_headers):
    import json

    created = client.post(
        "/api/owners",
        headers=staff_headers,
        json={"full_name": "Streaming Audit Owner", "phone": "+201022200003"},
    )
    assert created.status_code == 200, created.text
    owner_id = str(created.json()["id"])

    event = None
    with client.stream(
        "GET",
        "/api/audit/stream?after_id=0",
        headers=admin_headers,
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"].startswith("no-cache")
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            payload = json.loads(line.partition(":")[2].strip())
            if payload.get("entity_type") == "owner" and payload.get("entity_id") == owner_id:
                event = payload
                break

    assert event is not None
    assert event["actor_username"] == "staff"
    assert event["actor_name"] == "Clinic Staff"
    assert event["action"] == "CREATE"


def test_new_staff_must_change_temporary_password_before_clinic_access(client, admin_headers):
    created = client.post(
        "/api/users",
        headers=admin_headers,
        json={"username": "firstday", "full_name": "First Day Staff", "password": "TempStaffPass!2026"},
    )
    assert created.status_code == 200, created.text
    assert created.json()["must_change_password"] is True
    assert created.json()["is_primary_admin"] is False

    login = client.post(
        "/api/auth/login",
        json={"username": "firstday", "password": "TempStaffPass!2026", "device_id": "FIRSTDAY-PC"},
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["must_change_password"] is True
    blocked = client.get("/api/owners", headers=headers)
    assert blocked.status_code == 403
    assert client.get("/api/auth/me/permissions", headers=headers).status_code == 403
    assert "change your temporary password" in blocked.json()["detail"]

    wrong_current_password = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": "NotTheTemporaryPassword", "new_password": "StaffSecurePass!2026"},
    )
    assert wrong_current_password.status_code == 400
    assert client.get("/api/auth/me", headers=headers).status_code == 200

    changed = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": "TempStaffPass!2026", "new_password": "StaffSecurePass!2026"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["must_change_password"] is False
    assert client.get("/api/owners", headers=headers).status_code == 200
    assert client.post(
        "/api/auth/login",
        json={"username": "firstday", "password": "TempStaffPass!2026", "device_id": "OLD-PASSWORD"},
    ).status_code == 401


def test_only_primary_admin_can_create_admins_or_manage_admin_accounts(client, admin_headers):
    created = client.post(
        "/api/users",
        headers=admin_headers,
        json={
            "username": "secondary-admin",
            "full_name": "Secondary Administrator",
            "password": "TempAdminPass!2026",
            "is_admin": True,
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["is_admin"] is True
    assert created.json()["is_primary_admin"] is False
    assert created.json()["must_change_password"] is True

    login = client.post(
        "/api/auth/login",
        json={"username": "secondary-admin", "password": "TempAdminPass!2026", "device_id": "ADMIN-PC"},
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    changed = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": "TempAdminPass!2026", "new_password": "SecondaryAdminPass!2026"},
    )
    assert changed.status_code == 200, changed.text

    denied_create = client.post(
        "/api/users",
        headers=headers,
        json={"username": "another-admin", "full_name": "Another Admin", "password": "AnotherAdminPass!2026", "is_admin": True},
    )
    assert denied_create.status_code == 403

    primary = next(row for row in client.get("/api/users", headers=admin_headers).json() if row["is_primary_admin"])
    assert client.put(
        f"/api/users/{primary['id']}/permissions",
        headers=headers,
        json=[{"permission_key": "users.view", "allowed": False}],
    ).status_code == 400
    assert client.patch(f"/api/users/{primary['id']}/disable", headers=headers).status_code == 403
    assert client.post(
        f"/api/users/{primary['id']}/reset-password",
        headers=headers,
        json={"new_password": "BlockedResetPass!2026"},
    ).status_code == 403


def test_password_reset_forces_the_employee_to_change_password(client, admin_headers):
    staff = next(row for row in client.get("/api/users", headers=admin_headers).json() if row["username"] == "staff")
    reset = client.post(
        f"/api/users/{staff['id']}/reset-password",
        headers=admin_headers,
        json={"new_password": "TempResetPass!2026"},
    )
    assert reset.status_code == 200, reset.text

    login = client.post(
        "/api/auth/login",
        json={"username": "staff", "password": "TempResetPass!2026", "device_id": "RESET-PC"},
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get("/api/owners", headers=headers).status_code == 403
    changed = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"current_password": "TempResetPass!2026", "new_password": "StaffAfterReset!2026"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["must_change_password"] is False


def test_database_allows_only_one_primary_administrator(client, admin_headers):
    from sqlalchemy.exc import IntegrityError
    from app.models import User

    factory = client.app.state.test_session_factory
    with factory() as db:
        db.add(User(
            username="duplicate-primary",
            full_name="Duplicate Primary",
            password_hash="not-used-in-test",
            is_admin=True,
            is_primary_admin=True,
        ))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def test_untracked_authenticated_api_actions_are_audited(client, admin_headers, staff_headers):
    response = client.get("/api/auth/me", headers=staff_headers)
    assert response.status_code == 200, response.text

    events = client.get("/api/audit/events?limit=100", headers=admin_headers)
    assert events.status_code == 200, events.text
    matching = [
        row for row in events.json()
        if row["action"] == "API_REQUEST"
        and row["entity_type"] == "api_request"
        and row["entity_id"] == "/api/auth/me"
        and row["field_name"] == "GET"
    ]
    assert matching
    assert matching[0]["actor_username"] == "staff"
    assert matching[0]["actor_name"] == "Clinic Staff"
    assert matching[0]["new_value"] == '{"status_code": 200}'


def test_unauthenticated_access_rejected(client):
    response = client.get("/api/owners")
    assert response.status_code == 401


def test_staff_cannot_grant_themselves_finance_permission(client, admin_headers, staff_headers):
    staff = client.get("/api/users", headers=admin_headers).json()
    staff_id = next(x["id"] for x in staff if x["username"] == "staff")
    # Even if the permission string is somehow granted, non-admins cannot delegate privileges.
    grant_attempt = client.put(f"/api/users/{staff_id}/permissions", headers=staff_headers, json=[{"permission_key": "finance.view", "allowed": True}])
    assert grant_attempt.status_code == 403
    assert client.get("/api/finance/invoices", headers=staff_headers).status_code == 403


def test_non_admin_cannot_create_admin(client, staff_headers):
    response = client.post("/api/users", headers=staff_headers, json={"username":"badadmin", "full_name":"Bad Admin", "password":"LongPassword!2026", "is_admin":True})
    assert response.status_code == 403


def test_audit_table_is_append_only(client, admin_headers):
    from sqlalchemy.exc import IntegrityError
    from app.models import AuditEvent
    db_factory = client.app.state.test_session_factory
    with db_factory() as db:
        event = db.query(AuditEvent).first()
        assert event is not None
        event.action = "TAMPERED"
        try:
            db.commit()
            assert False, "audit update should be rejected by database trigger"
        except IntegrityError:
            db.rollback()


def test_audit_chain_detects_tampering_when_trigger_is_absent():
    # Isolated chain verifier test using a minimal non-triggered in-memory database.
    import hashlib, json
    from datetime import datetime, timezone
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database import Base
    from app.models import AuditEvent
    from app.audit import verify_audit_chain
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    Factory = sessionmaker(bind=engine, expire_on_commit=False)
    with Factory() as db:
        stamp = datetime.now(timezone.utc)
        payload = {"actor_user_id":None,"action":"TEST","entity_type":"unit","entity_id":"1","field_name":None,"old_value":None,"new_value":"{}","device_id":"TEST","ip_address":"127.0.0.1","occurred_at":stamp.isoformat(timespec="microseconds"),"previous_hash":"0"*64}
        digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        row_payload = {k:v for k,v in payload.items() if k != "occurred_at"}
        db.add(AuditEvent(**row_payload, occurred_at=stamp, event_hash=digest))
        db.commit()
        assert verify_audit_chain(db) == (True, None)
        event = db.query(AuditEvent).first()
        event.new_value = "changed"
        db.commit()
        assert verify_audit_chain(db)[0] is False
    engine.dispose()


def test_backup_encryption_round_trip_and_wrong_password(tmp_path):
    from pathlib import Path
    import pytest
    from app.backup_tool import pack_backup, decrypt_backup
    folder = tmp_path / "input"
    folder.mkdir()
    (folder / "sample.txt").write_text("clinical attachment placeholder", encoding="utf-8")
    backup = tmp_path / "clinic.vmbak"
    pack_backup("Correct-Horse-Battery-2026", folder, backup)
    with pytest.raises(Exception):
        decrypt_backup(backup, "Wrong-Passphrase-1234", tmp_path / "wrong")
    target = tmp_path / "verify"
    target.mkdir()
    manifest = decrypt_backup(backup, "Correct-Horse-Battery-2026", target)
    assert manifest["format"] == "VetMedBackup"
    assert (target / "payload" / "sample.txt").read_text(encoding="utf-8") == "clinical attachment placeholder"


def test_tls_certificate_has_dns_and_ip_sans(tmp_path):
    from cryptography import x509
    from app.tls import create_certificates
    create_certificates(tmp_path, "vetmed.local", "192.168.1.10")
    cert = x509.load_pem_x509_certificate((tmp_path / "vetmed-server.crt.pem").read_bytes())
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "vetmed.local" in san.get_values_for_type(x509.DNSName)
    assert "192.168.1.10" in [str(x) for x in san.get_values_for_type(x509.IPAddress)]


def test_child_record_access_requires_parent_pet_view(client, admin_headers, staff_headers):
    owner = client.post("/api/owners", headers=admin_headers, json={"full_name":"Scope Owner","phone":"+201033333333"}).json()
    pet = client.post(f"/api/owners/{owner['id']}/pets", headers=admin_headers, json={"name":"Scope Pet","species":"Dog"}).json()
    visit = client.post(f"/api/pets/{pet['id']}/visits", headers=admin_headers, json={"chief_complaint":"Scope test"}).json()
    staff = client.get("/api/users", headers=admin_headers).json()
    staff_id = next(x["id"] for x in staff if x["username"] == "staff")
    revoke = client.put(f"/api/users/{staff_id}/permissions", headers=admin_headers, json=[{"permission_key":"pets.view","allowed":False}])
    assert revoke.status_code == 200
    denied = client.get(f"/api/pets/{pet['id']}/visits", headers=staff_headers)
    assert denied.status_code == 403
    child_write = client.post(f"/api/visits/{visit['id']}/diagnoses", headers=staff_headers, json={"name":"Test"})
    assert child_write.status_code == 403


def test_attachment_upload_and_download_with_permissions(client, staff_headers):
    owner = client.post("/api/owners", headers=staff_headers, json={"full_name":"Files Owner","phone":"+201044444444"}).json()
    pet = client.post(f"/api/owners/{owner['id']}/pets", headers=staff_headers, json={"name":"File Pet","species":"Cat"}).json()
    upload = client.post(f"/api/pets/{pet['id']}/attachments", headers=staff_headers, files={"file":("report.pdf", b"%PDF-1.7 sample", "application/pdf")})
    assert upload.status_code == 200, upload.text
    attachment_id = upload.json()["id"]
    download = client.get(f"/api/attachments/{attachment_id}/download", headers=staff_headers)
    assert download.status_code == 200
    assert download.content.startswith(b"%PDF-")
    blocked = client.post(f"/api/pets/{pet['id']}/attachments", headers=staff_headers, files={"file":("bad.exe", b"MZ", "application/octet-stream")})
    assert blocked.status_code == 415


def test_disable_user_revokes_live_sessions(client, admin_headers):
    staff_auth = client.post("/api/auth/login", json={"username":"staff","password":"StaffPass!2026","device_id":"SECOND-PC"}).json()
    staff_id = client.get("/api/users", headers=admin_headers).json()
    staff_id = next(x["id"] for x in staff_id if x["username"] == "staff")
    disabled = client.patch(f"/api/users/{staff_id}/disable", headers=admin_headers)
    assert disabled.status_code == 200
    response = client.get("/api/auth/me", headers={"Authorization":f"Bearer {staff_auth['access_token']}"})
    assert response.status_code == 401


def test_sqlite_backup_restore_restores_database_and_files(tmp_path):
    import sqlite3
    from pathlib import Path
    from app.backup_tool import create_backup, restore_backup
    db_path = tmp_path / "clinic.sqlite"
    connection = sqlite3.connect(db_path)
    connection.execute("CREATE TABLE sample (value TEXT)")
    connection.execute("INSERT INTO sample VALUES ('before')")
    connection.commit(); connection.close()
    data_dir = tmp_path / "clinic-data"
    uploads = data_dir / "uploads"
    uploads.mkdir(parents=True)
    (uploads / "lab.txt").write_text("original", encoding="utf-8")
    url = f"sqlite:///{db_path.as_posix()}"
    backup = create_backup(tmp_path / "usb", url, data_dir, "Long-Backup-Passphrase-2026")
    connection = sqlite3.connect(db_path)
    connection.execute("UPDATE sample SET value='changed'")
    connection.commit(); connection.close()
    (uploads / "lab.txt").write_text("changed", encoding="utf-8")
    restore_backup(backup, url, data_dir, "Long-Backup-Passphrase-2026", True)
    connection = sqlite3.connect(db_path)
    value = connection.execute("SELECT value FROM sample").fetchone()[0]
    connection.close()
    assert value == "before"
    assert (uploads / "lab.txt").read_text(encoding="utf-8") == "original"


def test_medical_report_respects_individual_permissions(client, admin_headers):
    owner = client.post("/api/owners", headers=admin_headers, json={"full_name": "Report Owner", "phone": "+201055555555"}).json()
    pet = client.post(f"/api/owners/{owner['id']}/pets", headers=admin_headers, json={"name": "Report Pet", "species": "Dog"}).json()
    client.put(f"/api/pets/{pet['id']}/medical-history", headers=admin_headers, json={"allergies": ["Beef"]})
    visit = client.post(f"/api/pets/{pet['id']}/visits", headers=admin_headers, json={"chief_complaint": "Cough"}).json()
    client.post(f"/api/visits/{visit['id']}/vitals", headers=admin_headers, json={"weight_kg": 12.0})
    client.post(f"/api/visits/{visit['id']}/diagnoses", headers=admin_headers, json={"name": "Tracheitis"})

    staff = client.get("/api/users", headers=admin_headers).json()
    staff_id = next(item["id"] for item in staff if item["username"] == "staff")
    permissions = [
        {"permission_key": "reports.view", "allowed": True},
        {"permission_key": "pets.view", "allowed": True},
        {"permission_key": "owners.view", "allowed": True},
        {"permission_key": "medical_history.view", "allowed": True},
        {"permission_key": "visits.view", "allowed": True},
        {"permission_key": "vitals.view", "allowed": True},
        {"permission_key": "diagnoses.view", "allowed": False},
    ]
    assert client.put(f"/api/users/{staff_id}/permissions", headers=admin_headers, json=permissions).status_code == 200
    login = client.post("/api/auth/login", json={"username": "staff", "password": "StaffPass!2026", "device_id": "REPORT-PC"})
    assert login.status_code == 200
    staff_headers = {"Authorization": f"Bearer {login.json()['access_token']}", "X-Device-ID": "REPORT-PC"}

    report = client.get(f"/api/pets/{pet['id']}/medical-report", headers=staff_headers)
    assert report.status_code == 200, report.text
    payload = report.json()
    assert payload["medical_history"]["allergies"] == ["Beef"]
    assert len(payload["visits"]) == 1
    assert payload["visits"][0]["vitals"][0]["weight_kg"] == 12.0
    assert "diagnoses" not in payload["visits"][0]
    assert "stored_name" not in str(payload)

    detail = client.get(f"/api/pets/{pet['id']}", headers=staff_headers)
    assert "medical_history" in detail.json()["pet"]
    owner_detail = client.get(f"/api/owners/{owner['id']}", headers=staff_headers)
    assert "medical_history" not in owner_detail.json()["pets"][0]


def test_medical_history_not_exposed_without_permission(client, admin_headers, staff_headers):
    owner = client.post("/api/owners", headers=admin_headers, json={"full_name": "Private History", "phone": "+201066666666"}).json()
    pet = client.post(f"/api/owners/{owner['id']}/pets", headers=admin_headers, json={"name": "Private Pet", "species": "Cat"}).json()
    client.put(f"/api/pets/{pet['id']}/medical-history", headers=admin_headers, json={"allergies": ["Fish"]})
    detail = client.get(f"/api/pets/{pet['id']}", headers=staff_headers)
    assert detail.status_code == 200
    assert "medical_history" not in detail.json()["pet"]


def test_clinical_edit_and_delete_are_permission_gated_and_audited(client, admin_headers, staff_headers):
    from app.models import AuditEvent
    owner = client.post("/api/owners", headers=admin_headers, json={"full_name": "Edit Case Owner", "phone": "+201077777777"}).json()
    pet = client.post(f"/api/owners/{owner['id']}/pets", headers=admin_headers, json={"name": "Edit Case Pet", "species": "Dog"}).json()
    visit = client.post(f"/api/pets/{pet['id']}/visits", headers=admin_headers, json={"chief_complaint": "Initial complaint"}).json()
    vital = client.post(f"/api/visits/{visit['id']}/vitals", headers=admin_headers, json={"weight_kg": 8.0}).json()
    diagnosis = client.post(f"/api/visits/{visit['id']}/diagnoses", headers=admin_headers, json={"name": "Initial diagnosis"}).json()

    denied = client.put(f"/api/visits/{visit['id']}", headers=staff_headers, json={"chief_complaint": "Unauthorized change"})
    assert denied.status_code == 403
    edited = client.put(f"/api/visits/{visit['id']}", headers=admin_headers, json={"chief_complaint": "Updated complaint"})
    assert edited.status_code == 200
    blocked_delete = client.delete(f"/api/visits/{visit['id']}", headers=admin_headers)
    assert blocked_delete.status_code == 409

    assert client.delete(f"/api/diagnoses/{diagnosis['id']}", headers=admin_headers).status_code == 200
    assert client.delete(f"/api/vitals/{vital['id']}", headers=admin_headers).status_code == 200
    assert client.delete(f"/api/visits/{visit['id']}", headers=admin_headers).status_code == 200
    events = client.get("/api/audit/events?limit=100", headers=admin_headers).json()
    assert any(row["action"] == "UPDATE" and row["entity_type"] == "visit" and row["field_name"] == "chief_complaint" for row in events)
    assert any(row["action"] == "DELETE" and row["entity_type"] == "diagnosis" for row in events)
    assert client.get(f"/api/audit/verify", headers=admin_headers).json()["valid"] is True


def test_pet_timeline_respects_each_event_module_permission(client, admin_headers, staff_headers):
    owner = client.post(
        "/api/owners", headers=admin_headers,
        json={"full_name": "Timeline Owner", "phone": "+201099900000"},
    ).json()
    pet = client.post(
        f"/api/owners/{owner['id']}/pets", headers=admin_headers,
        json={"name": "Timeline Pet", "species": "Dog"},
    ).json()
    visit = client.post(
        f"/api/pets/{pet['id']}/visits", headers=admin_headers,
        json={"chief_complaint": "Confidential visit complaint"},
    ).json()
    vaccine = client.post(
        f"/api/pets/{pet['id']}/vaccinations", headers=admin_headers,
        json={"vaccine_name": "Confidential vaccine", "administered_at": "2026-11-20T10:00:00Z"},
    )
    followup = client.post(
        f"/api/pets/{pet['id']}/followups", headers=admin_headers,
        json={"due_at": "2026-11-25T10:00:00Z", "description": "Confidential follow-up", "visit_id": visit["id"]},
    )
    assert vaccine.status_code == 200, vaccine.text
    assert followup.status_code == 200, followup.text

    users = client.get("/api/users", headers=admin_headers).json()
    staff_id = next(row["id"] for row in users if row["username"] == "staff")
    # Staff has pets.view, but none of the three event-family view permissions.
    assert client.put(
        f"/api/users/{staff_id}/permissions", headers=admin_headers,
        json=[
            {"permission_key": "visits.view", "allowed": False},
            {"permission_key": "vaccinations.view", "allowed": False},
            {"permission_key": "followups.view", "allowed": False},
        ],
    ).status_code == 200
    hidden = client.get(f"/api/pets/{pet['id']}/timeline", headers=staff_headers)
    assert hidden.status_code == 200, hidden.text
    assert hidden.json() == []

    # Grant exactly one module and verify that only its data appears.
    assert client.put(
        f"/api/users/{staff_id}/permissions", headers=admin_headers,
        json=[{"permission_key": "vaccinations.view", "allowed": True}],
    ).status_code == 200
    visible = client.get(f"/api/pets/{pet['id']}/timeline", headers=staff_headers)
    assert visible.status_code == 200, visible.text
    assert len(visible.json()) == 1
    assert visible.json()[0]["type"] == "vaccination"
    assert visible.json()[0]["title"] == "Confidential vaccine"


def test_owner_and_pet_edits_are_field_audited_and_do_not_leak_history(client, admin_headers, staff_headers):
    owner = client.post(
        "/api/owners", headers=admin_headers,
        json={"full_name": "Before Owner", "phone": "+201011122233"},
    ).json()
    pet = client.post(
        f"/api/owners/{owner['id']}/pets", headers=admin_headers,
        json={"name": "Before Pet", "species": "Cat"},
    ).json()
    client.put(
        f"/api/pets/{pet['id']}/medical-history", headers=admin_headers,
        json={"allergies": ["Chicken"]},
    )
    users = client.get("/api/users", headers=admin_headers).json()
    staff_id = next(row["id"] for row in users if row["username"] == "staff")
    assert client.put(
        f"/api/users/{staff_id}/permissions", headers=admin_headers,
        json=[
            {"permission_key": "owners.edit", "allowed": True},
            {"permission_key": "pets.edit", "allowed": True},
            {"permission_key": "medical_history.view", "allowed": False},
        ],
    ).status_code == 200

    owner_edit = client.put(
        f"/api/owners/{owner['id']}", headers=staff_headers,
        json={"full_name": "After Owner", "phone": "+201011122234"},
    )
    assert owner_edit.status_code == 200, owner_edit.text
    pet_edit = client.put(
        f"/api/pets/{pet['id']}", headers=staff_headers,
        json={"name": "After Pet", "species": "Cat", "breed": "Persian", "sex": "Female"},
    )
    assert pet_edit.status_code == 200, pet_edit.text
    assert "medical_history" not in pet_edit.json()

    events = client.get("/api/audit/events?limit=100", headers=admin_headers).json()
    assert any(row["entity_type"] == "owner" and row["field_name"] == "full_name"
               and row["old_value"] == '"Before Owner"' and row["new_value"] == '"After Owner"'
               for row in events)
    assert any(row["entity_type"] == "pet" and row["field_name"] == "name"
               and row["old_value"] == '"Before Pet"' and row["new_value"] == '"After Pet"'
               for row in events)


def test_attachment_upload_also_requires_parent_pet_view(client, admin_headers, staff_headers):
    owner = client.post(
        "/api/owners", headers=admin_headers,
        json={"full_name": "Attachment Scope Owner", "phone": "+201022233344"},
    ).json()
    pet = client.post(
        f"/api/owners/{owner['id']}/pets", headers=admin_headers,
        json={"name": "Attachment Scope Pet", "species": "Dog"},
    ).json()
    staff = client.get("/api/users", headers=admin_headers).json()
    staff_id = next(row["id"] for row in staff if row["username"] == "staff")
    assert client.put(
        f"/api/users/{staff_id}/permissions", headers=admin_headers,
        json=[{"permission_key":"pets.view","allowed":False}],
    ).status_code == 200
    denied = client.post(
        f"/api/pets/{pet['id']}/attachments", headers=staff_headers,
        files={"file": ("note.txt", b"private attachment", "text/plain")},
    )
    assert denied.status_code == 403


def test_followup_status_update_and_hospitalization_discharge_are_audited(client, admin_headers):
    owner = client.post(
        "/api/owners", headers=admin_headers,
        json={"full_name": "Aftercare Owner", "phone": "+201033344455"},
    ).json()
    pet = client.post(
        f"/api/owners/{owner['id']}/pets", headers=admin_headers,
        json={"name": "Aftercare Pet", "species": "Cat"},
    ).json()
    followup = client.post(
        f"/api/pets/{pet['id']}/followups", headers=admin_headers,
        json={"due_at": "2026-11-25T10:00:00Z", "description": "Recheck"},
    )
    hospitalization = client.post(
        f"/api/pets/{pet['id']}/hospitalizations", headers=admin_headers,
        json={"reason": "Post-operative monitoring", "ward_or_cage": "Cage 3"},
    )
    assert followup.status_code == 200, followup.text
    assert hospitalization.status_code == 200, hospitalization.text

    updated = client.put(
        f"/api/followups/{followup.json()['id']}", headers=admin_headers,
        json={"due_at": "2026-11-26T10:00:00Z", "description": "Recheck completed", "status": "completed"},
    )
    assert updated.status_code == 200, updated.text
    discharged = client.post(
        f"/api/hospitalizations/{hospitalization.json()['id']}/discharge",
        headers=admin_headers, json={"discharge_notes": "Stable at discharge"},
    )
    assert discharged.status_code == 200, discharged.text
    assert discharged.json()["status"] == "discharged"

    report = client.get(f"/api/pets/{pet['id']}/medical-report", headers=admin_headers).json()
    assert report["followups"][0]["status"] == "completed"
    assert report["hospitalizations"][0]["status"] == "discharged"
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True


def test_financial_rounding_rejects_zero_value_payment_and_refund(client, admin_headers):
    owner = client.post(
        "/api/owners", headers=admin_headers,
        json={"full_name": "Rounding Owner", "phone": "+201055566677"},
    ).json()
    pet = client.post(
        f"/api/owners/{owner['id']}/pets", headers=admin_headers,
        json={"name": "Rounding Pet", "species": "Dog"},
    ).json()
    visit = client.post(
        f"/api/pets/{pet['id']}/visits", headers=admin_headers,
        json={"chief_complaint": "Billing test"},
    ).json()
    invoice = client.post(
        "/api/finance/invoices", headers=admin_headers,
        json={"visit_id": visit["id"], "items": [{"description": "Consultation", "quantity": "1", "unit_price": "100"}], "discount": "0"},
    )
    assert invoice.status_code == 200, invoice.text
    invoice_id = invoice.json()["id"]

    tiny_payment = client.post(
        f"/api/finance/invoices/{invoice_id}/payments", headers=admin_headers,
        json={"amount": "0.001", "method": "cash"},
    )
    assert tiny_payment.status_code == 422
    valid_payment = client.post(
        f"/api/finance/invoices/{invoice_id}/payments", headers=admin_headers,
        json={"amount": "10.00", "method": "cash"},
    )
    assert valid_payment.status_code == 200
    tiny_refund = client.post(
        f"/api/finance/invoices/{invoice_id}/refunds", headers=admin_headers,
        json={"amount": "0.001", "method": "cash"},
    )
    assert tiny_refund.status_code == 422
    rows = client.get("/api/finance/invoices", headers=admin_headers).json()
    row = next(x for x in rows if x["id"] == invoice_id)
    assert row["paid"] == "10.00"
    assert row["outstanding"] == "90.00"


def test_owner_and_pet_profile_photos_are_validated_scoped_and_audited(client, admin_headers, staff_headers):
    from io import BytesIO
    from PIL import Image
    owner = client.post("/api/owners", headers=admin_headers, json={"full_name": "Photo Owner", "phone": "+201088888888"}).json()
    pet = client.post(f"/api/owners/{owner['id']}/pets", headers=admin_headers, json={"name": "Photo Pet", "species": "Cat"}).json()

    image_buffer = BytesIO()
    Image.new("RGB", (32, 32), (20, 80, 120)).save(image_buffer, format="PNG")
    content = image_buffer.getvalue()
    owner_upload = client.post(f"/api/owners/{owner['id']}/photo", headers=admin_headers, files={"file": ("owner.png", content, "image/png")})
    pet_upload = client.post(f"/api/pets/{pet['id']}/photo", headers=admin_headers, files={"file": ("pet.png", content, "image/png")})
    assert owner_upload.status_code == 200, owner_upload.text
    assert pet_upload.status_code == 200, pet_upload.text

    owner_download = client.get(f"/api/owners/{owner['id']}/photo", headers=staff_headers)
    pet_download = client.get(f"/api/pets/{pet['id']}/photo", headers=staff_headers)
    assert owner_download.status_code == 200 and owner_download.headers["content-type"] == "image/png"
    assert pet_download.status_code == 200 and pet_download.content.startswith(b"\x89PNG")

    # Existing staff account can create attachments, but not change owner/pet identity photos without edit rights.
    denied_owner_upload = client.post(f"/api/owners/{owner['id']}/photo", headers=staff_headers, files={"file": ("owner.png", content, "image/png")})
    denied_pet_upload = client.post(f"/api/pets/{pet['id']}/photo", headers=staff_headers, files={"file": ("pet.png", content, "image/png")})
    assert denied_owner_upload.status_code == 403
    assert denied_pet_upload.status_code == 403

    fake = client.post(f"/api/pets/{pet['id']}/photo", headers=admin_headers, files={"file": ("fake.png", b"not-an-image", "image/png")})
    assert fake.status_code == 415
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True
    events = client.get("/api/audit/events?limit=100", headers=admin_headers).json()
    assert any(event.get("action") == "UPLOAD_PROFILE_PHOTO" for event in events)
    assert any(event.get("action") == "VIEW_PROFILE_PHOTO" for event in events)


def test_anesthesia_records_and_monitoring_observations_are_scoped_and_audited(client, admin_headers, staff_headers):
    owner = client.post(
        "/api/owners", headers=admin_headers,
        json={"full_name": "Anesthesia Owner", "phone": "+201011122233"},
    ).json()
    pet = client.post(
        f"/api/owners/{owner['id']}/pets", headers=admin_headers,
        json={"name": "Anesthesia Patient", "species": "Dog"},
    ).json()
    visit = client.post(
        f"/api/pets/{pet['id']}/visits", headers=admin_headers,
        json={"chief_complaint": "Surgical procedure"},
    ).json()
    procedure = client.post(
        f"/api/visits/{visit['id']}/procedures", headers=admin_headers,
        json={"procedure_name": "Ovariohysterectomy"},
    ).json()

    created = client.post(
        f"/api/visits/{visit['id']}/anesthesia", headers=admin_headers,
        json={
            "procedure_id": procedure["id"],
            "asa_status": "II",
            "fasted_hours": 8,
            "induction_agent": "Propofol",
            "induction_dose": "4.5",
            "induction_dose_unit": "mg/kg",
            "induction_route": "IV",
            "maintenance_agent": "Isoflurane",
            "maintenance_mode": "Inhalational",
            "recovery_status": "recovering",
            "anesthetist": "Dr Vet",
        },
    )
    assert created.status_code == 200, created.text
    anesthesia_id = created.json()["id"]

    observation = client.post(
        f"/api/anesthesia/{anesthesia_id}/observations", headers=admin_headers,
        json={
            "recorded_at": "2026-11-21T15:00:00Z",
            "heart_rate_bpm": 96,
            "respiratory_rate_min": 18,
            "spo2_percent": 98,
            "etco2_mmhg": 39,
            "bp_systolic_mmhg": 115,
            "bp_diastolic_mmhg": 72,
            "bp_mean_mmhg": 86,
            "temperature_c": 37.8,
            "anesthetic_depth": "Surgical plane",
        },
    )
    assert observation.status_code == 200, observation.text

    listed = client.get(f"/api/visits/{visit['id']}/anesthesia", headers=admin_headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()[0]["observations"][0]["spo2_percent"] == 98

    report = client.get(f"/api/pets/{pet['id']}/medical-report", headers=admin_headers)
    assert report.status_code == 200, report.text
    assert report.json()["visits"][0]["anesthesia_records"][0]["observations"][0]["etco2_mmhg"] == 39

    updated = client.put(
        f"/api/anesthesia/{anesthesia_id}", headers=admin_headers,
        json={"asa_status": "III", "recovery_status": "stable"},
    )
    assert updated.status_code == 200, updated.text

    denied = client.get(f"/api/visits/{visit['id']}/anesthesia", headers=staff_headers)
    assert denied.status_code == 403

    events = client.get("/api/audit/events?limit=200", headers=admin_headers).json()
    assert any(e["entity_type"] == "anesthesia_record" and e["field_name"] == "asa_status"
               and e["old_value"] == '"II"' and e["new_value"] == '"III"' for e in events)
    assert any(e["entity_type"] == "anesthesia_observation" and e["action"] == "CREATE" for e in events)
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True


def test_anesthesia_cannot_link_procedure_from_another_visit(client, admin_headers):
    owner = client.post("/api/owners", headers=admin_headers, json={"full_name": "Scope Owner", "phone": "+201022244466"}).json()
    pet = client.post(f"/api/owners/{owner['id']}/pets", headers=admin_headers, json={"name": "Scope Pet", "species": "Cat"}).json()
    visit_a = client.post(f"/api/pets/{pet['id']}/visits", headers=admin_headers, json={"chief_complaint": "Visit A"}).json()
    visit_b = client.post(f"/api/pets/{pet['id']}/visits", headers=admin_headers, json={"chief_complaint": "Visit B"}).json()
    procedure = client.post(f"/api/visits/{visit_a['id']}/procedures", headers=admin_headers, json={"procedure_name": "Procedure A"}).json()
    response = client.post(
        f"/api/visits/{visit_b['id']}/anesthesia", headers=admin_headers,
        json={"procedure_id": procedure["id"], "asa_status": "II"},
    )
    assert response.status_code == 422


def test_readiness_probe_checks_database_and_storage(client):
    response = client.get("/health/ready")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "ready"
    assert data["database"] == "reachable"
    assert data["storage"] == "writable"


def test_anesthesia_initial_observation_is_atomic_and_report_respects_module_permissions(client, admin_headers, staff_headers):
    owner = client.post("/api/owners", headers=admin_headers, json={"full_name": "Anesthesia Permission Owner", "phone": "+201077788899"}).json()
    pet = client.post(f"/api/owners/{owner['id']}/pets", headers=admin_headers, json={"name": "Monitoring Patient", "species": "Dog"}).json()
    visit = client.post(f"/api/pets/{pet['id']}/visits", headers=admin_headers, json={"chief_complaint": "Anesthesia monitoring"}).json()
    procedure = client.post(f"/api/visits/{visit['id']}/procedures", headers=admin_headers, json={"procedure_name": "Dental procedure"}).json()

    created = client.post(
        f"/api/visits/{visit['id']}/anesthesia", headers=admin_headers,
        json={"procedure_id": procedure["id"], "asa_status": "II", "initial_observation": {"heart_rate_bpm": 105, "spo2_percent": 97, "etco2_mmhg": 41}},
    )
    assert created.status_code == 200, created.text
    assert len(created.json()["observations"]) == 1
    assert created.json()["observations"][0]["spo2_percent"] == 97

    duplicate = client.post(
        f"/api/visits/{visit['id']}/anesthesia", headers=admin_headers,
        json={"procedure_id": procedure["id"], "asa_status": "III", "initial_observation": {"spo2_percent": 90}},
    )
    assert duplicate.status_code == 409

    staff = client.get("/api/users", headers=admin_headers).json()
    staff_id = next(row["id"] for row in staff if row["username"] == "staff")
    assert client.put(
        f"/api/users/{staff_id}/permissions", headers=admin_headers,
        json=[{"permission_key": "reports.view", "allowed": True}],
    ).status_code == 200
    report = client.get(f"/api/pets/{pet['id']}/medical-report", headers=staff_headers)
    assert report.status_code == 200, report.text
    assert "anesthesia_records" not in report.json()["visits"][0]

    deleted = client.delete(f"/api/anesthesia/{created.json()['id']}", headers=admin_headers)
    assert deleted.status_code == 200, deleted.text
    assert client.get(f"/api/visits/{visit['id']}/anesthesia", headers=admin_headers).json() == []
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True


def _use_temporary_local_storage(tmp_path, monkeypatch):
    from app import main as main_module
    from app import storage as storage_module

    data_dir = tmp_path / "vetmed-data"
    monkeypatch.setattr(main_module, "DATA_DIR", data_dir)
    monkeypatch.setattr(storage_module, "DATA_DIR", data_dir)
    storage_module.reset_storage_backend()
    return data_dir


def _sample_profile_png() -> bytes:
    from io import BytesIO
    from PIL import Image
    image = Image.new("RGB", (16, 16), (40, 120, 90))
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def test_admin_can_upload_replace_view_and_delete_staff_profile_photo(client, admin_headers, tmp_path, monkeypatch):
    from pathlib import Path
    data_dir = _use_temporary_local_storage(tmp_path, monkeypatch)
    users = client.get("/api/users", headers=admin_headers)
    assert users.status_code == 200, users.text
    staff = next(row for row in users.json() if row["username"] == "staff")
    user_id = staff["id"]
    assert staff["photo_available"] is False

    png = _sample_profile_png()
    uploaded = client.post(f"/api/users/{user_id}/photo", headers=admin_headers,
                           files={"file": ("staff.png", png, "image/png")})
    assert uploaded.status_code == 200, uploaded.text
    first_digest = uploaded.json()["sha256"]
    assert len(first_digest) == 64

    listed = client.get("/api/users", headers=admin_headers).json()
    staff_after = next(row for row in listed if row["id"] == user_id)
    assert staff_after["photo_available"] is True

    downloaded = client.get(f"/api/users/{user_id}/photo", headers=admin_headers)
    assert downloaded.status_code == 200
    assert downloaded.headers["content-type"].startswith("image/png")
    assert downloaded.content.startswith(b"\x89PNG\r\n\x1a\n")

    replaced = client.post(f"/api/users/{user_id}/photo", headers=admin_headers,
                           files={"file": ("staff-new.png", png, "image/png")})
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["sha256"] == first_digest

    removed = client.delete(f"/api/users/{user_id}/photo", headers=admin_headers)
    assert removed.status_code == 200, removed.text
    assert client.get(f"/api/users/{user_id}/photo", headers=admin_headers).status_code == 404
    assert next(row for row in client.get("/api/users", headers=admin_headers).json() if row["id"] == user_id)["photo_available"] is False
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True


def test_non_admin_cannot_manage_staff_profile_photo_even_if_permission_granted(client, staff_headers):
    from app.models import User, UserPermission
    factory = client.app.state.test_session_factory
    with factory() as db:
        staff = db.query(User).filter_by(username="staff").one()
        db.add(UserPermission(user_id=staff.id, permission_key="users.manage", allowed=True))
        db.commit()
        staff_id = staff.id
    response = client.post(f"/api/users/{staff_id}/photo", headers=staff_headers,
                           files={"file": ("staff.png", _sample_profile_png(), "image/png")})
    assert response.status_code == 403


def test_staff_profile_photo_rejects_mismatched_image_format(client, admin_headers):
    staff = next(row for row in client.get("/api/users", headers=admin_headers).json() if row["username"] == "staff")
    response = client.post(f"/api/users/{staff['id']}/photo", headers=admin_headers,
                           files={"file": ("fake.png", b"not an image", "image/png")})
    assert response.status_code == 415


def test_attachment_delete_requires_delete_permission_and_removes_file(client, admin_headers, staff_headers, tmp_path, monkeypatch):
    data_dir = _use_temporary_local_storage(tmp_path, monkeypatch)
    owner = client.post("/api/owners", headers=admin_headers, json={"full_name": "Delete File Owner", "phone": "+201055555555"}).json()
    pet = client.post(f"/api/owners/{owner['id']}/pets", headers=admin_headers, json={"name": "Delete File Pet", "species": "Dog"}).json()
    upload = client.post(f"/api/pets/{pet['id']}/attachments", headers=admin_headers,
                         files={"file": ("lab.pdf", b"%PDF-1.7 report", "application/pdf")})
    assert upload.status_code == 200, upload.text
    attachment_id = upload.json()["id"]
    from app.models import Attachment
    factory = client.app.state.test_session_factory
    with factory() as db:
        record = db.get(Attachment, attachment_id)
        stored = record.stored_name
    stored_path = data_dir / "uploads" / stored
    assert stored_path.exists()

    denied = client.delete(f"/api/attachments/{attachment_id}", headers=staff_headers)
    assert denied.status_code == 403
    deleted = client.delete(f"/api/attachments/{attachment_id}", headers=admin_headers)
    assert deleted.status_code == 200, deleted.text
    assert not stored_path.exists()
    assert client.get(f"/api/attachments/{attachment_id}/download", headers=admin_headers).status_code == 404
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True


def test_owner_and_pet_profile_photos_can_be_deleted_with_module_permissions(client, admin_headers, tmp_path, monkeypatch):
    data_dir = _use_temporary_local_storage(tmp_path, monkeypatch)
    owner = client.post("/api/owners", headers=admin_headers, json={"full_name": "Photo Delete Owner", "phone": "+201066666666"}).json()
    pet = client.post(f"/api/owners/{owner['id']}/pets", headers=admin_headers, json={"name": "Photo Delete Pet", "species": "Cat"}).json()
    png = _sample_profile_png()
    owner_upload = client.post(f"/api/owners/{owner['id']}/photo", headers=admin_headers, files={"file": ("owner.png", png, "image/png")})
    pet_upload = client.post(f"/api/pets/{pet['id']}/photo", headers=admin_headers, files={"file": ("pet.png", png, "image/png")})
    assert owner_upload.status_code == 200, owner_upload.text
    assert pet_upload.status_code == 200, pet_upload.text
    assert client.delete(f"/api/owners/{owner['id']}/photo", headers=admin_headers).status_code == 200
    assert client.delete(f"/api/pets/{pet['id']}/photo", headers=admin_headers).status_code == 200
    assert client.get(f"/api/owners/{owner['id']}/photo", headers=admin_headers).status_code == 404
    assert client.get(f"/api/pets/{pet['id']}/photo", headers=admin_headers).status_code == 404


def test_streaming_backup_has_new_format_and_rejects_archive_path_traversal(tmp_path):
    import io
    import pytest
    import tarfile
    from app.backup_tool import MAGIC_STREAM, _extract_verified_tar, pack_backup, decrypt_backup
    folder = tmp_path / "payload"
    folder.mkdir()
    (folder / "records.txt").write_text("safe", encoding="utf-8")
    backup = tmp_path / "safe.vmbak"
    pack_backup("Long-Backup-Passphrase-2026", folder, backup)
    assert backup.read_bytes().startswith(MAGIC_STREAM)
    output = tmp_path / "restored"
    output.mkdir()
    manifest = decrypt_backup(backup, "Long-Backup-Passphrase-2026", output)
    assert manifest["format"] == "VetMedBackup"
    assert (output / "payload" / "records.txt").read_text(encoding="utf-8") == "safe"

    malicious_tar = tmp_path / "malicious.tar.gz"
    with tarfile.open(malicious_tar, "w:gz") as archive:
        info = tarfile.TarInfo("../../outside.txt")
        info.size = 4
        archive.addfile(info, io.BytesIO(b"evil"))
    with pytest.raises(ValueError, match="Unsafe path"):
        _extract_verified_tar(malicious_tar, tmp_path / "malicious-out")
    assert not (tmp_path / "outside.txt").exists()


def test_owner_search_includes_pet_identity_only_with_pet_view_permission(client, admin_headers, staff_headers):
    owner = client.post("/api/owners", headers=admin_headers, json={"full_name": "Searchable Owner", "phone": "+201077777777"}).json()
    pet = client.post(f"/api/owners/{owner['id']}/pets", headers=admin_headers,
                      json={"name": "Searchable Patient", "species": "Dog", "microchip_id": "985121000001234"}).json()
    found_by_name = client.get("/api/owners?q=Searchable%20Patient", headers=staff_headers)
    found_by_chip = client.get("/api/owners?q=985121000001234", headers=staff_headers)
    assert found_by_name.status_code == 200 and [row["id"] for row in found_by_name.json()] == [owner["id"]]
    assert found_by_chip.status_code == 200 and [row["id"] for row in found_by_chip.json()] == [owner["id"]]

    factory = client.app.state.test_session_factory
    from app.models import User, UserPermission
    with factory() as db:
        staff = db.query(User).filter_by(username="staff").one()
        row = db.query(UserPermission).filter_by(user_id=staff.id, permission_key="pets.view").one()
        row.allowed = False
        db.commit()
    hidden = client.get("/api/owners?q=Searchable%20Patient", headers=staff_headers)
    still_find_owner = client.get("/api/owners?q=Searchable%20Owner", headers=staff_headers)
    assert hidden.status_code == 200 and hidden.json() == []
    assert still_find_owner.status_code == 200 and [row["id"] for row in still_find_owner.json()] == [owner["id"]]


def test_legacy_vmbk01_backup_remains_readable(tmp_path):
    import hashlib
    import json
    import os
    import tarfile
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from app.backup_tool import MAGIC, derive_key, decrypt_backup
    folder = tmp_path / "legacy-folder"
    folder.mkdir()
    (folder / "clinic.txt").write_text("legacy archive", encoding="utf-8")
    file_hash = hashlib.sha256((folder / "clinic.txt").read_bytes()).hexdigest()
    manifest = {"format": "VetMedBackup", "version": 1, "created_at": "2026-11-21T00:00:00+00:00",
                "files": [{"path": "clinic.txt", "size": 14, "sha256": file_hash}]}
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    tar_path = tmp_path / "legacy.tar.gz"
    with tarfile.open(tar_path, "w:gz") as archive:
        for file in folder.iterdir():
            archive.add(file, arcname=file.name)
    salt, nonce = os.urandom(16), os.urandom(12)
    ciphertext = AESGCM(derive_key("Long-Backup-Passphrase-2026", salt)).encrypt(nonce, tar_path.read_bytes(), MAGIC)
    backup = tmp_path / "legacy.vmbak"
    backup.write_bytes(MAGIC + salt + nonce + ciphertext)
    restored = tmp_path / "legacy-restored"
    restored.mkdir()
    result = decrypt_backup(backup, "Long-Backup-Passphrase-2026", restored)
    assert result["format"] == "VetMedBackup"
    assert (restored / "payload" / "clinic.txt").read_text(encoding="utf-8") == "legacy archive"



def test_postgres_backup_uses_driver_free_libpq_connection_string():
    from app.backup_tool import pg_connection_string
    value = pg_connection_string("postgresql+psycopg://vetmed:secret@127.0.0.1:5432/vetmed")
    assert value.startswith("postgresql://")
    assert "+psycopg" not in value
    assert "vetmed:secret@127.0.0.1:5432/vetmed" in value



def test_non_admin_cannot_create_staff_even_when_users_create_permission_is_granted(client, staff_headers):
    from app.models import User, UserPermission
    factory = client.app.state.test_session_factory
    with factory() as db:
        staff = db.query(User).filter_by(username="staff").one()
        db.add(UserPermission(user_id=staff.id, permission_key="users.create", allowed=True))
        db.commit()
    response = client.post("/api/users", headers=staff_headers,
                           json={"username": "newstaff", "full_name": "New Staff", "password": "AnotherStrongPass!2026"})
    assert response.status_code == 403
    admin_login = client.post("/api/auth/login", json={"username": "admin", "password": "StrongPass!2026", "device_id": "AUDIT-PC"}).json()
    assert client.get("/api/audit/verify", headers={"Authorization": f"Bearer {admin_login['access_token']}"}).json()["valid"] is True


def test_clinic_profile_update_is_permission_gated_and_field_audited(client, admin_headers, staff_headers):
    public_before = client.get("/api/public/clinic")
    assert public_before.status_code == 200
    assert public_before.json()["name"] == "Vet med Veterinary Clinic"
    assert public_before.json()["currency"] == "EGP"
    assert public_before.json().get("email") is None
    assert public_before.json().get("address") is None
    assert public_before.json().get("license_number") is None
    assert client.get("/api/clinic").status_code == 401
    assert client.get("/api/clinic", headers=staff_headers).status_code == 403
    before = client.get("/api/clinic", headers=admin_headers)
    assert before.status_code == 200

    payload = {
        "name": "Belqas Veterinary Center",
        "phone": "+20500000000",
        "email": "clinic@example.com",
        "address": "Belqas, Dakahlia, Egypt",
        "license_number": "VET-2026-001",
        "currency": "EGP",
    }
    denied = client.put("/api/clinic", headers=staff_headers, json=payload)
    assert denied.status_code == 403

    updated = client.put("/api/clinic", headers=admin_headers, json=payload)
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == payload["name"]
    assert updated.json()["phone"] == payload["phone"]
    assert updated.json()["address"] == payload["address"]
    assert updated.json()["license_number"] == payload["license_number"]
    assert updated.json()["currency"] == "EGP"
    assert updated.json()["currency_locked"] is False

    events = client.get("/api/audit/events?limit=100", headers=admin_headers).json()
    clinic_events = [row for row in events if row["entity_type"] == "clinic"]
    assert {row["field_name"] for row in clinic_events} >= {"name", "phone", "email", "address", "license_number"}
    assert any(row["action"] == "UPDATE" and row["field_name"] == "name" for row in clinic_events)
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True


def test_clinic_profile_rejects_invalid_email_and_keeps_existing_settings(client, admin_headers):
    valid = {"name":"Clinic Alpha","phone":"","email":None,"address":None,"license_number":None,"currency":"EGP"}
    assert client.put("/api/clinic", headers=admin_headers, json=valid).status_code == 200
    invalid = {**valid, "email":"not-an-email"}
    response = client.put("/api/clinic", headers=admin_headers, json=invalid)
    assert response.status_code == 422
    invalid_currency = {**valid, "currency": "US1"}
    assert client.put("/api/clinic", headers=admin_headers, json=invalid_currency).status_code == 422
    for malformed_currency in ("US", "USDD", "U$D", "١٢٣", "abc-", "USD", "SAR", "EUR", "GBP"):
        invalid_code = {**valid, "currency": malformed_currency}
        assert client.put("/api/clinic", headers=admin_headers, json=invalid_code).status_code == 422
    lower_currency = {**valid, "currency": "egp"}
    normalized = client.put("/api/clinic", headers=admin_headers, json=lower_currency)
    assert normalized.status_code == 200
    assert normalized.json()["currency"] == "EGP"
    assert client.get("/api/clinic", headers=admin_headers).json()["name"] == "Clinic Alpha"


def test_clinic_profile_logs_first_save_when_default_name_is_unchanged(client, admin_headers):
    payload = {
        "name": "Vet med Veterinary Clinic", "phone": "+20505551234",
        "email": None, "address": None, "license_number": None, "currency": "EGP",
    }
    response = client.put("/api/clinic", headers=admin_headers, json=payload)
    assert response.status_code == 200, response.text
    events = client.get("/api/audit/events?limit=100", headers=admin_headers).json()
    assert any(row["entity_type"] == "clinic" and row["field_name"] == "phone" and row["new_value"] == '"+20505551234"' for row in events)
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True


def test_invoice_financial_and_clinic_identity_are_snapshotted_and_currency_cannot_change(client, admin_headers):
    original_profile = client.get("/api/clinic", headers=admin_headers).json()
    profile_at_issue = {
        "name": "Belqas Veterinary Center", "phone": "+20505550000",
        "email": "records@belqas-vet.example", "address": "Belqas, Dakahlia",
        "license_number": "VET-ORIGINAL-001", "currency": original_profile["currency"],
    }
    updated_profile = client.put("/api/clinic", headers=admin_headers, json=profile_at_issue)
    assert updated_profile.status_code == 200, updated_profile.text

    owner = client.post("/api/owners", headers=admin_headers, json={"full_name": "Currency Owner", "phone": "+201033344455"}).json()
    pet = client.post(f"/api/owners/{owner['id']}/pets", headers=admin_headers, json={"name": "Currency Pet", "species": "Dog"}).json()
    visit = client.post(f"/api/pets/{pet['id']}/visits", headers=admin_headers, json={"chief_complaint": "Currency snapshot"}).json()

    invoice_response = client.post(
        "/api/finance/invoices", headers=admin_headers,
        json={"visit_id": visit["id"], "items": [{"description": "Consultation", "quantity": "1", "unit_price": "250"}]},
    )
    assert invoice_response.status_code == 200, invoice_response.text
    invoice = invoice_response.json()
    assert invoice["currency"] == "EGP"

    listed = client.get("/api/finance/invoices", headers=admin_headers)
    assert listed.status_code == 200
    assert next(row for row in listed.json() if row["id"] == invoice["id"])["currency"] == "EGP"
    detail = client.get(f"/api/finance/invoices/{invoice['id']}", headers=admin_headers)
    assert detail.status_code == 200, detail.text
    detail_payload = detail.json()
    assert detail_payload["currency"] == profile_at_issue["currency"]
    assert detail_payload["clinic_name"] == "Belqas Veterinary Center"
    assert detail_payload["clinic_phone"] == "+20505550000"
    assert detail_payload["clinic_license_number"] == "VET-ORIGINAL-001"

    profile = client.get("/api/clinic", headers=admin_headers).json()
    assert profile["currency_locked"] is True
    rename_profile = {**profile_at_issue, "name": "Renamed Clinic", "phone": "+20505551111", "license_number": "VET-NEW-002"}
    renamed = client.put("/api/clinic", headers=admin_headers, json=rename_profile)
    assert renamed.status_code == 200, renamed.text
    stable_receipt = client.get(f"/api/finance/invoices/{invoice['id']}", headers=admin_headers).json()
    assert stable_receipt["clinic_name"] == "Belqas Veterinary Center"
    assert stable_receipt["clinic_phone"] == "+20505550000"
    assert stable_receipt["clinic_license_number"] == "VET-ORIGINAL-001"

    profile = client.get("/api/clinic", headers=admin_headers).json()
    change_currency = {
        "name": profile["name"], "phone": profile["phone"], "email": profile["email"],
        "address": profile["address"], "license_number": profile["license_number"], "currency": "USD",
    }
    rejected = client.put("/api/clinic", headers=admin_headers, json=change_currency)
    assert rejected.status_code == 422
    latest = client.get("/api/clinic", headers=admin_headers).json()
    assert latest["currency"] == "EGP"
    assert latest["currency_locked"] is True
    events = client.get("/api/audit/events?limit=100", headers=admin_headers).json()
    assert not any(row["field_name"] == "currency" and row["new_value"] == '"USD"' for row in events)
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True


def test_audit_view_does_not_bypass_clinical_or_finance_view_permissions(client, admin_headers, staff_headers):
    owner = client.post(
        "/api/owners", headers=admin_headers,
        json={"full_name": "Audit Confidential Owner", "phone": "+201099988877"},
    ).json()
    pet = client.post(
        f"/api/owners/{owner['id']}/pets", headers=admin_headers,
        json={"name": "Audit Confidential Patient", "species": "Dog"},
    ).json()
    visit = client.post(
        f"/api/pets/{pet['id']}/visits", headers=admin_headers,
        json={"chief_complaint": "SECRET_VISIT_COMPLAINT"},
    ).json()
    diagnosis = client.post(
        f"/api/visits/{visit['id']}/diagnoses", headers=admin_headers,
        json={"name": "SECRET_DIAGNOSIS_NAME", "status": "confirmed"},
    )
    assert diagnosis.status_code == 200, diagnosis.text
    assert client.put(
        f"/api/pets/{pet['id']}/medical-history", headers=admin_headers,
        json={"allergies": ["SECRET_ALLERGY"]},
    ).status_code == 200

    staff = client.get("/api/users", headers=admin_headers).json()
    staff_id = next(row["id"] for row in staff if row["username"] == "staff")
    permissions = [
        {"permission_key": "audit.view", "allowed": True},
        {"permission_key": "visits.view", "allowed": False},
        {"permission_key": "diagnoses.view", "allowed": False},
        {"permission_key": "medical_history.view", "allowed": False},
        {"permission_key": "finance.view", "allowed": False},
    ]
    assert client.put(f"/api/users/{staff_id}/permissions", headers=admin_headers, json=permissions).status_code == 200

    response = client.get("/api/audit/events?limit=500", headers=staff_headers)
    assert response.status_code == 200, response.text
    payload = response.text
    assert "SECRET_VISIT_COMPLAINT" not in payload
    assert "SECRET_DIAGNOSIS_NAME" not in payload
    assert "SECRET_ALLERGY" not in payload
    assert not any(row["entity_type"] in {"visit", "diagnosis", "invoice"} for row in response.json())

    # Granting a source-module view permission makes only that module's audit rows visible.
    assert client.put(
        f"/api/users/{staff_id}/permissions", headers=admin_headers,
        json=[{"permission_key": "diagnoses.view", "allowed": True}],
    ).status_code == 200
    granted = client.get("/api/audit/events?limit=500", headers=staff_headers)
    assert granted.status_code == 200
    assert any(row["entity_type"] == "diagnosis" for row in granted.json())
    assert "SECRET_VISIT_COMPLAINT" not in granted.text
    assert "SECRET_ALLERGY" not in granted.text


def test_expenses_payments_and_refunds_are_posted_to_cashbook_atomically(client, admin_headers):
    owner = client.post(
        "/api/owners", headers=admin_headers,
        json={"full_name": "Cashbook Owner", "phone": "+201077700001"},
    ).json()
    pet = client.post(
        f"/api/owners/{owner['id']}/pets", headers=admin_headers,
        json={"name": "Cashbook Pet", "species": "Cat"},
    ).json()
    visit = client.post(
        f"/api/pets/{pet['id']}/visits", headers=admin_headers,
        json={"chief_complaint": "Cashbook integration test"},
    ).json()
    invoice_response = client.post(
        "/api/finance/invoices", headers=admin_headers,
        json={"visit_id": visit["id"], "items": [{"description": "Consultation", "quantity": "1", "unit_price": "250"}]},
    )
    assert invoice_response.status_code == 200, invoice_response.text
    invoice_id = invoice_response.json()["id"]

    payment = client.post(
        f"/api/finance/invoices/{invoice_id}/payments", headers=admin_headers,
        json={"amount": "100.00", "method": "cash", "reference": "PAY-100"},
    )
    assert payment.status_code == 200, payment.text
    refund = client.post(
        f"/api/finance/invoices/{invoice_id}/refunds", headers=admin_headers,
        json={"amount": "20.00", "method": "cash", "reference": "REF-20"},
    )
    assert refund.status_code == 200, refund.text

    rent = client.post(
        "/api/finance/expenses", headers=admin_headers,
        json={"category": "rent", "description": "Clinic rent", "amount": "35.00", "method": "cash", "vendor": "Landlord"},
    )
    assert rent.status_code == 200, rent.text
    supplies = client.post(
        "/api/finance/expenses", headers=admin_headers,
        json={"category": "medicines", "description": "Consumables", "amount": "10.00", "method": "card"},
    )
    assert supplies.status_code == 200, supplies.text

    ledger = client.get("/api/finance/cashbook", headers=admin_headers)
    assert ledger.status_code == 200, ledger.text
    payload = ledger.json()
    assert payload["summary"]["total_income"] == "100.00"
    assert payload["summary"]["total_expenses"] == "65.00"
    assert payload["summary"]["net_movement"] == "35.00"
    assert payload["summary"]["cash_balance"] == "45.00"
    assert payload["summary"]["entries_count"] == 4
    assert {row["source_type"] for row in payload["entries"]} == {"payment", "refund", "expense"}
    assert len({(row["source_type"], row["source_id"]) for row in payload["entries"]}) == 4

    expenses = client.get("/api/finance/expenses", headers=admin_headers)
    assert expenses.status_code == 200, expenses.text
    assert len(expenses.json()) == 2
    assert sum(Decimal(row["amount"]) for row in expenses.json()) == Decimal("45.00")

    invoice = client.get(f"/api/finance/invoices/{invoice_id}", headers=admin_headers).json()
    assert invoice["paid"] == "80.00"
    assert invoice["outstanding"] == "170.00"
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True


def test_cashbook_opening_balance_is_one_time_and_included_in_cash_balance(client, admin_headers):
    first = client.post(
        "/api/finance/cashbook/opening-balance", headers=admin_headers,
        json={"amount": "1250.00", "direction": "income"},
    )
    assert first.status_code == 200, first.text
    duplicate = client.post(
        "/api/finance/cashbook/opening-balance", headers=admin_headers,
        json={"amount": "500.00", "direction": "income"},
    )
    assert duplicate.status_code == 409

    ledger = client.get("/api/finance/cashbook", headers=admin_headers)
    assert ledger.status_code == 200, ledger.text
    summary = ledger.json()["summary"]
    assert summary["opening_balance_set"] is True
    assert summary["opening_balance"] == "1250.00"
    assert summary["total_income"] == "0.00"
    assert summary["total_expenses"] == "0.00"
    assert summary["net_movement"] == "0.00"
    assert summary["cash_balance"] == "1250.00"
    assert summary["entries_count"] == 1


def test_expense_permissions_and_validation_are_enforced(client, admin_headers, staff_headers):
    denied_create = client.post(
        "/api/finance/expenses", headers=staff_headers,
        json={"category": "rent", "description": "Rent", "amount": "10.00", "method": "cash"},
    )
    denied_ledger = client.get("/api/finance/cashbook", headers=staff_headers)
    assert denied_create.status_code == 403
    assert denied_ledger.status_code == 403

    invalid_amount = client.post(
        "/api/finance/expenses", headers=admin_headers,
        json={"category": "rent", "description": "Rent", "amount": "0", "method": "cash"},
    )
    invalid_category = client.post(
        "/api/finance/expenses", headers=admin_headers,
        json={"category": "miscellaneous", "description": "Other", "amount": "10.00", "method": "cash"},
    )
    assert invalid_amount.status_code == 422
    assert invalid_category.status_code == 422


def test_cashbook_entries_are_append_only(client, admin_headers):
    created = client.post(
        "/api/finance/expenses", headers=admin_headers,
        json={"category": "utilities", "description": "Electricity", "amount": "80.00", "method": "cash"},
    )
    assert created.status_code == 200, created.text
    from sqlalchemy import text
    import pytest
    with pytest.raises(Exception, match="cashbook_entries are append-only"):
        with app.state.test_session_factory() as db:
            db.execute(text("UPDATE cashbook_entries SET description = 'tampered' WHERE source_type = 'expense'"))
            db.commit()



def test_expense_and_cashbook_audit_events_require_source_permissions(client, admin_headers, staff_headers):
    created = client.post(
        "/api/finance/expenses", headers=admin_headers,
        json={"category": "maintenance", "description": "AC repair", "amount": "120.00", "method": "cash"},
    )
    assert created.status_code == 200, created.text
    assert client.get("/api/finance/cashbook", headers=admin_headers).status_code == 200

    staff = client.get("/api/users", headers=admin_headers).json()
    staff_id = next(row["id"] for row in staff if row["username"] == "staff")
    assert client.put(
        f"/api/users/{staff_id}/permissions", headers=admin_headers,
        json=[{"permission_key": "audit.view", "allowed": True}],
    ).status_code == 200

    audit_only = client.get("/api/audit/events?limit=500", headers=staff_headers)
    assert audit_only.status_code == 200
    assert not any(row["entity_type"] in {"expense", "cashbook"} for row in audit_only.json())

    assert client.put(
        f"/api/users/{staff_id}/permissions", headers=admin_headers,
        json=[{"permission_key": "expenses.view", "allowed": True}],
    ).status_code == 200
    expense_view = client.get("/api/audit/events?limit=500", headers=staff_headers)
    assert any(row["entity_type"] == "expense" for row in expense_view.json())
    assert not any(row["entity_type"] == "cashbook" for row in expense_view.json())
    assert client.get("/api/finance/expenses", headers=staff_headers).status_code == 200
    assert client.get("/api/finance/cashbook", headers=staff_headers).status_code == 403

    assert client.put(
        f"/api/users/{staff_id}/permissions", headers=admin_headers,
        json=[{"permission_key": "finance.view", "allowed": True}],
    ).status_code == 200
    finance_view = client.get("/api/audit/events?limit=500", headers=staff_headers)
    assert any(row["entity_type"] == "cashbook" for row in finance_view.json())
    assert client.get("/api/finance/cashbook", headers=staff_headers).status_code == 200



def _create_inventory_item(client, admin_headers, sku="MED-001", name="Amoxicillin 250 mg"):
    response = client.post(
        "/api/inventory/items",
        headers=admin_headers,
        json={
            "sku": sku, "name": name, "category": "medication",
            "active_ingredient": "Amoxicillin", "dosage_form": "capsule",
            "stock_unit": "capsule", "reorder_level": "2.000",
            "default_sale_price": "3.50",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _create_inventory_test_visit(client, admin_headers):
    owner = client.post(
        "/api/owners", headers=admin_headers,
        json={"full_name": "Inventory Test Owner", "phone": "+201099900001"},
    ).json()
    pet = client.post(
        f"/api/owners/{owner['id']}/pets", headers=admin_headers,
        json={"name": "Stock Pet", "species": "Dog"},
    ).json()
    visit = client.post(
        f"/api/pets/{pet['id']}/visits", headers=admin_headers,
        json={"chief_complaint": "Inventory dispense test"},
    ).json()
    return pet, visit


def test_inventory_receipt_paid_to_cashbook_and_fefo_dispense(client, admin_headers):
    item = _create_inventory_item(client, admin_headers)
    receipt = client.post(
        "/api/inventory/receipts", headers=admin_headers,
        json={
            "supplier": "Vet Wholesale", "reference": "SUP-INV-10",
            "paid": True, "payment_method": "cash",
            "items": [
                {"inventory_item_id": item["id"], "batch_number": "LATE-EXP", "expiry_date": "2027-05-30", "quantity": "6.000", "unit_cost": "8.00"},
                {"inventory_item_id": item["id"], "batch_number": "EARLY-EXP", "expiry_date": "2027-03-30", "quantity": "5.000", "unit_cost": "10.00"},
            ],
        },
    )
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["total_cost"] == "98.00"
    assert len(receipt.json()["batches"]) == 2

    pet, visit = _create_inventory_test_visit(client, admin_headers)
    prescription = client.post(
        f"/api/visits/{visit['id']}/prescriptions",
        headers=admin_headers,
        json={
            "medication_name": "Amoxicillin", "dose": "10 mg/kg",
            "route": "oral", "frequency": "BID", "duration": "5 days",
            "inventory_item_id": item["id"], "dispense_quantity": "8.000",
        },
    )
    assert prescription.status_code == 200, prescription.text
    payload = prescription.json()
    assert payload["medication_name"] == "Amoxicillin 250 mg"
    assert payload["dispensed_quantity"] == "8.000"
    assert payload["stock_unit"] == "capsule"
    assert [allocation["batch_number"] for allocation in payload["stock_allocations"]] == ["EARLY-EXP", "LATE-EXP"]
    assert [allocation["quantity"] for allocation in payload["stock_allocations"]] == ["5.000", "3.000"]

    batches = client.get(f"/api/inventory/batches?item_id={item['id']}&include_depleted=true", headers=admin_headers)
    assert batches.status_code == 200
    remaining = {row["batch_number"]: row["remaining_quantity"] for row in batches.json()}
    assert remaining == {"EARLY-EXP": "0.000", "LATE-EXP": "3.000"}

    items = client.get("/api/inventory/items", headers=admin_headers).json()
    stock = next(row for row in items if row["id"] == item["id"])
    assert stock["available_quantity"] == "3.000"
    assert stock["low_stock"] is False
    # A zero reorder threshold means no automatic reorder alert.
    zero_threshold_response = client.post(
        "/api/inventory/items", headers=admin_headers,
        json={
            "sku": "MED-NOREORDER", "name": "No Reorder Alert",
            "category": "medication", "stock_unit": "tablet", "reorder_level": "0",
        },
    )
    assert zero_threshold_response.status_code == 200, zero_threshold_response.text
    zero_threshold = zero_threshold_response.json()
    assert zero_threshold["reorder_level"] == "0.000"
    assert zero_threshold["low_stock"] is False

    movements = client.get(f"/api/inventory/movements?item_id={item['id']}", headers=admin_headers)
    assert movements.status_code == 200
    assert len(movements.json()) == 4
    assert sum(Decimal(row["quantity"]) for row in movements.json() if row["direction"] == "out") == Decimal("8.000")

    cashbook = client.get("/api/finance/cashbook", headers=admin_headers).json()
    assert cashbook["summary"]["total_expenses"] == "98.00"
    stock_expense = next(row for row in cashbook["entries"] if row["source_type"] == "expense" and row["category"] == "medicines")
    assert stock_expense["description"] == "Stock purchase from Vet Wholesale"
    assert receipt.json()["expense_code"] is not None


def test_inventory_rejects_expired_batches_and_insufficient_dispense(client, admin_headers):
    item = _create_inventory_item(client, admin_headers, sku="MED-002", name="Expired Test Drug")
    receipt = client.post(
        "/api/inventory/receipts", headers=admin_headers,
        json={
            "supplier": "Test Supplier", "paid": False,
            "items": [
                {"inventory_item_id": item["id"], "batch_number": "VALID", "expiry_date": "2027-12-31", "quantity": "4", "unit_cost": "1.00"},
            ],
        },
    )
    assert receipt.status_code == 200, receipt.text

    # Simulate legacy/imported stock with an expired lot. The API correctly
    # refuses new expired receipts, but FEFO must also exclude old expired rows.
    from datetime import date
    from app.models import InventoryBatch, StockMovement, User
    with app.state.test_session_factory() as db:
        admin_id = db.scalar(select(User.id).where(User.username == "admin"))
        legacy_expired = InventoryBatch(
            item_id=item["id"], receipt_id=receipt.json()["id"], batch_number="EXPIRED",
            unit_conversion_id=None, receipt_unit_label=item["stock_unit"],
            receipt_quantity=Decimal("20.000"), base_units_per_receipt_unit=Decimal("1.000000"),
            receipt_unit_cost=Decimal("1.00"),
            expiry_date=date(2020, 1, 1), received_quantity=Decimal("20.000"),
            remaining_quantity=Decimal("20.000"), unit_cost=Decimal("1.00000000"),
            created_by=admin_id,
        )
        db.add(legacy_expired)
        db.flush()
        db.add(StockMovement(
            movement_code="SM-LEGACY-EXPIRED-0001", item_id=item["id"], batch_id=legacy_expired.id,
            source_type="receipt", source_id=receipt.json()["id"], direction="in",
            quantity=Decimal("20.000"), unit_cost=Decimal("1.00"),
            reason="Legacy expired batch imported for regression test", created_by=admin_id,
        ))
        db.commit()

    pet, visit = _create_inventory_test_visit(client, admin_headers)
    response = client.post(
        f"/api/visits/{visit['id']}/prescriptions",
        headers=admin_headers,
        json={
            "medication_name": "Expired Test Drug", "dose": "1 tablet",
            "route": "oral", "frequency": "daily", "duration": "3 days",
            "inventory_item_id": item["id"], "dispense_quantity": "5",
        },
    )
    assert response.status_code == 409
    assert "Insufficient non-expired stock" in response.json()["detail"]
    batches = client.get(f"/api/inventory/batches?item_id={item['id']}&include_depleted=true", headers=admin_headers).json()
    remaining = {row["batch_number"]: row["remaining_quantity"] for row in batches}
    assert remaining == {"EXPIRED": "20.000", "VALID": "4.000"}
    report = client.get(f"/api/pets/{pet['id']}/medical-report", headers=admin_headers).json()
    assert not any(p.get("medication_name") == "Expired Test Drug" for visit_row in report["visits"] for p in visit_row.get("prescriptions", []))


def test_unpaid_inventory_receipt_posts_cashbook_once_when_paid(client, admin_headers):
    item = _create_inventory_item(client, admin_headers, sku="MED-003", name="Credit Purchase Drug")
    receipt = client.post(
        "/api/inventory/receipts", headers=admin_headers,
        json={
            "supplier": "Credit Supplier", "reference": "CREDIT-88", "paid": False,
            "items": [{"inventory_item_id": item["id"], "batch_number": "CREDIT-BATCH", "expiry_date": "2027-11-30", "quantity": "4", "unit_cost": "12.50"}],
        },
    )
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["status"] == "unpaid"
    assert receipt.json()["cashbook_entry_code"] is None
    before = client.get("/api/finance/cashbook", headers=admin_headers).json()
    assert before["summary"]["total_expenses"] == "0.00"

    paid = client.post(
        f"/api/inventory/receipts/{receipt.json()['id']}/pay",
        headers=admin_headers,
        json={"payment_method": "bank_transfer", "reference": "BANK-88"},
    )
    assert paid.status_code == 200, paid.text
    duplicate = client.post(
        f"/api/inventory/receipts/{receipt.json()['id']}/pay",
        headers=admin_headers,
        json={"payment_method": "cash"},
    )
    assert duplicate.status_code == 409
    after = client.get("/api/finance/cashbook", headers=admin_headers).json()
    assert after["summary"]["total_expenses"] == "50.00"
    assert sum(1 for row in after["entries"] if row["source_type"] == "expense" and row["category"] == "medicines") == 1


def test_inventory_adjustments_are_audited_and_stock_ledger_is_append_only(client, admin_headers):
    item = _create_inventory_item(client, admin_headers, sku="MED-004", name="Adjustment Test Drug")
    receipt = client.post(
        "/api/inventory/receipts", headers=admin_headers,
        json={
            "supplier": "Adjustment Supplier", "paid": False,
            "items": [{"inventory_item_id": item["id"], "batch_number": "ADJ-1", "expiry_date": "2027-11-30", "quantity": "5", "unit_cost": "2.00"}],
        },
    )
    assert receipt.status_code == 200, receipt.text
    batch_id = receipt.json()["batches"][0]["batch_id"]

    decrease = client.post(
        f"/api/inventory/batches/{batch_id}/adjustments", headers=admin_headers,
        json={"direction": "out", "quantity": "1.000", "reason": "Damaged during handling"},
    )
    assert decrease.status_code == 200, decrease.text
    increase = client.post(
        f"/api/inventory/batches/{batch_id}/adjustments", headers=admin_headers,
        json={"direction": "in", "quantity": "2.000", "reason": "Verified count correction"},
    )
    assert increase.status_code == 200, increase.text
    assert increase.json()["remaining_quantity"] == "6.000"

    from sqlalchemy import text
    import pytest
    with pytest.raises(Exception, match="stock_movements are append-only"):
        with app.state.test_session_factory() as db:
            db.execute(text("UPDATE stock_movements SET reason = 'tampered'"))
            db.commit()


def test_inventory_permissions_and_audit_visibility_are_enforced(client, admin_headers, staff_headers):
    assert client.get("/api/inventory/items", headers=staff_headers).status_code == 403
    item = _create_inventory_item(client, admin_headers, sku="MED-005", name="Permission Test Drug")
    pet, visit = _create_inventory_test_visit(client, admin_headers)
    denied = client.post(
        f"/api/visits/{visit['id']}/prescriptions",
        headers=staff_headers,
        json={
            "medication_name": "Permission Test Drug", "dose": "1",
            "route": "oral", "frequency": "daily", "duration": "2 days",
            "inventory_item_id": item["id"], "dispense_quantity": "1.000",
        },
    )
    assert denied.status_code == 403

    staff_rows = client.get("/api/users", headers=admin_headers).json()
    staff_id = next(row["id"] for row in staff_rows if row["username"] == "staff")
    assert client.put(
        f"/api/users/{staff_id}/permissions", headers=admin_headers,
        json=[{"permission_key": "audit.view", "allowed": True}],
    ).status_code == 200
    audit = client.get("/api/audit/events?limit=500", headers=staff_headers)
    assert audit.status_code == 200
    assert not any(row["entity_type"] in {"inventory_item", "inventory_receipt", "stock_movement"} for row in audit.json())


def test_dispensed_prescription_cannot_be_deleted_or_detached(client, admin_headers):
    item = _create_inventory_item(client, admin_headers, sku="MED-006", name="Immutable Dispense Drug")
    receipt = client.post(
        "/api/inventory/receipts", headers=admin_headers,
        json={
            "supplier": "Immutability Supplier", "paid": False,
            "items": [{"inventory_item_id": item["id"], "batch_number": "LOCK-1", "expiry_date": "2027-11-30", "quantity": "3", "unit_cost": "2.00"}],
        },
    )
    assert receipt.status_code == 200
    _, visit = _create_inventory_test_visit(client, admin_headers)
    prescription = client.post(
        f"/api/visits/{visit['id']}/prescriptions", headers=admin_headers,
        json={
            "medication_name": "Immutable Dispense Drug", "dose": "1",
            "route": "oral", "frequency": "daily", "duration": "2 days",
            "inventory_item_id": item["id"], "dispense_quantity": "1.000",
        },
    )
    assert prescription.status_code == 200, prescription.text
    delete = client.delete(f"/api/prescriptions/{prescription.json()['id']}", headers=admin_headers)
    assert delete.status_code == 409

    from sqlalchemy import text
    import pytest
    with pytest.raises(Exception, match="inventory_dispenses are append-only"):
        with app.state.test_session_factory() as db:
            db.execute(text("UPDATE inventory_dispenses SET dispensed_quantity = 2"))
            db.commit()


def test_inventory_dispense_audit_requires_inventory_view_permission(client, admin_headers, staff_headers):
    item = _create_inventory_item(client, admin_headers, sku="MED-007", name="Audit Restricted Drug")
    receipt = client.post(
        "/api/inventory/receipts", headers=admin_headers,
        json={
            "supplier": "Audit Supplier", "paid": False,
            "items": [{"inventory_item_id": item["id"], "batch_number": "AUD-1", "expiry_date": "2027-11-30", "quantity": "2", "unit_cost": "1.00"}],
        },
    )
    assert receipt.status_code == 200
    _, visit = _create_inventory_test_visit(client, admin_headers)
    dispensed = client.post(
        f"/api/visits/{visit['id']}/prescriptions", headers=admin_headers,
        json={
            "medication_name": "Audit Restricted Drug", "dose": "1",
            "route": "oral", "frequency": "daily", "duration": "1 day",
            "inventory_item_id": item["id"], "dispense_quantity": "1.000",
        },
    )
    assert dispensed.status_code == 200, dispensed.text

    staff_rows = client.get("/api/users", headers=admin_headers).json()
    staff_id = next(row["id"] for row in staff_rows if row["username"] == "staff")
    assert client.put(
        f"/api/users/{staff_id}/permissions", headers=admin_headers,
        json=[{"permission_key": "audit.view", "allowed": True}],
    ).status_code == 200
    audit_only = client.get("/api/audit/events?limit=500", headers=staff_headers)
    assert audit_only.status_code == 200
    assert not any(row["entity_type"] == "inventory_dispense" for row in audit_only.json())

    assert client.put(
        f"/api/users/{staff_id}/permissions", headers=admin_headers,
        json=[{"permission_key": "inventory.view", "allowed": True}],
    ).status_code == 200
    inventory_view = client.get("/api/audit/events?limit=500", headers=staff_headers)
    assert any(row["entity_type"] == "inventory_dispense" for row in inventory_view.json())


def test_vaccine_administration_dispenses_one_fefo_batch_and_preserves_lot(client, admin_headers):
    item_response = client.post(
        "/api/inventory/items", headers=admin_headers,
        json={
            "sku": "VAC-001", "name": "Rabies Vaccine", "category": "vaccine",
            "stock_unit": "dose", "reorder_level": "1.000",
        },
    )
    assert item_response.status_code == 200, item_response.text
    item = item_response.json()
    receipt = client.post(
        "/api/inventory/receipts", headers=admin_headers,
        json={
            "supplier": "Vaccine Distributor", "paid": False,
            "items": [
                {"inventory_item_id": item["id"], "batch_number": "RAB-LATE", "expiry_date": "2027-11-30", "quantity": "10", "unit_cost": "20.00"},
                {"inventory_item_id": item["id"], "batch_number": "RAB-EARLY", "expiry_date": "2027-03-30", "quantity": "2", "unit_cost": "22.00"},
            ],
        },
    )
    assert receipt.status_code == 200, receipt.text
    owner = client.post(
        "/api/owners", headers=admin_headers,
        json={"full_name": "Vaccine Owner", "phone": "+201099900008"},
    ).json()
    pet = client.post(
        f"/api/owners/{owner['id']}/pets", headers=admin_headers,
        json={"name": "Vaccine Pet", "species": "Dog"},
    ).json()

    vaccination = client.post(
        f"/api/pets/{pet['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_name": "Rabies", "administered_at": "2026-11-23T10:00:00+02:00",
            "route": "subcutaneous", "inventory_item_id": item["id"], "dispense_quantity": "1.000",
        },
    )
    assert vaccination.status_code == 200, vaccination.text
    record = vaccination.json()
    assert record["vaccine_name"] == "Rabies Vaccine"
    assert record["lot_number"] == "RAB-EARLY"
    assert record["batch_expiry"] == "2027-03-30"
    assert record["dispensed_quantity"] == "1.000"
    assert record["stock_allocations"][0]["batch_number"] == "RAB-EARLY"

    remaining = client.get(
        f"/api/inventory/batches?item_id={item['id']}&include_depleted=true",
        headers=admin_headers,
    ).json()
    balances = {row["batch_number"]: row["remaining_quantity"] for row in remaining}
    assert balances == {"RAB-LATE": "10.000", "RAB-EARLY": "1.000"}
    movements = client.get(f"/api/inventory/movements?item_id={item['id']}", headers=admin_headers).json()
    assert any(row["source_type"] == "vaccination" and row["source_id"] == record["id"] for row in movements)
    deleted = client.delete(f"/api/vaccinations/{record['id']}", headers=admin_headers)
    assert deleted.status_code == 409


def test_vaccine_dose_is_not_split_across_multiple_batches(client, admin_headers):
    item_response = client.post(
        "/api/inventory/items", headers=admin_headers,
        json={"sku": "VAC-002", "name": "Single Lot Vaccine", "category": "vaccine", "stock_unit": "dose"},
    )
    assert item_response.status_code == 200, item_response.text
    item = item_response.json()
    receipt = client.post(
        "/api/inventory/receipts", headers=admin_headers,
        json={
            "supplier": "Small Lot Distributor", "paid": False,
            "items": [
                {"inventory_item_id": item["id"], "batch_number": "LOT-A", "expiry_date": "2027-03-30", "quantity": "0.500", "unit_cost": "10.00"},
                {"inventory_item_id": item["id"], "batch_number": "LOT-B", "expiry_date": "2027-04-30", "quantity": "0.500", "unit_cost": "10.00"},
            ],
        },
    )
    assert receipt.status_code == 200, receipt.text
    owner = client.post(
        "/api/owners", headers=admin_headers,
        json={"full_name": "No Split Owner", "phone": "+201099900009"},
    ).json()
    pet = client.post(
        f"/api/owners/{owner['id']}/pets", headers=admin_headers,
        json={"name": "No Split Pet", "species": "Cat"},
    ).json()
    vaccination = client.post(
        f"/api/pets/{pet['id']}/vaccinations", headers=admin_headers,
        json={
            "vaccine_name": "Single Lot Vaccine", "administered_at": "2026-11-23T10:00:00+02:00",
            "inventory_item_id": item["id"], "dispense_quantity": "1.000",
        },
    )
    assert vaccination.status_code == 409
    assert "No single non-expired vaccine batch" in vaccination.json()["detail"]
    batches = client.get(
        f"/api/inventory/batches?item_id={item['id']}&include_depleted=true",
        headers=admin_headers,
    ).json()
    assert all(row["remaining_quantity"] == "0.500" for row in batches)


def test_medication_and_vaccine_receipts_require_expiry_dates(client, admin_headers):
    item = _create_inventory_item(client, admin_headers, sku="MED-008", name="Expiry Required Drug")
    missing_expiry = client.post(
        "/api/inventory/receipts", headers=admin_headers,
        json={
            "supplier": "Expiry Supplier", "paid": False,
            "items": [{"inventory_item_id": item["id"], "batch_number": "NO-EXP", "quantity": "5", "unit_cost": "1.00"}],
        },
    )
    assert missing_expiry.status_code == 422
    assert "Expiry date is required" in missing_expiry.json()["detail"]

    vaccine_item = client.post(
        "/api/inventory/items", headers=admin_headers,
        json={"sku": "VAC-008", "name": "Expiry Required Vaccine", "category": "vaccine", "stock_unit": "dose"},
    ).json()
    missing_vaccine_expiry = client.post(
        "/api/inventory/receipts", headers=admin_headers,
        json={
            "supplier": "Expiry Supplier", "paid": False,
            "items": [{"inventory_item_id": vaccine_item["id"], "batch_number": "VAC-NO-EXP", "quantity": "1", "unit_cost": "1.00"}],
        },
    )
    assert missing_vaccine_expiry.status_code == 422
    assert "Expiry date is required" in missing_vaccine_expiry.json()["detail"]

    expired_at_receipt = client.post(
        "/api/inventory/receipts", headers=admin_headers,
        json={
            "supplier": "Expiry Supplier", "paid": False,
            "items": [{"inventory_item_id": item["id"], "batch_number": "ALREADY-EXPIRED", "expiry_date": "2020-01-01", "quantity": "5", "unit_cost": "1.00"}],
        },
    )
    assert expired_at_receipt.status_code == 422
    detail = expired_at_receipt.json()["detail"]
    detail_text = " ".join(str(part) for part in detail) if isinstance(detail, list) else str(detail)
    assert "already expired" in detail_text.lower()




def test_inventory_item_edit_deactivation_and_historical_unit_safety(client, admin_headers, staff_headers):
    item = _create_inventory_item(client, admin_headers, sku="MED-EDIT-001", name="Editable Stock Item")

    original_payload = {
        "sku": "MED-EDIT-001",
        "name": "Editable Stock Item - Updated",
        "category": "medication",
        "active_ingredient": "Active ingredient A",
        "dosage_form": "tablet",
        "stock_unit": "tablet",
        "reorder_level": "2.000",
        "default_sale_price": "25.50",
        "is_active": True,
    }
    denied = client.put(
        f"/api/inventory/items/{item['id']}",
        headers=staff_headers,
        json=original_payload,
    )
    assert denied.status_code == 403

    updated = client.put(
        f"/api/inventory/items/{item['id']}",
        headers=admin_headers,
        json=original_payload,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "Editable Stock Item - Updated"
    assert updated.json()["active_ingredient"] == "Active ingredient A"
    assert updated.json()["default_sale_price"] == "25.50"

    receipt = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Historical Unit Safety Supplier",
            "paid": False,
            "items": [{
                "inventory_item_id": item["id"],
                "batch_number": "EDIT-LOT-1",
                "expiry_date": "2027-12-31",
                "quantity": "4.000",
                "unit_cost": "3.00",
            }],
        },
    )
    assert receipt.status_code == 200, receipt.text

    changed_unit = {**original_payload, "stock_unit": "box"}
    rejected_unit = client.put(
        f"/api/inventory/items/{item['id']}",
        headers=admin_headers,
        json=changed_unit,
    )
    assert rejected_unit.status_code == 409
    assert "stock unit cannot change" in rejected_unit.json()["detail"]

    changed_category = {**original_payload, "category": "consumable"}
    rejected_category = client.put(
        f"/api/inventory/items/{item['id']}",
        headers=admin_headers,
        json=changed_category,
    )
    assert rejected_category.status_code == 409
    assert "category cannot change" in rejected_category.json()["detail"]

    deactivated_payload = {**original_payload, "name": "Deactivated Stock Item", "is_active": False}
    deactivated = client.put(
        f"/api/inventory/items/{item['id']}",
        headers=admin_headers,
        json=deactivated_payload,
    )
    assert deactivated.status_code == 200, deactivated.text
    assert deactivated.json()["is_active"] is False

    default_list = client.get("/api/inventory/items", headers=admin_headers)
    assert default_list.status_code == 200
    assert not any(row["id"] == item["id"] for row in default_list.json())

    all_items = client.get(
        "/api/inventory/items?include_inactive=true",
        headers=admin_headers,
    )
    assert all_items.status_code == 200
    inactive = next(row for row in all_items.json() if row["id"] == item["id"])
    assert inactive["is_active"] is False
    assert inactive["on_hand"] == "4.000"

    blocked_receipt = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Inactive SKU Supplier",
            "paid": False,
            "items": [{
                "inventory_item_id": item["id"],
                "batch_number": "BLOCKED-LOT",
                "expiry_date": "2027-12-31",
                "quantity": "1.000",
                "unit_cost": "1.00",
            }],
        },
    )
    assert blocked_receipt.status_code == 422

    from app.models import AuditEvent
    with app.state.test_session_factory() as db:
        updates = db.scalars(
            select(AuditEvent).where(
                AuditEvent.entity_type == "inventory_item",
                AuditEvent.entity_id == str(item["id"]),
                AuditEvent.action == "INVENTORY_ITEM_UPDATE",
            )
        ).all()
        assert len(updates) == 2
        assert all(row.old_value and row.new_value for row in updates)


def test_inventory_stocktake_is_atomic_audited_and_rejects_stale_counts(client, admin_headers, staff_headers):
    item = _create_inventory_item(client, admin_headers, sku="MED-STOCKTAKE-001", name="Stocktake Test Drug")
    receipt = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Stocktake Test Supplier",
            "paid": False,
            "items": [{
                "inventory_item_id": item["id"],
                "batch_number": "COUNT-LOT-01",
                "expiry_date": "2027-12-31",
                "quantity": "5.000",
                "unit_cost": "2.50",
            }],
        },
    )
    assert receipt.status_code == 200, receipt.text
    batch_id = receipt.json()["batches"][0]["batch_id"]

    denied = client.post(
        f"/api/inventory/batches/{batch_id}/stocktake",
        headers=staff_headers,
        json={"expected_quantity": "5.000", "counted_quantity": "4.000", "reason": "Physical count"},
    )
    assert denied.status_code == 403

    decrease = client.post(
        f"/api/inventory/batches/{batch_id}/stocktake",
        headers=admin_headers,
        json={
            "expected_quantity": "5.000",
            "counted_quantity": "3.000",
            "reason": "Physical count found two units missing",
        },
    )
    assert decrease.status_code == 200, decrease.text
    assert decrease.json()["changed"] is True
    assert decrease.json()["difference"] == "-2.000"
    assert decrease.json()["remaining_quantity"] == "3.000"

    # The submitted expected balance is a compare-and-swap guard: a stale
    # screen must not overwrite a concurrent dispense/receipt/adjustment.
    stale = client.post(
        f"/api/inventory/batches/{batch_id}/stocktake",
        headers=admin_headers,
        json={
            "expected_quantity": "5.000",
            "counted_quantity": "4.000",
            "reason": "Stale count must be rejected",
        },
    )
    assert stale.status_code == 409
    assert "Stock changed" in stale.json()["detail"]

    increase = client.post(
        f"/api/inventory/batches/{batch_id}/stocktake",
        headers=admin_headers,
        json={
            "expected_quantity": "3.000",
            "counted_quantity": "4.000",
            "reason": "Second count confirmed one additional unit",
        },
    )
    assert increase.status_code == 200, increase.text
    assert increase.json()["difference"] == "1.000"
    assert increase.json()["remaining_quantity"] == "4.000"

    unchanged = client.post(
        f"/api/inventory/batches/{batch_id}/stocktake",
        headers=admin_headers,
        json={
            "expected_quantity": "4.000",
            "counted_quantity": "4.000",
            "reason": "Physical count matches the system",
        },
    )
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["changed"] is False
    assert unchanged.json()["movement_code"] is None
    assert unchanged.json()["remaining_quantity"] == "4.000"

    # A physical count may correctly record expired stock still on the shelf,
    # but the inventory availability calculation must continue to exclude it.
    from datetime import date
    from app.models import AuditEvent, InventoryAdjustment, InventoryBatch, StockMovement
    with app.state.test_session_factory() as db:
        batch = db.get(InventoryBatch, batch_id)
        assert batch is not None
        batch.expiry_date = date(2020, 1, 1)
        db.commit()

    expired_stocktake = client.post(
        f"/api/inventory/batches/{batch_id}/stocktake",
        headers=admin_headers,
        json={
            "expected_quantity": "4.000",
            "counted_quantity": "5.000",
            "reason": "Expired batch physical count only",
        },
    )
    assert expired_stocktake.status_code == 200, expired_stocktake.text
    assert expired_stocktake.json()["expired"] is True
    assert expired_stocktake.json()["remaining_quantity"] == "5.000"

    listed_items = client.get("/api/inventory/items", headers=admin_headers)
    assert listed_items.status_code == 200
    listed_item = next(row for row in listed_items.json() if row["id"] == item["id"])
    assert listed_item["available_quantity"] == "0.000"
    assert listed_item["expired_quantity"] == "5.000"

    with app.state.test_session_factory() as db:
        batch = db.get(InventoryBatch, batch_id)
        assert batch is not None
        assert Decimal(batch.remaining_quantity) == Decimal("5.000")

        adjustments = db.scalars(
            select(InventoryAdjustment).where(InventoryAdjustment.batch_id == batch_id)
        ).all()
        assert len(adjustments) == 3
        assert {row.direction for row in adjustments} == {"in", "out"}
        assert [Decimal(row.quantity) for row in adjustments].count(Decimal("1.000")) == 2
        assert [Decimal(row.quantity) for row in adjustments].count(Decimal("2.000")) == 1

        movements = db.scalars(
            select(StockMovement).where(
                StockMovement.batch_id == batch_id,
                StockMovement.source_type == "adjustment",
            )
        ).all()
        assert len(movements) == 3
        assert sum(
            (Decimal(row.quantity) for row in movements if row.direction == "in"),
            Decimal("0.000"),
        ) == Decimal("2.000")
        assert sum(
            (Decimal(row.quantity) for row in movements if row.direction == "out"),
            Decimal("0.000"),
        ) == Decimal("2.000")

        events = db.scalars(
            select(AuditEvent).where(
                AuditEvent.entity_type == "inventory_batch",
                AuditEvent.entity_id == str(batch_id),
            )
        ).all()
        assert sum(row.action == "INVENTORY_STOCKTAKE" for row in events) == 3
        assert sum(row.action == "INVENTORY_STOCKTAKE_NO_CHANGE" for row in events) == 1
        assert all(row.old_value is not None and row.new_value is not None for row in events)



def test_supplier_returns_reduce_stock_and_issue_audited_credit_notes(client, admin_headers, staff_headers):
    item = _create_inventory_item(
        client, admin_headers, sku="MED-SUP-RETURN-001", name="Supplier Return Test Drug"
    )
    receipt = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Vet Wholesale Returns",
            "paid": False,
            "items": [{
                "inventory_item_id": item["id"],
                "batch_number": "SUP-RETURN-LOT-01",
                "expiry_date": "2028-12-31",
                "quantity": "10.000",
                "unit_cost": "2.50",
            }],
        },
    )
    assert receipt.status_code == 200, receipt.text
    batch_id = receipt.json()["batches"][0]["batch_id"]

    cashbook_before = client.get("/api/finance/cashbook", headers=admin_headers)
    assert cashbook_before.status_code == 200, cashbook_before.text
    before_count = cashbook_before.json()["summary"]["entries_count"]

    payload = {
        "supplier": "Vet Wholesale Returns",
        "credit_note_number": "CN-2026-001",
        "reason": "Supplier agreed to accept unopened surplus stock",
        "lines": [{"batch_id": batch_id, "quantity": "4.000"}],
    }
    denied = client.post("/api/inventory/supplier-returns", headers=staff_headers, json=payload)
    assert denied.status_code == 403

    wrong_supplier = {**payload, "supplier": "Different Supplier"}
    rejected_supplier = client.post(
        "/api/inventory/supplier-returns", headers=admin_headers, json=wrong_supplier
    )
    assert rejected_supplier.status_code == 422

    excessive = {
        **payload,
        "lines": [{"batch_id": batch_id, "quantity": "11.000"}],
    }
    rejected_quantity = client.post(
        "/api/inventory/supplier-returns", headers=admin_headers, json=excessive
    )
    assert rejected_quantity.status_code == 409

    returned = client.post("/api/inventory/supplier-returns", headers=admin_headers, json=payload)
    assert returned.status_code == 200, returned.text
    result = returned.json()
    assert result["return_code"].startswith("SRT-")
    assert result["credit_note_number"] == "CN-2026-001"
    assert result["total_credit"] == "10.00"
    assert result["status"] == "issued"
    assert len(result["lines"]) == 1
    assert result["lines"][0]["quantity"] == "4.000"
    assert result["lines"][0]["credit_total"] == "10.00"
    assert result["lines"][0]["remaining_quantity"] == "6.000"

    batches = client.get(
        f"/api/inventory/batches?item_id={item['id']}&include_depleted=true",
        headers=admin_headers,
    )
    assert batches.status_code == 200, batches.text
    batch = next(row for row in batches.json() if row["id"] == batch_id)
    assert batch["remaining_quantity"] == "6.000"

    movements = client.get(f"/api/inventory/movements?item_id={item['id']}", headers=admin_headers)
    assert movements.status_code == 200, movements.text
    return_movement = next(
        row for row in movements.json()
        if row["reason"].startswith("Supplier return ")
    )
    assert return_movement["direction"] == "out"
    assert return_movement["quantity"] == "4.000"
    assert return_movement["source_type"] == "adjustment"

    listed = client.get("/api/inventory/supplier-returns", headers=admin_headers)
    assert listed.status_code == 200, listed.text
    assert any(row["return_code"] == result["return_code"] for row in listed.json())

    # Issuing a supplier credit note is not a cash receipt. Cashbook income is
    # recorded only when the supplier actually pays/refunds the credit.
    cashbook_after = client.get("/api/finance/cashbook", headers=admin_headers)
    assert cashbook_after.status_code == 200
    assert cashbook_after.json()["summary"]["entries_count"] == before_count
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True


def test_supplier_credit_note_partial_settlement_updates_cashbook_without_overcollection(client, admin_headers, staff_headers):
    item = _create_inventory_item(
        client, admin_headers, sku="MED-CREDIT-SETTLE-001", name="Supplier Credit Settlement Test Drug"
    )
    receipt = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Vet Wholesale Credit",
            "paid": False,
            "items": [{
                "inventory_item_id": item["id"],
                "batch_number": "CREDIT-LOT-01",
                "expiry_date": "2028-12-31",
                "quantity": "10.000",
                "unit_cost": "2.50",
            }],
        },
    )
    assert receipt.status_code == 200, receipt.text
    batch_id = receipt.json()["batches"][0]["batch_id"]
    returned = client.post(
        "/api/inventory/supplier-returns",
        headers=admin_headers,
        json={
            "supplier": "Vet Wholesale Credit",
            "credit_note_number": "CN-CREDIT-SETTLE-001",
            "reason": "Return unopened excess stock",
            "lines": [{"batch_id": batch_id, "quantity": "4.000"}],
        },
    )
    assert returned.status_code == 200, returned.text
    document = returned.json()

    # Inventory audit viewers can see the supplier-return source event, but not
    # a financial settlement entry without finance.view.
    staff_id = next(
        row["id"] for row in client.get("/api/users", headers=admin_headers).json()
        if row["username"] == "staff"
    )
    permission_update = client.put(
        f"/api/users/{staff_id}/permissions",
        headers=admin_headers,
        json=[
            {"permission_key": "audit.view", "allowed": True},
            {"permission_key": "inventory.view", "allowed": True},
            {"permission_key": "finance.view", "allowed": False},
        ],
    )
    assert permission_update.status_code == 200, permission_update.text
    inventory_audit = client.get("/api/audit/events?limit=500", headers=staff_headers)
    assert inventory_audit.status_code == 200, inventory_audit.text
    supplier_audit_event = next(
        row for row in inventory_audit.json()
        if row["entity_type"] == "supplier_return"
        and row["entity_id"] == str(document["id"])
    )
    assert not any(
        secret in str(supplier_audit_event.get("new_value"))
        for secret in ("total_credit", "unit_cost", "credit_total")
    )
    assert not any(row["entity_type"] == "cashbook" for row in inventory_audit.json())

    # Inventory-only access must not expose purchase/sale valuation through
    # inventory read APIs or their audit feed.
    priced_item_response = client.post(
        "/api/inventory/items",
        headers=admin_headers,
        json={
            "sku": "MED-PRIVATE-PRICE-001",
            "name": "Private Sale Price Probe",
            "category": "consumable",
            "stock_unit": "unit",
            "default_sale_price": "12.00",
        },
    )
    assert priced_item_response.status_code == 200, priced_item_response.text
    priced_item_id = priced_item_response.json()["id"]

    staff_items = client.get("/api/inventory/items", headers=staff_headers)
    staff_receipts = client.get("/api/inventory/receipts", headers=staff_headers)
    staff_batches = client.get(
        f"/api/inventory/batches?item_id={item['id']}&include_depleted=true",
        headers=staff_headers,
    )
    staff_movements = client.get(
        f"/api/inventory/movements?item_id={item['id']}",
        headers=staff_headers,
    )
    staff_returns = client.get("/api/inventory/supplier-returns", headers=staff_headers)
    assert all(response.status_code == 200 for response in (
        staff_items, staff_receipts, staff_batches, staff_movements, staff_returns
    ))
    assert "default_sale_price" not in next(
        row for row in staff_items.json() if row["id"] == priced_item_id
    )
    staff_receipt = next(row for row in staff_receipts.json() if row["id"] == receipt.json()["id"])
    assert not {"total_cost", "payment_method", "paid_at"} & set(staff_receipt)
    staff_batch = next(row for row in staff_batches.json() if row["id"] == batch_id)
    assert "unit_cost" not in staff_batch
    assert all("unit_cost" not in row for row in staff_movements.json())
    staff_return = next(row for row in staff_returns.json() if row["id"] == document["id"])
    assert not {"total_credit", "settled_amount", "outstanding_credit"} & set(staff_return)

    # Admin/finance users retain the values needed for purchasing and reconciliation.
    admin_items = client.get("/api/inventory/items", headers=admin_headers)
    admin_receipts = client.get("/api/inventory/receipts", headers=admin_headers)
    admin_batches = client.get(
        f"/api/inventory/batches?item_id={item['id']}&include_depleted=true",
        headers=admin_headers,
    )
    admin_returns = client.get("/api/inventory/supplier-returns", headers=admin_headers)
    assert "default_sale_price" in next(
        row for row in admin_items.json() if row["id"] == priced_item_id
    )
    assert "total_cost" in next(row for row in admin_receipts.json() if row["id"] == receipt.json()["id"])
    assert "unit_cost" in next(row for row in admin_batches.json() if row["id"] == batch_id)
    assert "total_credit" in next(row for row in admin_returns.json() if row["id"] == document["id"])

    from sqlalchemy import text
    import pytest
    with app.state.test_session_factory() as db:
        line_id = db.execute(
            text("SELECT id FROM supplier_return_lines WHERE supplier_return_id = :id"),
            {"id": document["id"]},
        ).scalar_one()
    with pytest.raises(Exception, match="supplier_returns are append-only"):
        with app.state.test_session_factory() as db:
            db.execute(
                text("UPDATE supplier_returns SET total_credit = 0.01 WHERE id = :id"),
                {"id": document["id"]},
            )
            db.commit()
    with pytest.raises(Exception, match="supplier_return_lines are append-only"):
        with app.state.test_session_factory() as db:
            db.execute(
                text("DELETE FROM supplier_return_lines WHERE id = :id"),
                {"id": line_id},
            )
            db.commit()

    before = client.get("/api/finance/cashbook", headers=admin_headers)
    assert before.status_code == 200, before.text
    before_count = before.json()["summary"]["entries_count"]
    before_income = Decimal(before.json()["summary"]["total_income"])

    payload = {
        "amount": "4.50",
        "method": "bank_transfer",
        "reference": "BANK-REF-001",
        "received_at": "2026-11-24T10:00:00+02:00",
    }
    denied = client.post(
        f"/api/inventory/supplier-returns/{document['id']}/settlements",
        headers=staff_headers,
        json=payload,
    )
    assert denied.status_code == 403

    invalid_method = client.post(
        f"/api/inventory/supplier-returns/{document['id']}/settlements",
        headers=admin_headers,
        json={**payload, "method": "crypto"},
    )
    assert invalid_method.status_code == 422

    partial = client.post(
        f"/api/inventory/supplier-returns/{document['id']}/settlements",
        headers=admin_headers,
        json=payload,
    )
    assert partial.status_code == 200, partial.text
    partial_result = partial.json()
    assert partial_result["amount_received"] == "4.50"
    assert partial_result["settled_amount"] == "4.50"
    assert partial_result["outstanding_credit"] == "5.50"
    assert partial_result["status"] == "partially_settled"
    assert partial_result["cashbook_entry_code"].startswith("CB-")

    # A finance.create-only user may record an amount but must not learn the
    # outstanding balance from an over-collection error response.
    grant_settlement_only = client.put(
        f"/api/users/{staff_id}/permissions",
        headers=admin_headers,
        json=[
            {"permission_key": "audit.view", "allowed": True},
            {"permission_key": "inventory.view", "allowed": True},
            {"permission_key": "finance.view", "allowed": False},
            {"permission_key": "finance.create", "allowed": True},
        ],
    )
    assert grant_settlement_only.status_code == 200, grant_settlement_only.text
    limited_overpayment = client.post(
        f"/api/inventory/supplier-returns/{document['id']}/settlements",
        headers=staff_headers,
        json={"amount": "5.51", "method": "cash"},
    )
    assert limited_overpayment.status_code == 409
    assert "5.50" not in limited_overpayment.text
    assert "outstanding supplier credit" in limited_overpayment.json()["detail"]

    # The header's settlement status can advance, but never regress.
    with pytest.raises(Exception, match="supplier_returns are append-only"):
        with app.state.test_session_factory() as db:
            db.execute(
                text("UPDATE supplier_returns SET status = 'issued' WHERE id = :id"),
                {"id": document["id"]},
            )
            db.commit()


    listed = client.get("/api/inventory/supplier-returns", headers=admin_headers)
    assert listed.status_code == 200, listed.text
    listed_document = next(row for row in listed.json() if row["id"] == document["id"])
    assert listed_document["status"] == "partially_settled"
    assert listed_document["settled_amount"] == "4.50"
    assert listed_document["outstanding_credit"] == "5.50"

    overpayment = client.post(
        f"/api/inventory/supplier-returns/{document['id']}/settlements",
        headers=admin_headers,
        json={"amount": "5.51", "method": "cash"},
    )
    assert overpayment.status_code == 409
    assert "exceeds the remaining" in overpayment.json()["detail"]

    middle = client.get("/api/finance/cashbook", headers=admin_headers)
    assert middle.status_code == 200
    assert middle.json()["summary"]["entries_count"] == before_count + 1
    assert Decimal(middle.json()["summary"]["total_income"]) == before_income + Decimal("4.50")
    ledger_entry = next(
        row for row in middle.json()["entries"]
        if row["source_type"] == "supplier_credit_settlement"
        and row["source_id"] == partial_result["id"]
    )
    assert ledger_entry["direction"] == "income"
    assert ledger_entry["category"] == "supplier_refund"
    assert ledger_entry["amount"] == "4.50"
    assert ledger_entry["method"] == "bank_transfer"

    final = client.post(
        f"/api/inventory/supplier-returns/{document['id']}/settlements",
        headers=admin_headers,
        json={"amount": "5.50", "method": "cash", "reference": "CASH-REF-002"},
    )
    assert final.status_code == 200, final.text
    final_result = final.json()
    assert final_result["settled_amount"] == "10.00"
    assert final_result["outstanding_credit"] == "0.00"
    assert final_result["status"] == "settled"

    after_full = client.post(
        f"/api/inventory/supplier-returns/{document['id']}/settlements",
        headers=admin_headers,
        json={"amount": "0.01", "method": "cash"},
    )
    assert after_full.status_code == 409

    final_list = client.get("/api/inventory/supplier-returns", headers=admin_headers).json()
    final_document = next(row for row in final_list if row["id"] == document["id"])
    assert final_document["status"] == "settled"
    assert final_document["settled_amount"] == "10.00"
    assert final_document["outstanding_credit"] == "0.00"

    denied_history = client.get(
        f"/api/inventory/supplier-returns/{document['id']}/settlements",
        headers=staff_headers,
    )
    assert denied_history.status_code == 403
    history = client.get(
        f"/api/inventory/supplier-returns/{document['id']}/settlements",
        headers=admin_headers,
    )
    assert history.status_code == 200, history.text
    assert len(history.json()) == 2
    assert sum(Decimal(row["amount"]) for row in history.json()) == Decimal("10.00")

    after = client.get("/api/finance/cashbook", headers=admin_headers)
    assert after.status_code == 200
    assert after.json()["summary"]["entries_count"] == before_count + 2
    assert Decimal(after.json()["summary"]["total_income"]) == before_income + Decimal("10.00")

    from sqlalchemy import text
    import pytest
    with pytest.raises(Exception, match="supplier_credit_settlements are append-only"):
        with app.state.test_session_factory() as db:
            db.execute(
                text("UPDATE supplier_credit_settlements SET reference = 'tampered' WHERE id = :id"),
                {"id": partial_result["id"]},
            )
            db.commit()
    with pytest.raises(Exception, match="supplier_credit_settlements are append-only"):
        with app.state.test_session_factory() as db:
            db.execute(
                text("DELETE FROM supplier_credit_settlements WHERE id = :id"),
                {"id": partial_result["id"]},
            )
            db.commit()

    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True


def test_supplier_return_cannot_return_same_batch_twice_in_one_document(client, admin_headers):
    item = _create_inventory_item(
        client, admin_headers, sku="MED-SUP-RETURN-002", name="Duplicate Return Test Drug"
    )
    receipt = client.post(
        "/api/inventory/receipts", headers=admin_headers,
        json={
            "supplier": "Vet Wholesale Duplicate",
            "paid": False,
            "items": [{
                "inventory_item_id": item["id"],
                "batch_number": "DUP-RETURN-LOT",
                "expiry_date": "2028-12-31",
                "quantity": "5.000",
                "unit_cost": "1.00",
            }],
        },
    )
    assert receipt.status_code == 200, receipt.text
    batch_id = receipt.json()["batches"][0]["batch_id"]
    invalid = client.post(
        "/api/inventory/supplier-returns",
        headers=admin_headers,
        json={
            "supplier": "Vet Wholesale Duplicate",
            "reason": "Duplicate line check",
            "lines": [
                {"batch_id": batch_id, "quantity": "1.000"},
                {"batch_id": batch_id, "quantity": "1.000"},
            ],
        },
    )
    assert invalid.status_code == 422



def test_package_unit_receipt_conversion_keeps_base_stock_and_history(client, admin_headers):
    item = _create_inventory_item(client, admin_headers, sku="PKG-001", name="Package Conversion Test Drug")
    conversion = client.post(
        f"/api/inventory/items/{item['id']}/unit-conversions",
        headers=admin_headers,
        json={"unit_label": "علبة", "base_units_per_package": "10.000000"},
    )
    assert conversion.status_code == 200, conversion.text
    conversion_data = conversion.json()
    assert conversion_data["version"] == 1
    assert conversion_data["is_active"] is True
    assert conversion_data["base_units_per_package"] == "10.000000"

    receipt = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Package Supplier",
            "paid": True,
            "payment_method": "cash",
            "items": [{
                "inventory_item_id": item["id"],
                "unit_conversion_id": conversion_data["id"],
                "batch_number": "BOX-10",
                "expiry_date": "2027-12-31",
                "quantity": "2.000",
                "unit_cost": "100.00",
            }],
        },
    )
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["total_cost"] == "200.00"
    assert receipt.json()["batches"][0]["quantity"] == "20.000"
    assert receipt.json()["batches"][0]["stock_unit"] == "capsule"
    assert receipt.json()["batches"][0]["receipt_unit_label"] == "علبة"
    assert receipt.json()["batches"][0]["receipt_quantity"] == "2.000"
    assert receipt.json()["batches"][0]["base_units_per_receipt_unit"] == "10.000000"

    batches = client.get(
        f"/api/inventory/batches?item_id={item['id']}&include_depleted=true",
        headers=admin_headers,
    )
    assert batches.status_code == 200, batches.text
    batch = next(row for row in batches.json() if row["batch_number"] == "BOX-10")
    assert batch["received_quantity"] == "20.000"
    assert batch["remaining_quantity"] == "20.000"
    assert batch["receipt_unit_label"] == "علبة"
    assert batch["receipt_quantity"] == "2.000"
    assert batch["base_units_per_receipt_unit"] == "10.000000"
    assert batch["unit_cost"] == "10.00000000"

    pet, visit = _create_inventory_test_visit(client, admin_headers)
    prescription = client.post(
        f"/api/visits/{visit['id']}/prescriptions",
        headers=admin_headers,
        json={
            "medication_name": "Package Conversion Test Drug",
            "dose": "1 capsule", "route": "oral", "frequency": "once",
            "duration": "1 day", "inventory_item_id": item["id"],
            "dispense_quantity": "12.000",
        },
    )
    assert prescription.status_code == 200, prescription.text
    assert prescription.json()["dispensed_quantity"] == "12.000"

    supplier_return = client.post(
        "/api/inventory/supplier-returns",
        headers=admin_headers,
        json={
            "supplier": "Package Supplier",
            "reason": "Return two base units",
            "lines": [{"batch_id": batch["id"], "quantity": "2.000"}],
        },
    )
    assert supplier_return.status_code == 200, supplier_return.text
    assert supplier_return.json()["total_credit"] == "20.00"
    assert supplier_return.json()["lines"][0]["unit_cost"] == "10.00000000"
    assert supplier_return.json()["lines"][0]["credit_total"] == "20.00"

    deactivated = client.post(
        f"/api/inventory/unit-conversions/{conversion_data['id']}/deactivate",
        headers=admin_headers,
    )
    assert deactivated.status_code == 200, deactivated.text
    assert deactivated.json()["is_active"] is False

    history = client.get(
        f"/api/inventory/batches?item_id={item['id']}&include_depleted=true",
        headers=admin_headers,
    )
    historical_batch = next(row for row in history.json() if row["batch_number"] == "BOX-10")
    assert historical_batch["receipt_unit_label"] == "علبة"
    assert historical_batch["receipt_quantity"] == "2.000"
    assert historical_batch["base_units_per_receipt_unit"] == "10.000000"

    inactive_receipt = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Package Supplier", "paid": False,
            "items": [{
                "inventory_item_id": item["id"],
                "unit_conversion_id": conversion_data["id"],
                "batch_number": "INACTIVE-UNIT",
                "expiry_date": "2027-12-31",
                "quantity": "1.000", "unit_cost": "100.00",
            }],
        },
    )
    assert inactive_receipt.status_code == 422

    next_version = client.post(
        f"/api/inventory/items/{item['id']}/unit-conversions",
        headers=admin_headers,
        json={"unit_label": "علبة", "base_units_per_package": "12.000000"},
    )
    assert next_version.status_code == 200, next_version.text
    assert next_version.json()["version"] == 2

    next_receipt = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Package Supplier", "paid": False,
            "items": [{
                "inventory_item_id": item["id"],
                "unit_conversion_id": next_version.json()["id"],
                "batch_number": "BOX-12",
                "expiry_date": "2027-12-31",
                "quantity": "1.000", "unit_cost": "120.00",
            }],
        },
    )
    assert next_receipt.status_code == 200, next_receipt.text
    assert next_receipt.json()["batches"][0]["quantity"] == "12.000"


def test_package_unit_conversion_rejects_wrong_item_and_rounded_quantity(client, admin_headers, staff_headers):
    item_a = _create_inventory_item(client, admin_headers, sku="PKG-002", name="Package A")
    item_b = _create_inventory_item(client, admin_headers, sku="PKG-003", name="Package B")
    conversion_a = client.post(
        f"/api/inventory/items/{item_a['id']}/unit-conversions",
        headers=admin_headers,
        json={"unit_label": "Box", "base_units_per_package": "10.000000"},
    )
    assert conversion_a.status_code == 200, conversion_a.text

    # The base unit is part of every conversion's meaning, so it cannot be
    # changed after a conversion definition exists, even before the first receipt.
    change_base_unit = client.put(
        f"/api/inventory/items/{item_a['id']}",
        headers=admin_headers,
        json={
            "sku": item_a["sku"],
            "name": item_a["name"],
            "category": item_a["category"],
            "stock_unit": "tablet",
            "is_active": True,
        },
    )
    assert change_base_unit.status_code == 409
    assert "package-unit definitions" in change_base_unit.json()["detail"]

    wrong_item = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Invalid Supplier", "paid": False,
            "items": [{
                "inventory_item_id": item_b["id"],
                "unit_conversion_id": conversion_a.json()["id"],
                "batch_number": "WRONG-ITEM",
                "expiry_date": "2027-12-31",
                "quantity": "1.000", "unit_cost": "10.00",
            }],
        },
    )
    assert wrong_item.status_code == 422

    fractional = client.post(
        f"/api/inventory/items/{item_b['id']}/unit-conversions",
        headers=admin_headers,
        json={"unit_label": "Fraction Box", "base_units_per_package": "1.333333"},
    )
    assert fractional.status_code == 200, fractional.text
    unrepresentable = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Invalid Supplier", "paid": False,
            "items": [{
                "inventory_item_id": item_b["id"],
                "unit_conversion_id": fractional.json()["id"],
                "batch_number": "ROUNDING-REJECT",
                "expiry_date": "2027-12-31",
                "quantity": "1.000", "unit_cost": "1.00",
            }],
        },
    )
    assert unrepresentable.status_code == 422
    assert "convert exactly" in unrepresentable.json()["detail"]

    zero_factor = client.post(
        f"/api/inventory/items/{item_b['id']}/unit-conversions",
        headers=admin_headers,
        json={"unit_label": "Zero", "base_units_per_package": "0"},
    )
    assert zero_factor.status_code == 422

    denied_list = client.get(
        f"/api/inventory/items/{item_a['id']}/unit-conversions",
        headers=staff_headers,
    )
    assert denied_list.status_code == 403
    denied_create = client.post(
        f"/api/inventory/items/{item_a['id']}/unit-conversions",
        headers=staff_headers,
        json={"unit_label": "Unauthorized", "base_units_per_package": "2.000000"},
    )
    assert denied_create.status_code == 403



def test_package_price_snapshot_prevents_supplier_credit_rounding_drift(client, admin_headers):
    item = _create_inventory_item(client, admin_headers, sku="PKG-ROUND", name="Rounding Snapshot Drug")
    conversion = client.post(
        f"/api/inventory/items/{item['id']}/unit-conversions",
        headers=admin_headers,
        json={"unit_label": "Box of 3", "base_units_per_package": "3.000000"},
    )
    assert conversion.status_code == 200, conversion.text

    receipt = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Rounding Supplier",
            "paid": False,
            "items": [{
                "inventory_item_id": item["id"],
                "unit_conversion_id": conversion.json()["id"],
                "batch_number": "ROUND-BOX-3",
                "expiry_date": "2027-12-31",
                "quantity": "2.000",
                "unit_cost": "100.00",
            }],
        },
    )
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["batches"][0]["quantity"] == "6.000"

    batch = client.get(
        f"/api/inventory/batches?item_id={item['id']}&include_depleted=true",
        headers=admin_headers,
    ).json()[0]
    assert batch["unit_cost"] == "33.33333333"

    partial_credits = []
    for index in range(6):
        returned = client.post(
            "/api/inventory/supplier-returns",
            headers=admin_headers,
            json={
                "supplier": "Rounding Supplier",
                "reason": f"Return base unit {index + 1} from package-priced stock",
                "lines": [{"batch_id": batch["id"], "quantity": "1.000"}],
            },
        )
        assert returned.status_code == 200, returned.text
        partial_credits.append(Decimal(returned.json()["total_credit"]))
        assert Decimal(returned.json()["lines"][0]["credit_total"]) == Decimal(returned.json()["total_credit"])

    # Returning all six base units in six separate transactions must still
    # reconcile exactly to the original two package purchases (200.00 EGP).
    assert sum(partial_credits, Decimal("0.00")) == Decimal("200.00")
    assert partial_credits == [
        Decimal("33.33"), Decimal("33.34"), Decimal("33.33"),
        Decimal("33.33"), Decimal("33.34"), Decimal("33.33"),
    ]



def test_package_unit_definition_is_immutable_except_deactivation(client, admin_headers):
    item = _create_inventory_item(client, admin_headers, sku="PKG-IMMUTABLE", name="Immutable Package Unit")
    created = client.post(
        f"/api/inventory/items/{item['id']}/unit-conversions",
        headers=admin_headers,
        json={"unit_label": "Box", "base_units_per_package": "10.000000"},
    )
    assert created.status_code == 200, created.text
    conversion_id = created.json()["id"]

    with app.state.test_session_factory() as db:
        with pytest.raises(IntegrityError, match="immutable"):
            with db.begin_nested():
                db.execute(
                    update(InventoryUnitConversion)
                    .where(InventoryUnitConversion.id == conversion_id)
                    .values(base_units_per_package=Decimal("12.000000"))
                )

    deactivated = client.post(
        f"/api/inventory/unit-conversions/{conversion_id}/deactivate",
        headers=admin_headers,
    )
    assert deactivated.status_code == 200, deactivated.text
    assert deactivated.json()["is_active"] is False

    with app.state.test_session_factory() as db:
        with pytest.raises(IntegrityError, match="immutable"):
            with db.begin_nested():
                db.execute(
                    update(InventoryUnitConversion)
                    .where(InventoryUnitConversion.id == conversion_id)
                    .values(is_active=True)
                )
        with pytest.raises(IntegrityError, match="cannot be deleted"):
            with db.begin_nested():
                db.execute(
                    delete(InventoryUnitConversion)
                    .where(InventoryUnitConversion.id == conversion_id)
                )

    history = client.get(
        f"/api/inventory/items/{item['id']}/unit-conversions?include_inactive=true",
        headers=admin_headers,
    )
    assert history.status_code == 200, history.text
    assert len(history.json()) == 1
    assert history.json()[0]["unit_label"] == "Box"
    assert history.json()[0]["base_units_per_package"] == "10.000000"
    assert history.json()[0]["is_active"] is False



def test_invoice_inventory_posting_is_fefo_atomic_and_idempotent(client, admin_headers):
    item = _create_inventory_item(
        client, admin_headers, sku="INV-STOCK-001", name="Invoice Stock Capsule"
    )
    receipt = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Invoice Stock Supplier",
            "paid": False,
            "items": [
                {"inventory_item_id": item["id"], "batch_number": "INV-LATE", "expiry_date": "2027-06-30", "quantity": "5.000", "unit_cost": "2.00"},
                {"inventory_item_id": item["id"], "batch_number": "INV-EARLY", "expiry_date": "2027-02-28", "quantity": "2.000", "unit_cost": "2.50"},
            ],
        },
    )
    assert receipt.status_code == 200, receipt.text
    _, visit = _create_inventory_test_visit(client, admin_headers)

    body = {
        "visit_id": visit["id"],
        "items": [{
            "description": item["name"],
            "quantity": "4.000",
            "unit_price": "4.00",
            "inventory_item_id": item["id"],
        }],
        "discount": "0",
        "idempotency_key": "invoice-stock-idempotency-001",
    }
    first = client.post("/api/finance/invoices", headers=admin_headers, json=body)
    assert first.status_code == 200, first.text
    result = first.json()
    assert result["duplicate_request"] is False
    assert len(result["stock_allocations"]) == 1
    assert [row["batch_number"] for row in result["stock_allocations"][0]["allocations"]] == ["INV-EARLY", "INV-LATE"]
    assert [row["quantity"] for row in result["stock_allocations"][0]["allocations"]] == ["2.000", "2.000"]

    # Replaying the same client request must return the same invoice without
    # posting a second set of stock movements.
    replay = client.post("/api/finance/invoices", headers=admin_headers, json=body)
    assert replay.status_code == 200, replay.text
    assert replay.json()["id"] == result["id"]
    assert replay.json()["duplicate_request"] is True

    changed_body = {**body, "items": [{**body["items"][0], "quantity": "3.000"}]}
    conflict = client.post("/api/finance/invoices", headers=admin_headers, json=changed_body)
    assert conflict.status_code == 409

    batches = client.get(
        f"/api/inventory/batches?item_id={item['id']}&include_depleted=true",
        headers=admin_headers,
    ).json()
    remaining = {row["batch_number"]: row["remaining_quantity"] for row in batches}
    assert remaining == {"INV-EARLY": "0.000", "INV-LATE": "3.000"}

    movements = client.get(
        f"/api/inventory/movements?item_id={item['id']}", headers=admin_headers
    ).json()
    invoice_out = [row for row in movements if row["source_type"] == "invoice" and row["direction"] == "out"]
    assert len(invoice_out) == 2
    assert sum(Decimal(row["quantity"]) for row in invoice_out) == Decimal("4.000")

    detail = client.get(f"/api/finance/invoices/{result['id']}", headers=admin_headers)
    assert detail.status_code == 200, detail.text
    line = detail.json()["items"][0]
    assert line["inventory_item_id"] == item["id"]
    assert line["inventory_name"] == item["name"]
    assert line["inventory_unit_label"] == item["stock_unit"]
    assert sum(Decimal(row["quantity"]) for row in line["stock_allocations"]) == Decimal("4.000")
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True


def test_invoice_stock_shortage_does_not_create_invoice_or_partial_movements(client, admin_headers):
    item = _create_inventory_item(
        client, admin_headers, sku="INV-STOCK-002", name="Invoice Stock Shortage"
    )
    receipt = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Shortage Supplier", "paid": False,
            "items": [{
                "inventory_item_id": item["id"], "batch_number": "ONLY-ONE",
                "expiry_date": "2027-12-31", "quantity": "1.000", "unit_cost": "2.00",
            }],
        },
    )
    assert receipt.status_code == 200, receipt.text
    _, visit = _create_inventory_test_visit(client, admin_headers)
    failed = client.post(
        "/api/finance/invoices",
        headers=admin_headers,
        json={
            "visit_id": visit["id"],
            "items": [{
                "description": item["name"], "quantity": "2.000",
                "unit_price": "5.00", "inventory_item_id": item["id"],
            }],
            "idempotency_key": "invoice-stock-shortage-001",
        },
    )
    assert failed.status_code == 409, failed.text
    assert client.get("/api/finance/invoices", headers=admin_headers).json() == []
    batches = client.get(
        f"/api/inventory/batches?item_id={item['id']}&include_depleted=true",
        headers=admin_headers,
    ).json()
    assert batches[0]["remaining_quantity"] == "1.000"
    movements = client.get(
        f"/api/inventory/movements?item_id={item['id']}", headers=admin_headers
    ).json()
    assert not any(row["source_type"] == "invoice" for row in movements)



def test_invoice_inventory_posting_uses_selected_package_conversion(client, admin_headers):
    item = _create_inventory_item(
        client, admin_headers, sku="INV-PACK-001", name="Invoice Package Antibiotic"
    )
    conversion_response = client.post(
        f"/api/inventory/items/{item['id']}/unit-conversions",
        headers=admin_headers,
        json={"unit_label": "علبة", "base_units_per_package": "5.000000"},
    )
    assert conversion_response.status_code == 200, conversion_response.text
    conversion = conversion_response.json()

    receipt = client.post(
        "/api/inventory/receipts",
        headers=admin_headers,
        json={
            "supplier": "Package invoice supplier",
            "paid": False,
            "items": [{
                "inventory_item_id": item["id"],
                "unit_conversion_id": conversion["id"],
                "batch_number": "PACKAGE-INVOICE-LOT",
                "expiry_date": "2027-12-31",
                "quantity": "2.000",
                "unit_cost": "10.00",
            }],
        },
    )
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["batches"][0]["quantity"] == "10.000"

    _, visit = _create_inventory_test_visit(client, admin_headers)
    invoice = client.post(
        "/api/finance/invoices",
        headers=admin_headers,
        json={
            "visit_id": visit["id"],
            "items": [{
                "description": "Invoice Package Antibiotic (علبة)",
                "quantity": "2.000",
                "unit_price": "45.00",
                "inventory_item_id": item["id"],
                "unit_conversion_id": conversion["id"],
            }],
            "discount": "0",
            "idempotency_key": "invoice-package-conversion-001",
        },
    )
    assert invoice.status_code == 200, invoice.text
    allocation = invoice.json()["stock_allocations"][0]
    assert allocation["sale_unit"] == "علبة"
    assert allocation["sale_quantity"] == "2.000"
    assert allocation["base_quantity"] == "10.000"
    assert allocation["stock_unit"] == item["stock_unit"]
    assert sum(Decimal(row["quantity"]) for row in allocation["allocations"]) == Decimal("10.000")

    batches = client.get(
        f"/api/inventory/batches?item_id={item['id']}&include_depleted=true",
        headers=admin_headers,
    ).json()
    assert batches[0]["remaining_quantity"] == "0.000"

    detail = client.get(f"/api/finance/invoices/{invoice.json()['id']}", headers=admin_headers)
    assert detail.status_code == 200, detail.text
    line = detail.json()["items"][0]
    assert line["inventory_item_id"] == item["id"]
    assert line["inventory_unit_label"] == "علبة"
    assert Decimal(line["base_units_per_sale_unit"]) == Decimal("5.000000")
    assert sum(Decimal(row["quantity"]) for row in line["stock_allocations"]) == Decimal("10.000")
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True


def test_sync_peer_token_rotation_and_deactivation_revoke_previous_credentials(
    client, admin_headers, staff_headers
):
    peer_uid = str(uuid.uuid4())
    created = client.post(
        "/api/sync/peers",
        headers=admin_headers,
        json={"peer_node_uid": peer_uid, "display_name": "Token lifecycle peer"},
    )
    assert created.status_code == 200, created.text
    original_token = created.json()["token"]
    peer_headers = {
        "Authorization": f"Bearer {original_token}",
        "X-VetMed-Sync-Node": peer_uid,
    }
    assert client.get("/api/sync/v1/outbox", headers=peer_headers).status_code == 200

    denied_rotation = client.post(
        f"/api/sync/peers/{peer_uid}/rotate-token",
        headers=staff_headers,
    )
    assert denied_rotation.status_code == 403

    rotated = client.post(
        f"/api/sync/peers/{peer_uid}/rotate-token",
        headers=admin_headers,
    )
    assert rotated.status_code == 200, rotated.text
    new_token = rotated.json()["token"]
    assert new_token != original_token
    assert rotated.json()["token_display"] == "shown_once"
    assert client.get("/api/sync/v1/outbox", headers=peer_headers).status_code == 401

    new_peer_headers = {
        "Authorization": f"Bearer {new_token}",
        "X-VetMed-Sync-Node": peer_uid,
    }
    assert client.get("/api/sync/v1/outbox", headers=new_peer_headers).status_code == 200

    denied_deactivation = client.delete(
        f"/api/sync/peers/{peer_uid}",
        headers=staff_headers,
    )
    assert denied_deactivation.status_code == 403

    deactivated = client.delete(
        f"/api/sync/peers/{peer_uid}",
        headers=admin_headers,
    )
    assert deactivated.status_code == 200, deactivated.text
    assert client.get("/api/sync/v1/outbox", headers=new_peer_headers).status_code == 401
    peers = client.get("/api/sync/peers", headers=admin_headers)
    assert peers.status_code == 200, peers.text
    assert peers.json()["peers"][0]["is_active"] is False


def test_sync_status_reports_outbox_and_staged_inbox_without_claiming_active_sync(client, admin_headers):
    initial = client.get("/api/sync/status", headers=admin_headers)
    assert initial.status_code == 200, initial.text
    assert initial.json()["transport_mode"] == "staging_only"
    assert initial.json()["outbox_pending"] == 0
    local_uid = initial.json()["node_uid"]

    peer_uid = str(uuid.uuid4())
    created = client.post(
        "/api/sync/peers",
        headers=admin_headers,
        json={"peer_node_uid": peer_uid, "display_name": "Status peer"},
    )
    assert created.status_code == 200, created.text
    peer_token = created.json()["token"]

    with app.state.test_session_factory() as db:
        db.add(Owner(
            owner_code="OWN-SYNC-STATUS-001",
            full_name="Outbox Status Owner",
            phone="+201000000019",
        ))
        db.commit()

    staged_event = {
        "source_event_id": 1,
        "event_uid": str(uuid.uuid4()),
        "source_node_uid": peer_uid,
        "entity_type": "owners",
        "sync_uid": str(uuid.uuid4()),
        "revision": 1,
        "operation": "delete",
        "payload": {"source_local_id": 7},
        "occurred_at": datetime.now(timezone.utc).isoformat(),
    }
    received = client.post(
        "/api/sync/v1/inbox",
        headers={
            "Authorization": f"Bearer {peer_token}",
            "X-VetMed-Sync-Node": peer_uid,
        },
        json={"events": [staged_event]},
    )
    assert received.status_code == 200, received.text

    status_response = client.get("/api/sync/status", headers=admin_headers)
    assert status_response.status_code == 200, status_response.text
    data = status_response.json()
    assert data["node_uid"] == local_uid
    assert data["peer_count"] == 1
    assert data["active_peer_count"] == 1
    assert data["outbox_pending"] >= 1
    assert data["inbox_counts"]["received"] == 1
    assert data["transport_mode"] == "staging_only"


def test_sync_peer_pairing_outbox_ack_and_idempotent_inbox(client, admin_headers):
    peer_uid = str(uuid.uuid4())
    created = client.post(
        "/api/sync/peers",
        headers=admin_headers,
        json={
            "peer_node_uid": peer_uid,
            "display_name": "Cloud node",
            "allow_push": True,
            "allow_pull": True,
        },
    )
    assert created.status_code == 200, created.text
    token = created.json()["token"]
    assert len(token) >= 48
    assert "token_hash" not in created.text

    peers = client.get("/api/sync/peers", headers=admin_headers)
    assert peers.status_code == 200, peers.text
    local_uid = peers.json()["node_uid"]
    assert local_uid != peer_uid
    assert peers.json()["peers"][0]["peer_node_uid"] == peer_uid
    assert "token_hash" not in peers.text
    assert token not in peers.text

    with app.state.test_session_factory() as db:
        owner = Owner(
            owner_code="OWN-SYNC-API-001",
            full_name="Sync API Owner",
            phone="+201000000007",
        )
        db.add(owner)
        db.commit()

    peer_headers = {
        "Authorization": f"Bearer {token}",
        "X-VetMed-Sync-Node": peer_uid,
    }
    exported = client.get("/api/sync/v1/outbox", headers=peer_headers)
    assert exported.status_code == 200, exported.text
    assert exported.json()["source_node_uid"] == local_uid
    events = exported.json()["events"]
    assert any(
        row["entity_type"] == "owners"
        and row["payload"]["fields"]["owner_code"] == "OWN-SYNC-API-001"
        for row in events
    )
    last_source_id = events[-1]["source_event_id"]

    ack = client.post(
        "/api/sync/v1/ack",
        headers=peer_headers,
        json={"last_event_id": last_source_id},
    )
    assert ack.status_code == 200, ack.text
    empty = client.get("/api/sync/v1/outbox", headers=peer_headers)
    assert empty.status_code == 200
    assert empty.json()["events"] == []

    inbound = {
        "source_event_id": 1,
        "event_uid": str(uuid.uuid4()),
        "source_node_uid": peer_uid,
        "entity_type": "owners",
        "sync_uid": str(uuid.uuid4()),
        "revision": 1,
        "operation": "upsert",
        "payload": {
            "source_local_id": 91,
            "fields": {
                "owner_code": "OWN-REMOTE-001",
                "full_name": "Remote Owner",
                "phone": "+201000000008",
                "email": None,
                "address": None,
                "notes": None,
                "archived": False,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        },
        "occurred_at": datetime.now(timezone.utc).isoformat(),
    }
    received = client.post(
        "/api/sync/v1/inbox",
        headers=peer_headers,
        json={"events": [inbound]},
    )
    assert received.status_code == 200, received.text
    assert received.json()["accepted"] == 1
    assert received.json()["status"] == "staged_not_applied"

    duplicate = client.post(
        "/api/sync/v1/inbox",
        headers=peer_headers,
        json={"events": [inbound]},
    )
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["accepted"] == 0
    assert duplicate.json()["duplicates"] == 1

    tampered = dict(inbound)
    tampered["payload"] = {
        **inbound["payload"],
        "fields": {**inbound["payload"]["fields"], "full_name": "Changed after acceptance"},
    }
    rejected = client.post(
        "/api/sync/v1/inbox",
        headers=peer_headers,
        json={"events": [tampered]},
    )
    assert rejected.status_code == 409

    with app.state.test_session_factory() as db:
        row = db.query(SyncInbox).filter_by(
            source_node_uid=peer_uid,
            event_uid=inbound["event_uid"],
        ).one()
        assert row.status == "received"
        assert row.payload["sync_uid"] == inbound["sync_uid"]
        cursor = db.query(SyncCursor).filter_by(
            peer_node_uid=peer_uid,
            direction="pull",
        ).one()
        assert cursor.last_event_id == 1


def test_sync_transport_rejects_wrong_peer_identity_and_future_ack(client, admin_headers):
    peer_uid = str(uuid.uuid4())
    created = client.post(
        "/api/sync/peers",
        headers=admin_headers,
        json={"peer_node_uid": peer_uid, "display_name": "Trusted peer"},
    )
    assert created.status_code == 200
    token = created.json()["token"]

    wrong_identity = client.get(
        "/api/sync/v1/outbox",
        headers={
            "Authorization": f"Bearer {token}",
            "X-VetMed-Sync-Node": str(uuid.uuid4()),
        },
    )
    assert wrong_identity.status_code == 401

    future_ack = client.post(
        "/api/sync/v1/ack",
        headers={
            "Authorization": f"Bearer {token}",
            "X-VetMed-Sync-Node": peer_uid,
        },
        json={"last_event_id": 999999},
    )
    assert future_ack.status_code == 409


def test_sync_inbox_accepts_sparse_source_ids_from_rolled_back_outbox_sequences(
    client, admin_headers
):
    peer_uid = str(uuid.uuid4())
    created = client.post(
        "/api/sync/peers",
        headers=admin_headers,
        json={"peer_node_uid": peer_uid, "display_name": "Sparse sequence peer"},
    )
    assert created.status_code == 200
    token = created.json()["token"]
    event_payload = {
        "source_event_id": 2,
        "event_uid": str(uuid.uuid4()),
        "source_node_uid": peer_uid,
        "entity_type": "owners",
        "sync_uid": str(uuid.uuid4()),
        "revision": 1,
        "operation": "delete",
        "payload": {"source_local_id": 22},
        "occurred_at": datetime.now(timezone.utc).isoformat(),
    }
    response = client.post(
        "/api/sync/v1/inbox",
        headers={
            "Authorization": f"Bearer {token}",
            "X-VetMed-Sync-Node": peer_uid,
        },
        json={"events": [event_payload]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["accepted"] == 1
    with app.state.test_session_factory() as db:
        cursor = db.query(SyncCursor).filter_by(
            peer_node_uid=peer_uid, direction="pull"
        ).one()
        assert cursor.last_event_id == 2
        assert db.query(SyncInbox).filter_by(source_node_uid=peer_uid).count() == 1


def test_sync_ack_cannot_skip_outbox_events_that_were_never_offered(
    client, admin_headers
):
    peer_uid = str(uuid.uuid4())
    created = client.post(
        "/api/sync/peers",
        headers=admin_headers,
        json={"peer_node_uid": peer_uid, "display_name": "Ack peer"},
    )
    assert created.status_code == 200
    token = created.json()["token"]

    with app.state.test_session_factory() as db:
        db.add(Owner(
            owner_code="OWN-SYNC-UNOFFered-001",
            full_name="Not Yet Offered",
            phone="+201000000009",
        ))
        db.commit()
        event_id = db.query(SyncOutbox).order_by(SyncOutbox.id.desc()).first().id

    response = client.post(
        "/api/sync/v1/ack",
        headers={
            "Authorization": f"Bearer {token}",
            "X-VetMed-Sync-Node": peer_uid,
        },
        json={"last_event_id": event_id},
    )
    assert response.status_code == 409


def test_sync_ack_delivery_state_waits_for_every_active_pull_peer_and_replays_history(client, admin_headers):
    def register_peer(display_name):
        peer_uid = str(uuid.uuid4())
        response = client.post(
            "/api/sync/peers",
            headers=admin_headers,
            json={"peer_node_uid": peer_uid, "display_name": display_name, "allow_pull": True},
        )
        assert response.status_code == 200, response.text
        return peer_uid, {
            "Authorization": f"Bearer {response.json()['token']}",
            "X-VetMed-Sync-Node": peer_uid,
        }

    first_uid, first_headers = register_peer("First delivery peer")
    with app.state.test_session_factory() as db:
        owner = Owner(
            owner_code="OWN-SYNC-DELIVERY-001",
            full_name="Delivery Marker Owner",
            phone="+201000000029",
        )
        db.add(owner)
        db.commit()
        db.delete(owner)
        db.commit()

        tombstone = db.scalar(select(SyncTombstone).where(SyncTombstone.entity_type == "owners"))
        assert tombstone is not None
        assert tombstone.acknowledged_at is None

    first_export = client.get("/api/sync/v1/outbox", headers=first_headers)
    assert first_export.status_code == 200, first_export.text
    first_events = first_export.json()["events"]
    assert [event["operation"] for event in first_events] == ["upsert", "delete"]
    first_ack = client.post(
        "/api/sync/v1/ack",
        headers=first_headers,
        json={"last_event_id": first_events[-1]["source_event_id"]},
    )
    assert first_ack.status_code == 200, first_ack.text

    status_after_first_ack = client.get("/api/sync/status", headers=admin_headers).json()
    assert status_after_first_ack["outbox_pending"] == 0
    assert status_after_first_ack["outbox_published"] == 2
    with app.state.test_session_factory() as db:
        tombstone = db.scalar(select(SyncTombstone).where(SyncTombstone.entity_type == "owners"))
        assert tombstone.acknowledged_at is not None

    # A newly registered peer starts at zero, so old events and tombstones must
    # become pending again until that peer has received the complete history.
    second_uid, second_headers = register_peer("Second delivery peer")
    assert second_uid != first_uid
    status_after_second_peer = client.get("/api/sync/status", headers=admin_headers).json()
    assert status_after_second_peer["outbox_pending"] == 2
    assert status_after_second_peer["outbox_published"] == 0
    with app.state.test_session_factory() as db:
        tombstone = db.scalar(select(SyncTombstone).where(SyncTombstone.entity_type == "owners"))
        assert tombstone.acknowledged_at is None

    second_export = client.get("/api/sync/v1/outbox", headers=second_headers)
    assert second_export.status_code == 200, second_export.text
    second_events = second_export.json()["events"]
    assert [event["event_uid"] for event in second_events] == [
        event["event_uid"] for event in first_events
    ]
    second_ack = client.post(
        "/api/sync/v1/ack",
        headers=second_headers,
        json={"last_event_id": second_events[-1]["source_event_id"]},
    )
    assert second_ack.status_code == 200, second_ack.text

    final_status = client.get("/api/sync/status", headers=admin_headers).json()
    assert final_status["outbox_pending"] == 0
    assert final_status["outbox_published"] == 2
    with app.state.test_session_factory() as db:
        outbox_rows = db.scalars(select(SyncOutbox).order_by(SyncOutbox.id)).all()
        tombstone = db.scalar(select(SyncTombstone).where(SyncTombstone.entity_type == "owners"))
        assert len(outbox_rows) == 2
        assert all(row.published_at is not None for row in outbox_rows)
        assert tombstone.acknowledged_at is not None


def test_reactivating_a_pull_peer_resets_delivery_markers_for_full_replay(client, admin_headers):
    peer_uid = str(uuid.uuid4())
    created = client.post(
        "/api/sync/peers",
        headers=admin_headers,
        json={"peer_node_uid": peer_uid, "display_name": "Reactivation peer", "allow_pull": True},
    )
    assert created.status_code == 200, created.text
    peer_headers = {
        "Authorization": f"Bearer {created.json()['token']}",
        "X-VetMed-Sync-Node": peer_uid,
    }

    with app.state.test_session_factory() as db:
        db.add(Owner(
            owner_code="OWN-SYNC-REACTIVATE-001",
            full_name="Reactivation Owner",
            phone="+201000000030",
        ))
        db.commit()

    exported = client.get("/api/sync/v1/outbox", headers=peer_headers)
    assert exported.status_code == 200, exported.text
    event_id = exported.json()["events"][-1]["source_event_id"]
    ack = client.post("/api/sync/v1/ack", headers=peer_headers, json={"last_event_id": event_id})
    assert ack.status_code == 200, ack.text
    assert client.get("/api/sync/status", headers=admin_headers).json()["outbox_pending"] == 0

    deactivated = client.delete(f"/api/sync/peers/{peer_uid}", headers=admin_headers)
    assert deactivated.status_code == 200, deactivated.text
    rotated = client.post(f"/api/sync/peers/{peer_uid}/rotate-token", headers=admin_headers)
    assert rotated.status_code == 200, rotated.text
    reactivated_headers = {
        "Authorization": f"Bearer {rotated.json()['token']}",
        "X-VetMed-Sync-Node": peer_uid,
    }
    status = client.get("/api/sync/status", headers=admin_headers).json()
    assert status["outbox_pending"] == 1
    assert status["outbox_published"] == 0
    replay = client.get("/api/sync/v1/outbox", headers=reactivated_headers)
    assert replay.status_code == 200, replay.text
    assert len(replay.json()["events"]) == 1

