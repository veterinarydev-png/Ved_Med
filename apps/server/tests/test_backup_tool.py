from __future__ import annotations

import io
import json
import sqlite3
import tarfile
import tempfile
from pathlib import Path
from types import SimpleNamespace
import sys
import threading

import pytest
from cryptography.exceptions import InvalidTag

import app.backup_tool as backup_tool
from app.backup_tool import (
    _atomic_restore_copy,
    _extract_verified_tar,
    coordinated_backup_lock,
    coordinated_file_mutation_lock,
    coordinated_restore_lock,
    create_backup,
    decrypt_backup,
    restore_backup,
)


PASSPHRASE = "VetMed-Backup-Restore-Test-2026"


def _set_value(database: Path, value: str) -> None:
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS recovery_probe (value TEXT NOT NULL)")
        connection.execute("DELETE FROM recovery_probe")
        connection.execute("INSERT INTO recovery_probe(value) VALUES (?)", (value,))


def _read_value(database: Path) -> str:
    with sqlite3.connect(database) as connection:
        return connection.execute("SELECT value FROM recovery_probe").fetchone()[0]


def test_backup_and_file_mutation_locks_share_one_postgresql_advisory_key(monkeypatch):
    from psycopg.conninfo import conninfo_to_dict
    statements = []

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement):
            statements.append(statement)

    def fake_connect(dsn):
        options = conninfo_to_dict(dsn)
        assert options["user"] == "vetmed"
        assert options["password"] == "secret"
        assert options["host"] == "127.0.0.1"
        assert options["port"] == "55432"
        assert options["dbname"] == "vetmed"
        return FakeConnection()

    monkeypatch.setitem(sys.modules, "psycopg", SimpleNamespace(connect=fake_connect))
    url = "postgresql+psycopg://vetmed:secret@127.0.0.1:55432/vetmed"

    with coordinated_backup_lock(url):
        pass
    with coordinated_file_mutation_lock(url):
        pass

    assert statements == [
        "SELECT pg_advisory_lock(812734893)",
        "SELECT pg_advisory_unlock(812734893)",
        "SELECT pg_advisory_lock_shared(812734893)",
        "SELECT pg_advisory_unlock_shared(812734893)",
    ]


def test_postgres_conninfo_preserves_multi_host_tls_and_session_options(tmp_path, monkeypatch):
    from urllib.parse import quote
    from psycopg.conninfo import conninfo_to_dict
    from app.backup_tool import pg_connect_options, pg_connection_string, pg_env

    monkeypatch.delenv("PGSERVICE", raising=False)
    ca_file = tmp_path / "clinic-root-ca.pem"
    ca_file.write_text("test CA material", encoding="ascii")
    url = (
        "postgresql+psycopg://vetmed:secret@/vetmed"
        "?host=db-one.example.test&host=db-two.example.test"
        "&sslmode=verify-full"
        f"&sslrootcert={quote(str(ca_file))}"
        "&target_session_attrs=read-write&application_name=VetMed"
    )

    options = pg_connect_options(url)
    assert options["host"] == "db-one.example.test,db-two.example.test"
    assert options["sslmode"] == "verify-full"
    assert options["sslrootcert"] == str(ca_file.resolve())
    assert options["target_session_attrs"] == "read-write"
    assert options["application_name"] == "VetMed"

    args, env = pg_env(url)
    assert args[0] == "--dbname"
    assert "secret" not in " ".join(args)
    assert env["PGPASSWORD"] == "secret"
    cli_options = conninfo_to_dict(args[1])
    assert cli_options["host"] == "db-one.example.test,db-two.example.test"
    assert cli_options["sslmode"] == "verify-full"
    assert cli_options["sslrootcert"] == str(ca_file.resolve())
    assert cli_options["target_session_attrs"] == "read-write"
    assert cli_options["application_name"] == "VetMed"

    direct_options = conninfo_to_dict(pg_connection_string(url))
    assert direct_options["password"] == "secret"
    assert direct_options["host"] == "db-one.example.test,db-two.example.test"
    assert direct_options["target_session_attrs"] == "read-write"


