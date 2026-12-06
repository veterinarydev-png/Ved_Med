from __future__ import annotations

import io
import json
import sqlite3
import tarfile
import tempfile
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag

import app.backup_tool as backup_tool
from app.backup_tool import _atomic_restore_copy, _extract_verified_tar, create_backup, decrypt_backup, inspect_backup_payload, restore_backup


PASSPHRASE = "VetMed-Backup-Restore-Test-2026"


def _set_value(database: Path, value: str) -> None:
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS recovery_probe (value TEXT NOT NULL)")
        connection.execute("DELETE FROM recovery_probe")
        connection.execute("INSERT INTO recovery_probe(value) VALUES (?)", (value,))


def _read_value(database: Path) -> str:
    with sqlite3.connect(database) as connection:
        return connection.execute("SELECT value FROM recovery_probe").fetchone()[0]


def test_encrypted_backup_verifies_and_rejects_wrong_passphrase(tmp_path):
    database = tmp_path / "clinic.sqlite"
    _set_value(database, "snapshot")
    data_dir = tmp_path / "data"
    (data_dir / "uploads").mkdir(parents=True)
    (data_dir / "uploads" / "patient.txt").write_text("patient attachment", encoding="utf-8")
    (data_dir / "uploads" / "manifest.json").write_text('{"attachment":"not the archive manifest"}', encoding="utf-8")
    destination = tmp_path / "backups"
    destination.mkdir()

    backup = create_backup(destination, f"sqlite:///{database.as_posix()}", data_dir, PASSPHRASE)
    with tempfile.TemporaryDirectory(prefix="vetmed-test-verify-") as temporary:
        manifest = decrypt_backup(backup, PASSPHRASE, Path(temporary))
        assert manifest["format"] == "VetMedBackup"
        assert manifest["version"] == 1
        assert any(item["path"] == "database.sqlite" for item in manifest["files"])
        assert any(item["path"] == "uploads/patient.txt" for item in manifest["files"])
        assert any(item["path"] == "uploads/manifest.json" for item in manifest["files"])
        assert (Path(temporary) / "payload" / "uploads" / "manifest.json").read_text(encoding="utf-8") == '{"attachment":"not the archive manifest"}'

    with tempfile.TemporaryDirectory(prefix="vetmed-test-wrong-") as temporary:
        with pytest.raises(InvalidTag):
            decrypt_backup(backup, "Wrong-Backup-Passphrase-2026", Path(temporary))


def test_backup_restore_preflight_validates_sqlite_dump_and_uploads(tmp_path, monkeypatch):
    database = tmp_path / "clinic.sqlite"
    _set_value(database, "preflight-snapshot")
    data_dir = tmp_path / "data"
    uploads = data_dir / "uploads"
    uploads.mkdir(parents=True)
    (uploads / "patient.txt").write_text("attachment", encoding="utf-8")
    backup = create_backup(tmp_path / "backups", f"sqlite:///{database.as_posix()}", data_dir, PASSPHRASE)

    monkeypatch.setattr(backup_tool, "DATABASE_URL", f"sqlite:///{database.as_posix()}")
    with tempfile.TemporaryDirectory(prefix="vetmed-preflight-") as temporary:
        manifest = decrypt_backup(backup, PASSPHRASE, Path(temporary))
        result = inspect_backup_payload(Path(temporary) / "payload", manifest)

    assert result["ready"] is True
    assert result["status"] == "preflight_passed"
    assert result["database_check"] == "sqlite_integrity_ok"
    assert result["storage_file_count"] == 1
    assert result["storage_size_bytes"] == len("attachment")


def test_backup_restore_preflight_blocks_postgresql_without_pg_restore(tmp_path, monkeypatch):
    monkeypatch.setattr(backup_tool, "DATABASE_URL", "postgresql+psycopg://vetmed:test@localhost/vetmed")
    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "database.dump").write_bytes(b"opaque-postgresql-dump")
    (payload / "backup-info.json").write_text(
        json.dumps({"database_file": "database.dump", "database_engine": "postgresql"}),
        encoding="utf-8",
    )
    (payload / "uploads").mkdir()
    manifest = {"files": []}
    for file in (payload / "database.dump", payload / "backup-info.json"):
        manifest["files"].append({
            "path": file.relative_to(payload).as_posix(),
            "size": file.stat().st_size,
            "sha256": backup_tool.sha256(file),
        })
    monkeypatch.setattr(backup_tool.shutil, "which", lambda name: None)

    result = inspect_backup_payload(payload, manifest)

    assert result["ready"] is False
    assert result["status"] == "pg_restore_unavailable"
    assert result["database_check"] == "pg_restore_unavailable"


