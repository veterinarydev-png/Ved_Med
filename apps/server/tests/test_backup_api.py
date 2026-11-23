from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from app import main


def _seed_sqlite(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS recovery_probe (value TEXT NOT NULL)")
        connection.execute("DELETE FROM recovery_probe")
        connection.execute("INSERT INTO recovery_probe(value) VALUES (?)", (value,))


def test_backup_api_create_list_verify_and_audit(client, admin_headers, monkeypatch, tmp_path):
    backup_dir = tmp_path / "external-backup"
    backup_dir.mkdir()
    data_dir = tmp_path / "clinic-data"
    (data_dir / "uploads").mkdir(parents=True)
    (data_dir / "uploads" / "record.txt").write_text("attachment snapshot", encoding="utf-8")
    database_file = tmp_path / "clinic.sqlite"
    _seed_sqlite(database_file, "before")

    monkeypatch.setattr(main, "BACKUP_DIR", backup_dir)
    monkeypatch.setattr(main, "BACKUP_DIR_CONFIGURED", True)
    monkeypatch.setattr(main, "DATABASE_URL", f"sqlite:///{database_file.as_posix()}")
    monkeypatch.setattr(main, "DATA_DIR", data_dir)

    created = client.post(
        "/api/backups",
        headers=admin_headers,
        json={"passphrase": "ClinicBackupPassphrase-2026"},
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["filename"].endswith(".vmbak")
    assert body["size_bytes"] > 100
    assert len(body["sha256"]) == 64
    assert (backup_dir / body["filename"]).is_file()

    listed = client.get("/api/backups", headers=admin_headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()["configured"] is True
    assert listed.json()["directory_available"] is True
    assert listed.json()["directory_writable"] is True
    assert [item["filename"] for item in listed.json()["items"]] == [body["filename"]]

    verified = client.post(
        f"/api/backups/{body['filename']}/verify",
        headers=admin_headers,
        json={"passphrase": "ClinicBackupPassphrase-2026"},
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["valid"] is True
    assert verified.json()["database_engine"] == "sqlite-development-only"
    assert verified.json()["file_count"] >= 3
    assert verified.json()["sha256"] == body["sha256"]
    assert client.get("/api/audit/verify", headers=admin_headers).json()["valid"] is True

    events = client.get("/api/audit/events?limit=100", headers=admin_headers).json()
    assert any(row["action"] == "BACKUP_CREATE" and row["entity_id"] == body["filename"] for row in events)
    assert any(row["action"] == "BACKUP_VERIFY" and row["entity_id"] == body["filename"] for row in events)


def test_backup_api_rejects_wrong_passphrase_and_path_traversal(client, admin_headers, monkeypatch, tmp_path):
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    data_dir = tmp_path / "data"
    (data_dir / "uploads").mkdir(parents=True)
    database_file = tmp_path / "clinic.sqlite"
    _seed_sqlite(database_file, "test")

    monkeypatch.setattr(main, "BACKUP_DIR", backup_dir)
    monkeypatch.setattr(main, "BACKUP_DIR_CONFIGURED", True)
    monkeypatch.setattr(main, "DATABASE_URL", f"sqlite:///{database_file.as_posix()}")
    monkeypatch.setattr(main, "DATA_DIR", data_dir)

    created = client.post("/api/backups", headers=admin_headers, json={"passphrase": "CorrectBackupPassphrase"})
    assert created.status_code == 200, created.text
    filename = created.json()["filename"]

    wrong = client.post(
        f"/api/backups/{filename}/verify",
        headers=admin_headers,
        json={"passphrase": "IncorrectBackupPassphrase"},
    )
    assert wrong.status_code == 422
    traversal = client.post(
        "/api/backups/..%2Foutside.vmbak/verify",
        headers=admin_headers,
        json={"passphrase": "CorrectBackupPassphrase"},
    )
    assert traversal.status_code in {404, 422}


def test_backup_api_requires_permissions(client, staff_headers, admin_headers):
    assert "backups.view" in main.PERMISSION_KEYS
    assert "backups.create" in main.PERMISSION_KEYS
    assert "backups.verify" in main.PERMISSION_KEYS
    assert client.get("/api/backups", headers=staff_headers).status_code == 403
    denied = client.post("/api/backups", headers=staff_headers, json={"passphrase": "AValidBackupPassphrase"})
    assert denied.status_code == 403


def test_production_backup_must_use_a_separate_filesystem(client, admin_headers, monkeypatch, tmp_path):
    backup_dir = tmp_path / "backup-on-same-volume"
    backup_dir.mkdir()
    data_dir = tmp_path / "clinic-data"
    (data_dir / "uploads").mkdir(parents=True)
    database_file = tmp_path / "clinic.sqlite"
    _seed_sqlite(database_file, "test")

    monkeypatch.setattr(main, "BACKUP_DIR", backup_dir)
    monkeypatch.setattr(main, "BACKUP_DIR_CONFIGURED", True)
    monkeypatch.setattr(main, "DATABASE_URL", f"sqlite:///{database_file.as_posix()}")
    monkeypatch.setattr(main, "DATA_DIR", data_dir)
    monkeypatch.setattr(main, "APP_ENV", "production")

    listed = client.get("/api/backups", headers=admin_headers)
    assert listed.status_code == 200
    assert listed.json()["directory_available"] is False

    created = client.post("/api/backups", headers=admin_headers, json={"passphrase": "AValidBackupPassphrase"})
    assert created.status_code == 503
    assert list(backup_dir.iterdir()) == []


def test_existing_backup_can_be_verified_from_read_only_destination(client, admin_headers, monkeypatch, tmp_path):
    backup_dir = tmp_path / "read-only-backups"
    backup_dir.mkdir()
    data_dir = tmp_path / "clinic-data"
    (data_dir / "uploads").mkdir(parents=True)
    database_file = tmp_path / "clinic.sqlite"
    _seed_sqlite(database_file, "read-only-check")
    passphrase = "ReadOnlyBackupPassphrase"

    backup = main.create_encrypted_backup(
        backup_dir,
        f"sqlite:///{database_file.as_posix()}",
        data_dir,
        passphrase,
    )
    monkeypatch.setattr(main, "BACKUP_DIR", backup_dir)
    monkeypatch.setattr(main, "BACKUP_DIR_CONFIGURED", True)
    monkeypatch.setattr(main, "DATABASE_URL", f"sqlite:///{database_file.as_posix()}")
    monkeypatch.setattr(main, "DATA_DIR", data_dir)

    real_access = os.access

    def read_only_access(path, mode):
        if Path(path) == backup_dir:
            if mode & os.W_OK:
                return False
            if mode & os.R_OK:
                return True
        return real_access(path, mode)

    monkeypatch.setattr(main.os, "access", read_only_access)

    listed = client.get("/api/backups", headers=admin_headers)
    assert listed.status_code == 200
    assert listed.json()["directory_available"] is True
    assert listed.json()["directory_writable"] is False
    assert listed.json()["items"][0]["filename"] == backup.name

    verified = client.post(
        f"/api/backups/{backup.name}/verify",
        headers=admin_headers,
        json={"passphrase": passphrase},
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["valid"] is True

    create = client.post("/api/backups", headers=admin_headers, json={"passphrase": passphrase})
    assert create.status_code == 503


def test_backup_api_fails_closed_when_external_destination_is_not_configured(client, admin_headers, monkeypatch, tmp_path):
    missing_dir = tmp_path / "must-not-be-created"
    monkeypatch.setattr(main, "BACKUP_DIR", missing_dir)
    monkeypatch.setattr(main, "BACKUP_DIR_CONFIGURED", False)
    response = client.post("/api/backups", headers=admin_headers, json={"passphrase": "AValidBackupPassphrase"})
    assert response.status_code == 503
    assert not missing_dir.exists()