def test_postgres_cli_rejects_inline_password_when_service_is_configured(monkeypatch):
    from app.backup_tool import pg_env

    monkeypatch.setenv("PGSERVICE", "clinic")
    url = "postgresql+psycopg://vetmed:secret@127.0.0.1:5432/vetmed"
    with pytest.raises(ValueError, match="configure the password"):
        pg_env(url)


def test_sqlite_backup_and_file_mutation_share_one_exclusive_lock(tmp_path):
    database = tmp_path / "clinic.sqlite"
    url = f"sqlite:///{database.as_posix()}"
    mutation_entered = threading.Event()
    allow_mutation_to_finish = threading.Event()
    backup_entered = threading.Event()

    def mutate_files():
        with coordinated_file_mutation_lock(url):
            mutation_entered.set()
            assert allow_mutation_to_finish.wait(timeout=3)

    def create_snapshot():
        with coordinated_backup_lock(url):
            backup_entered.set()

    mutation_thread = threading.Thread(target=mutate_files, daemon=True)
    backup_thread = threading.Thread(target=create_snapshot, daemon=True)
    mutation_thread.start()
    assert mutation_entered.wait(timeout=2)
    backup_thread.start()
    assert not backup_entered.wait(timeout=0.15)
    allow_mutation_to_finish.set()
    mutation_thread.join(timeout=2)
    backup_thread.join(timeout=2)
    assert backup_entered.is_set()
    assert not mutation_thread.is_alive()
    assert not backup_thread.is_alive()


def test_decrypt_rejects_manifest_over_memory_limit(tmp_path, monkeypatch):
    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "database.sqlite").write_bytes(b"test database")
    backup = tmp_path / "oversized-manifest.vmbak"
    backup_tool.pack_backup(PASSPHRASE, payload, backup)
    monkeypatch.setattr(backup_tool, "MAX_MANIFEST_BYTES", 32)

    with tempfile.TemporaryDirectory(prefix="vetmed-test-metadata-") as temporary:
        with pytest.raises(ValueError, match="metadata memory limit"):
            decrypt_backup(backup, PASSPHRASE, Path(temporary))


def test_restore_lock_rejects_active_postgresql_client_sessions_and_releases_lock(monkeypatch):
    statements = []

    class FakeResult:
        def fetchall(self):
            return [(4321, "vetmed_app", "VetMed API", "idle")]

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement):
            statements.append(statement)
            if "FROM pg_stat_activity" in statement:
                return FakeResult()
            return FakeResult()

    monkeypatch.setitem(
        sys.modules,
        "psycopg",
        SimpleNamespace(connect=lambda dsn: FakeConnection()),
    )
    url = "postgresql+psycopg://vetmed:secret@127.0.0.1:55432/vetmed"

    with pytest.raises(RuntimeError, match="no other client sessions"):
        with coordinated_restore_lock(url):
            pytest.fail("Restore should not begin while another PostgreSQL client session exists")

    assert statements[0] == "SELECT pg_advisory_lock(812734893)"
    assert "FROM pg_stat_activity" in statements[1]
    assert statements[2] == "SELECT pg_advisory_unlock(812734893)"


def test_restore_lock_allows_offline_database_and_holds_exclusive_lock(monkeypatch):
    statements = []

    class FakeResult:
        def fetchall(self):
            return []

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement):
            statements.append(statement)
            return FakeResult()

    monkeypatch.setitem(
        sys.modules,
        "psycopg",
        SimpleNamespace(connect=lambda dsn: FakeConnection()),
    )
    url = "postgresql+psycopg://vetmed:secret@127.0.0.1:55432/vetmed"

    with coordinated_restore_lock(url):
        assert statements[-1].lstrip().startswith("SELECT pid, usename, application_name, state")

    assert statements[0] == "SELECT pg_advisory_lock(812734893)"
    assert "FROM pg_stat_activity" in statements[1]
    assert statements[2] == "SELECT pg_advisory_unlock(812734893)"