def test_backup_restore_preflight_rejects_unreadable_postgresql_dump(tmp_path, monkeypatch):
    monkeypatch.setattr(backup_tool, "DATABASE_URL", "postgresql+psycopg://vetmed:test@localhost/vetmed")
    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "database.dump").write_bytes(b"invalid-postgresql-dump")
    (payload / "backup-info.json").write_text(
        json.dumps({"database_file": "database.dump", "database_engine": "postgresql"}),
        encoding="utf-8",
    )
    (payload / "uploads").mkdir()
    manifest = {"files": []}
    for file in (payload / "database.dump", payload / "backup-info.json"):
        manifest["files"].append({
            "path": file.relative_to(payload).as_posix(),
            "size": file.stat().st_size,
            "sha256": backup_tool.sha256(file),
        })
    monkeypatch.setattr(backup_tool.shutil, "which", lambda name: "/usr/bin/pg_restore")
    monkeypatch.setattr(
        backup_tool.subprocess, "run",
        lambda *args, **kwargs: backup_tool.subprocess.CompletedProcess(args[0], 1, stdout="", stderr="invalid dump"),
    )

    result = inspect_backup_payload(payload, manifest)

    assert result["ready"] is False
    assert result["status"] == "postgresql_dump_invalid"


def test_backup_restore_preflight_supports_supabase_storage_payload(tmp_path, monkeypatch):
    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "database-public.dump").write_bytes(b"postgresql-dump")
    (payload / "backup-info.json").write_text(
        json.dumps({
            "database_file": "database-public.dump",
            "database_engine": "postgresql",
            "storage_backend": "supabase",
        }),
        encoding="utf-8",
    )
    storage = payload / "supabase-storage" / "clinic-files"
    storage.mkdir(parents=True)
    (storage / "patient-attachment.bin").write_bytes(b"private storage content")
    manifest = {"files": []}
    for file in [payload / "database-public.dump", payload / "backup-info.json", storage / "patient-attachment.bin"]:
        manifest["files"].append({
            "path": file.relative_to(payload).as_posix(),
            "size": file.stat().st_size,
            "sha256": backup_tool.sha256(file),
        })
    monkeypatch.setattr(backup_tool, "DATABASE_URL", "postgresql+psycopg://vetmed:test@localhost/vetmed")
    monkeypatch.setattr(backup_tool.shutil, "which", lambda name: "/usr/bin/pg_restore")
    monkeypatch.setattr(
        backup_tool.subprocess, "run",
        lambda *args, **kwargs: backup_tool.subprocess.CompletedProcess(args[0], 0, stdout="TABLE public.owners", stderr=""),
    )

    result = inspect_backup_payload(payload, manifest)

    assert result["ready"] is True
    assert result["database_check"] == "postgresql_dump_readable"
    assert result["storage_file_count"] == 1
    assert result["storage_size_bytes"] == len(b"private storage content")



def test_sqlite_restore_recovers_database_and_uploads(tmp_path):
    database = tmp_path / "clinic.sqlite"
    _set_value(database, "before-restore")
    data_dir = tmp_path / "data"
    uploads = data_dir / "uploads"
    uploads.mkdir(parents=True)
    (uploads / "patient.txt").write_text("original attachment", encoding="utf-8")
    destination = tmp_path / "backups"
    destination.mkdir()

    backup = create_backup(destination, f"sqlite:///{database.as_posix()}", data_dir, PASSPHRASE)
    _set_value(database, "after-change")
    (uploads / "patient.txt").write_text("corrupted attachment", encoding="utf-8")
    (uploads / "new-file.txt").write_text("not in backup", encoding="utf-8")

    restore_backup(backup, f"sqlite:///{database.as_posix()}", data_dir, PASSPHRASE, confirm=True)

    assert _read_value(database) == "before-restore"
    assert (uploads / "patient.txt").read_text(encoding="utf-8") == "original attachment"
    assert not (uploads / "new-file.txt").exists()


def test_atomic_restore_copy_preserves_destination_when_source_is_missing(tmp_path):
    destination = tmp_path / "clinic.sqlite"
    destination.write_bytes(b"existing database bytes")
    with pytest.raises(FileNotFoundError):
        _atomic_restore_copy(tmp_path / "missing.sqlite", destination)
    assert destination.read_bytes() == b"existing database bytes"
    assert list(tmp_path.glob(".clinic.sqlite.*.restore.tmp")) == []


def test_sqlite_restore_refuses_busy_wal_without_touching_live_data(tmp_path):
    database = tmp_path / "clinic.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE recovery_probe (value TEXT NOT NULL)")
        connection.execute("INSERT INTO recovery_probe(value) VALUES ('before')")
    data_dir = tmp_path / "data"
    uploads = data_dir / "uploads"
    uploads.mkdir(parents=True)
    (uploads / "patient.txt").write_text("live attachment", encoding="utf-8")
    destination = tmp_path / "backups"
    destination.mkdir()
    backup = create_backup(destination, f"sqlite:///{database.as_posix()}", data_dir, PASSPHRASE)

    reader = sqlite3.connect(database)
    try:
        reader.execute("BEGIN")
        assert reader.execute("SELECT value FROM recovery_probe").fetchone()[0] == "before"
        with sqlite3.connect(database) as writer:
            writer.execute("UPDATE recovery_probe SET value='after'")
        with pytest.raises(RuntimeError, match="WAL checkpoint is busy"):
            restore_backup(backup, f"sqlite:///{database.as_posix()}", data_dir, PASSPHRASE, confirm=True)
        assert (uploads / "patient.txt").read_text(encoding="utf-8") == "live attachment"
    finally:
        reader.close()

    assert _read_value(database) == "after"


def test_failed_rollback_preserves_encrypted_recovery_snapshot(tmp_path, monkeypatch):
    database = tmp_path / "clinic.sqlite"
    _set_value(database, "before-restore")
    data_dir = tmp_path / "data"
    uploads = data_dir / "uploads"
    uploads.mkdir(parents=True)
    (uploads / "patient.txt").write_text("original attachment", encoding="utf-8")
    destination = tmp_path / "backups"
    destination.mkdir()
    backup = create_backup(destination, f"sqlite:///{database.as_posix()}", data_dir, PASSPHRASE)

    _set_value(database, "after-change")
    (uploads / "patient.txt").write_text("changed attachment", encoding="utf-8")

    def fail_atomic_copy(source: Path, target: Path) -> None:
        raise OSError("simulated database replacement and rollback failure")

    monkeypatch.setattr(backup_tool, "_atomic_restore_copy", fail_atomic_copy)
    with pytest.raises(RuntimeError, match="encrypted pre-restore recovery snapshot"):
        restore_backup(backup, f"sqlite:///{database.as_posix()}", data_dir, PASSPHRASE, confirm=True)

    recovery_files = [item for item in destination.glob("VetMed_*.vmbak") if item != backup]
    assert len(recovery_files) == 1
    recovery = recovery_files[0]
    with tempfile.TemporaryDirectory(prefix="vetmed-test-recovery-") as temporary:
        manifest = decrypt_backup(recovery, PASSPHRASE, Path(temporary))
        info = json.loads((Path(temporary) / "payload" / "backup-info.json").read_text(encoding="utf-8"))
        assert manifest["format"] == "VetMedBackup"
        assert info["purpose"] == "pre-restore-rollback"
        assert info["database_file"] == "database.sqlite"
        with sqlite3.connect(Path(temporary) / "payload" / info["database_file"]) as restored:
            assert restored.execute("SELECT value FROM recovery_probe").fetchone()[0] == "after-change"
        assert (Path(temporary) / "payload" / "uploads" / "patient.txt").read_text(encoding="utf-8") == "changed attachment"

    assert _read_value(database) == "after-change"


def test_restore_requires_explicit_destructive_confirmation(tmp_path):
    with pytest.raises(RuntimeError, match="destructive"):
        restore_backup(tmp_path / "missing.vmbak", "sqlite:///missing.sqlite", tmp_path / "data", PASSPHRASE, confirm=False)


def test_backup_extractor_rejects_path_traversal(tmp_path):
    archive_path = tmp_path / "unsafe.tar.gz"
    with tarfile.open(archive_path, "w:gz") as archive:
        info = tarfile.TarInfo("../escape.txt")
        payload = b"must not escape"
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))

    with pytest.raises(ValueError, match="Unsafe path"):
        _extract_verified_tar(archive_path, tmp_path / "extracted")
    assert not (tmp_path / "escape.txt").exists()


def test_postgresql_restore_and_rollback_are_single_transaction():
    import inspect

    source = inspect.getsource(backup_tool.restore_backup)
    assert source.count('"--single-transaction"') == 2


def test_backup_refuses_insufficient_destination_space_without_publishing_partial_archive(tmp_path, monkeypatch):
    from types import SimpleNamespace

    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "records.txt").write_text("clinic backup payload", encoding="utf-8")
    destination = tmp_path / "backups"
    destination.mkdir()
    output = destination / "VetMed_20261201_123456_123456.vmbak"

    monkeypatch.setattr(
        backup_tool.shutil,
        "disk_usage",
        lambda _path: SimpleNamespace(total=1024, used=1024, free=0),
    )

    with pytest.raises(RuntimeError, match="Insufficient free space on the backup destination"):
        backup_tool.pack_backup(PASSPHRASE, payload, output)

    assert not output.exists()
    assert list(destination.glob(f".{output.name}.*.tmp")) == []