def test_file_mutation_lock_releases_shared_lock_when_operation_fails(monkeypatch):
    statements = []

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement):
            statements.append(statement)

    monkeypatch.setitem(
        sys.modules,
        "psycopg",
        SimpleNamespace(connect=lambda dsn: FakeConnection()),
    )
    with pytest.raises(RuntimeError, match="simulated file failure"):
        with coordinated_file_mutation_lock("postgresql://vetmed:secret@127.0.0.1:55432/vetmed"):
            raise RuntimeError("simulated file failure")

    assert statements == [
        "SELECT pg_advisory_lock_shared(812734893)",
        "SELECT pg_advisory_unlock_shared(812734893)",
    ]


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


def test_backup_rejects_too_many_files_before_creating_archive(tmp_path, monkeypatch):
    folder = tmp_path / "payload"
    folder.mkdir()
    (folder / "one.txt").write_text("one", encoding="utf-8")
    (folder / "two.txt").write_text("two", encoding="utf-8")
    monkeypatch.setattr(backup_tool, "MAX_BACKUP_FILES", 1)

    with pytest.raises(ValueError, match="maximum supported"):
        backup_tool.pack_backup(PASSPHRASE, folder, tmp_path / "too-many.vmbak")


def test_decrypt_streams_archive_and_enforces_member_count_limit(tmp_path, monkeypatch):
    folder = tmp_path / "payload"
    folder.mkdir()
    (folder / "one.txt").write_text("one", encoding="utf-8")
    (folder / "two.txt").write_text("two", encoding="utf-8")
    monkeypatch.setattr(backup_tool, "MAX_BACKUP_FILES", 10)
    encrypted = tmp_path / "many-files.vmbak"
    backup_tool.pack_backup(PASSPHRASE, folder, encrypted)

    monkeypatch.setattr(backup_tool, "MAX_BACKUP_FILES", 1)
    with pytest.raises(ValueError, match="too many files"):
        decrypt_backup(encrypted, PASSPHRASE, tmp_path / "stage")


def test_backup_plaintext_staging_is_created_under_protected_data_directory(tmp_path, monkeypatch):
    database = tmp_path / "clinic.sqlite"
    _set_value(database, "snapshot")
    data_dir = tmp_path / "protected-data"
    (data_dir / "uploads").mkdir(parents=True)
    (data_dir / "uploads" / "patient.txt").write_text("attachment", encoding="utf-8")
    destination = tmp_path / "external-backups"
    destination.mkdir()

    temporary_directories = []
    plaintext_tar_directories = []
    original_temp_directory = backup_tool.tempfile.TemporaryDirectory
    original_named_temporary_file = backup_tool.tempfile.NamedTemporaryFile

    def capture_temp_directory(*args, **kwargs):
        temporary_directories.append(Path(kwargs["dir"]) if kwargs.get("dir") else None)
        return original_temp_directory(*args, **kwargs)

    def capture_named_temporary_file(*args, **kwargs):
        if kwargs.get("suffix") == ".tar.gz":
            plaintext_tar_directories.append(Path(kwargs["dir"]) if kwargs.get("dir") else None)
        return original_named_temporary_file(*args, **kwargs)

    monkeypatch.setattr(backup_tool.tempfile, "TemporaryDirectory", capture_temp_directory)
    monkeypatch.setattr(backup_tool.tempfile, "NamedTemporaryFile", capture_named_temporary_file)

    output = create_backup(destination, f"sqlite:///{database.as_posix()}", data_dir, PASSPHRASE)

    assert output.is_file()
    assert temporary_directories == [data_dir]
    assert len(plaintext_tar_directories) == 1
    assert plaintext_tar_directories[0] is not None
    assert plaintext_tar_directories[0].is_relative_to(data_dir)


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
