from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tarfile
from contextlib import contextmanager
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse, unquote

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from sqlalchemy.engine import make_url

from .config import (
    BACKUP_S3_ACCESS_KEY_ID, BACKUP_S3_BUCKET, BACKUP_S3_ENDPOINT_URL,
    BACKUP_S3_PREFIX, BACKUP_S3_REGION, BACKUP_S3_SECRET_ACCESS_KEY,
    BACKUP_STORAGE_BACKEND, BACKUP_SUPABASE_BUCKET, DATA_DIR, DATABASE_URL,
)
from .database import SessionLocal
from .audit import append_audit

MAGIC = b"VMBK01"  # Legacy one-shot AES-GCM format; retained for restore compatibility.
MAGIC_STREAM = b"VMBK02"  # Chunked AES-GCM format to avoid loading whole backups into RAM.
MAX_ARCHIVE_BYTES = 20 * 1024 * 1024 * 1024
MAX_EXTRACTED_BYTES = 50 * 1024 * 1024 * 1024
CHUNK_BYTES = 1024 * 1024
MIN_BACKUP_FREE_SPACE_BYTES = 64 * 1024 * 1024


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def derive_key(passphrase: str, salt: bytes) -> bytes:
    if len(passphrase) < 16:
        raise ValueError("Backup passphrase must contain at least 16 characters")
    kdf = Scrypt(salt=salt, length=32, n=2**15, r=8, p=1)
    return kdf.derive(passphrase.encode("utf-8"))


def pg_env(url: str) -> tuple[list[str], dict[str, str]]:
    parsed = make_url(url)
    if parsed.get_backend_name() != "postgresql":
        raise ValueError("Not a PostgreSQL URL")
    env = os.environ.copy()
    if parsed.password:
        env["PGPASSWORD"] = parsed.password
    base = []
    if parsed.host:
        base += ["--host", parsed.host]
    if parsed.port:
        base += ["--port", str(parsed.port)]
    if parsed.username:
        base += ["--username", parsed.username]
    return base, env


def pg_connection_string(url: str) -> str:
    """Return a libpq/psycopg DSN, not SQLAlchemy's driver-qualified URL."""
    parsed = make_url(url)
    if parsed.get_backend_name() != "postgresql":
        raise ValueError("Not a PostgreSQL URL")
    return parsed.set(drivername="postgresql").render_as_string(hide_password=False)


def dump_database(folder: Path, database_url: str) -> tuple[str, str]:
    parsed = make_url(database_url)
    if parsed.get_backend_name() == "postgresql":
        if not shutil.which("pg_dump"):
            raise RuntimeError("pg_dump is unavailable. Install PostgreSQL command-line tools on the server PC.")
        args, env = pg_env(database_url)
        target = folder / "database.dump"
        command = ["pg_dump", *args, "--dbname", parsed.database or "vetmed", "--format=custom", "--no-owner", "--file", str(target)]
        subprocess.run(command, env=env, check=True, capture_output=True, text=True)
        return target.name, "postgresql"
    if parsed.get_backend_name() == "sqlite":
        db_path = Path(unquote(parsed.database or ""))
        if not db_path.is_absolute():
            db_path = Path.cwd() / db_path
        if not db_path.exists():
            raise RuntimeError(f"SQLite database not found: {db_path}")
        target = folder / "database.sqlite"
        source_db = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        dest_db = sqlite3.connect(target)
        try:
            source_db.backup(dest_db)
        finally:
            dest_db.close(); source_db.close()
        return target.name, "sqlite-development-only"
    raise RuntimeError(f"Unsupported database backend: {parsed.get_backend_name()}")


def pack_backup(passphrase: str, folder: Path, output: Path) -> None:
    manifest_files = []
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Backup source contains a symbolic link: {path}")
        if path.is_file() and path != (folder / "manifest.json"):
            manifest_files.append({"path": path.relative_to(folder).as_posix(), "size": path.stat().st_size, "sha256": sha256(path)})
    manifest = {
        "format": "VetMedBackup",
        "version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "files": manifest_files,
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    with tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as temp_tar:
        tar_path = Path(temp_tar.name)
    temp_output: Path | None = None
    try:
        with tarfile.open(tar_path, "w:gz") as archive:
            for path in folder.rglob("*"):
                archive.add(path, arcname=path.relative_to(folder).as_posix(), recursive=False)
        tar_size = tar_path.stat().st_size
        if tar_size > MAX_ARCHIVE_BYTES:
            raise ValueError("Backup archive exceeds the configured maximum size")
        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            free_bytes = shutil.disk_usage(output.parent).free
        except OSError as exc:
            raise RuntimeError("Could not inspect free space on the configured backup destination") from exc
        required_free_bytes = tar_size + MIN_BACKUP_FREE_SPACE_BYTES
        if free_bytes < required_free_bytes:
            raise RuntimeError(
                "Insufficient free space on the backup destination: "
                f"need {required_free_bytes} bytes including the safety reserve; "
                f"only {free_bytes} bytes are available"
            )
        salt = os.urandom(16)
        nonce = os.urandom(12)
        key = derive_key(passphrase, salt)
        with tempfile.NamedTemporaryFile(prefix=f".{output.name}.", suffix=".tmp", dir=output.parent, delete=False) as temp_out:
            temp_output = Path(temp_out.name)
            temp_out.write(MAGIC_STREAM + salt + nonce)
            encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
            encryptor.authenticate_additional_data(MAGIC_STREAM)
            with tar_path.open("rb") as source:
                for block in iter(lambda: source.read(CHUNK_BYTES), b""):
                    encrypted = encryptor.update(block)
                    if encrypted:
                        temp_out.write(encrypted)
            final_block = encryptor.finalize()
            if final_block:
                temp_out.write(final_block)
            temp_out.write(encryptor.tag)
            temp_out.flush()
            os.fsync(temp_out.fileno())
        os.replace(temp_output, output)
        temp_output = None
    finally:
        tar_path.unlink(missing_ok=True)
        if temp_output is not None:
            temp_output.unlink(missing_ok=True)


def _extract_verified_tar(tar_path: Path, payload_dir: Path) -> None:
    payload_dir.mkdir(parents=True, exist_ok=True)
    payload_root = payload_dir.resolve()
    total_size = 0
    with tarfile.open(tar_path, "r:gz") as archive:
        for member in archive.getmembers():
            name = PurePosixPath(member.name)
            if name.is_absolute() or ".." in name.parts or not name.parts:
                raise ValueError("Unsafe path found inside backup")
            target = (payload_dir / Path(*name.parts)).resolve()
            if target != payload_root and payload_root not in target.parents:
                raise ValueError("Backup member escapes extraction directory")
            if member.issym() or member.islnk() or member.isdev() or member.isfifo():
                raise ValueError("Links and special files are not allowed in a Vet med backup")
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not member.isfile():
                raise ValueError("Unsupported archive member type")
            total_size += member.size
            if member.size < 0 or total_size > MAX_EXTRACTED_BYTES:
                raise ValueError("Backup expands beyond the configured extraction limit")
            target.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                raise ValueError("Backup file payload is missing")
            with source, target.open("xb") as destination:
                shutil.copyfileobj(source, destination, length=CHUNK_BYTES)


def decrypt_backup(path: Path, passphrase: str, folder: Path) -> dict:
    file_size = path.stat().st_size
    if file_size > MAX_ARCHIVE_BYTES or file_size < 6 + 16 + 12 + 16:
        raise ValueError("Invalid or oversized Vet med backup file")
    folder.mkdir(parents=True, exist_ok=True)
    archive_path = folder / "backup.tar.gz"
    with path.open("rb") as source:
        magic = source.read(6)
        salt = source.read(16)
        nonce = source.read(12)
        if magic == MAGIC_STREAM:
            source.seek(-16, os.SEEK_END)
            tag = source.read(16)
            source.seek(6 + 16 + 12)
            decryptor = Cipher(algorithms.AES(derive_key(passphrase, salt)), modes.GCM(nonce, tag)).decryptor()
            decryptor.authenticate_additional_data(MAGIC_STREAM)
            try:
                with archive_path.open("wb") as destination:
                    remaining = file_size - (6 + 16 + 12 + 16)
                    while remaining:
                        block = source.read(min(CHUNK_BYTES, remaining))
                        if not block:
                            raise ValueError("Truncated Vet med backup")
                        remaining -= len(block)
                        plain = decryptor.update(block)
                        if plain:
                            destination.write(plain)
                    final = decryptor.finalize()
                    if final:
                        destination.write(final)
            except Exception:
                archive_path.unlink(missing_ok=True)
                raise
        elif magic == MAGIC:
            # Restore older archives only; cap their one-shot decrypt size to avoid RAM exhaustion.
            if file_size > 1024 * 1024 * 1024:
                raise ValueError("Legacy backup is too large for safe one-shot decryption; create a new VMBK02 backup")
            source.seek(0)
            data = source.read()
            offset = len(MAGIC)
            salt, nonce, ciphertext = data[offset:offset+16], data[offset+16:offset+28], data[offset+28:]
            try:
                plaintext = AESGCM(derive_key(passphrase, salt)).decrypt(nonce, ciphertext, MAGIC)
            except InvalidTag:
                raise
            archive_path.write_bytes(plaintext)
        else:
            raise ValueError("Invalid Vet med backup signature")

    payload_dir = folder / "payload"
    try:
        _extract_verified_tar(archive_path, payload_dir)
    finally:
        archive_path.unlink(missing_ok=True)

    manifest_path = payload_dir / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError("Backup manifest is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("format") != "VetMedBackup" or manifest.get("version") != 1:
        raise ValueError("Unsupported backup manifest")
    files = manifest.get("files")
    if not isinstance(files, list):
        raise ValueError("Invalid backup manifest file list")
    payload_root = payload_dir.resolve()
    seen: set[str] = set()
    total_manifest_size = 0
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise ValueError("Invalid backup manifest entry")
        relative = PurePosixPath(item["path"])
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ValueError("Unsafe path in backup manifest")
        normalized = relative.as_posix()
        if normalized in seen:
            raise ValueError("Duplicate path in backup manifest")
        seen.add(normalized)
        target = (payload_dir / Path(*relative.parts)).resolve()
        if target != payload_root and payload_root not in target.parents:
            raise ValueError("Manifest path escapes the backup directory")
        if not isinstance(item.get("size"), int) or item["size"] < 0:
            raise ValueError("Invalid file size in backup manifest")
        total_manifest_size += item["size"]
        if total_manifest_size > MAX_EXTRACTED_BYTES:
            raise ValueError("Backup manifest exceeds the extraction limit")
        if not isinstance(item.get("sha256"), str) or len(item["sha256"]) != 64:
            raise ValueError("Invalid SHA-256 in backup manifest")
        if not target.is_file() or target.stat().st_size != item["size"] or sha256(target) != item["sha256"]:
            raise ValueError(f"Backup integrity check failed: {item['path']}")
    actual_files = {
        path.relative_to(payload_dir).as_posix()
        for path in payload_dir.rglob("*")
        if path.is_file() and path != manifest_path
    }
    if actual_files != seen:
        raise ValueError("Backup contains files that are missing from its integrity manifest")
    return manifest



@contextmanager
def coordinated_backup_lock(database_url: str):
    parsed = make_url(database_url)
    if parsed.get_backend_name() != "postgresql":
        yield
        return
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("psycopg is required for coordinated PostgreSQL backup") from exc
    with psycopg.connect(pg_connection_string(database_url)) as connection:
        connection.execute("SELECT pg_advisory_lock(812734893)")
        try:
            yield
        finally:
            connection.execute("SELECT pg_advisory_unlock(812734893)")


def create_backup(destination: Path, database_url: str, data_dir: Path, passphrase: str) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    output = destination / f"VetMed_{timestamp}.vmbak"
    with tempfile.TemporaryDirectory(prefix="vetmed-backup-") as temp:
        folder = Path(temp) / "payload"
        folder.mkdir()
        with coordinated_backup_lock(database_url):
            db_file, db_engine = dump_database(folder, database_url)
            uploads = data_dir / "uploads"
            if uploads.exists():
                shutil.copytree(uploads, folder / "uploads")
            else:
                (folder / "uploads").mkdir()
            (folder / "backup-info.json").write_text(json.dumps({"database_file": db_file, "database_engine": db_engine}, indent=2), encoding="utf-8")
            pack_backup(passphrase, folder, output)
    return output



def inspect_backup_payload(payload_dir: Path, manifest: dict) -> dict:
    """Run a non-destructive restore preflight against an already decrypted payload.

    This verifies that the database dump is structurally readable and that the
    uploads directory exists. It never connects to or modifies the live clinic DB.
    """
    info_path = payload_dir / "backup-info.json"
    if not info_path.is_file():
        raise ValueError("Backup metadata is missing")
    info = json.loads(info_path.read_text(encoding="utf-8"))
    database_name = info.get("database_file")
    database_engine = info.get("database_engine")
    if database_engine not in {"postgresql", "sqlite-development-only"}:
        return {
            "ready": False,
            "status": "unsupported_database_engine",
            "database_engine": str(database_engine or "unknown"),
            "database_check": "not_checked",
            "storage_file_count": 0,
            "storage_size_bytes": 0,
        }
    if not isinstance(database_name, str):
        raise ValueError("Backup database file is missing")
    relative = PurePosixPath(database_name)
    if relative.is_absolute() or ".." in relative.parts or len(relative.parts) != 1:
        raise ValueError("Backup database path is unsafe")
    manifest_paths = {
        item.get("path")
        for item in manifest.get("files", [])
        if isinstance(item, dict)
    }
    if database_name not in manifest_paths:
        raise ValueError("Backup database file is not listed in the verified manifest")
    database_file = payload_dir / database_name
    if database_file.is_symlink() or not database_file.is_file():
        raise ValueError("Verified database file is missing or unsafe")

    storage_root_name = "supabase-storage" if info.get("storage_backend") == "supabase" else "uploads"
    storage_root = payload_dir / storage_root_name
    if storage_root.is_symlink() or not storage_root.is_dir():
        return {
            "ready": False,
            "status": "storage_directory_missing",
            "database_engine": database_engine,
            "database_check": "not_checked",
            "storage_file_count": 0,
            "storage_size_bytes": 0,
        }
    storage_files = []
    storage_size_bytes = 0
    for item in storage_root.rglob("*"):
        if item.is_symlink():
            raise ValueError("Backup storage contains an unsafe symbolic link")
        if item.is_file():
            storage_files.append(item)
            storage_size_bytes += item.stat().st_size

    if database_engine == "postgresql":
        if make_url(DATABASE_URL).get_backend_name() != "postgresql":
            database_check = "database_backend_mismatch"
            ready = False
        else:
            pg_restore = shutil.which("pg_restore")
            if not pg_restore:
                database_check = "pg_restore_unavailable"
                ready = False
            else:
                try:
                    result = subprocess.run(
                        [pg_restore, "--list", str(database_file)],
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=120,
                    )
                except (OSError, subprocess.TimeoutExpired):
                    database_check = "pg_restore_check_failed"
                    ready = False
                else:
                    if result.returncode != 0 or not result.stdout.strip():
                        database_check = "postgresql_dump_invalid"
                        ready = False
                    else:
                        database_check = "postgresql_dump_readable"
                        ready = True
    else:
        if make_url(DATABASE_URL).get_backend_name() == "postgresql":
            database_check = "sqlite_development_archive"
            ready = False
        else:
            try:
                with sqlite3.connect(f"file:{database_file.as_posix()}?mode=ro", uri=True) as candidate:
                    integrity = candidate.execute("PRAGMA integrity_check").fetchone()
                ready = bool(integrity and integrity[0] == "ok")
                database_check = "sqlite_integrity_ok" if ready else "sqlite_integrity_failed"
            except sqlite3.DatabaseError:
                database_check = "sqlite_integrity_failed"
                ready = False

    return {
        "ready": ready,
        "status": "preflight_passed" if ready else database_check,
        "database_engine": database_engine,
        "database_check": database_check,
        "storage_file_count": len(storage_files),
        "storage_size_bytes": storage_size_bytes,
    }


def _atomic_restore_copy(source: Path, destination: Path) -> None:
    """Copy a verified restore file to a sibling temporary file, then atomically replace."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f".{destination.name}.", suffix=".restore.tmp",
            dir=destination.parent, delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            with source.open("rb") as source_stream:
                shutil.copyfileobj(source_stream, temporary, length=CHUNK_BYTES)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_path, destination)
        temporary_path = None
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def restore_backup(path: Path, database_url: str, data_dir: Path, passphrase: str, confirm: bool) -> None:
    if not confirm:
        raise RuntimeError("Restore is destructive. Supply --confirm-destructive after stopping the API and verifying the target.")
    parsed = make_url(database_url)
    with tempfile.TemporaryDirectory(prefix="vetmed-restore-") as temp:
        stage = Path(temp)
        manifest = decrypt_backup(path, passphrase, stage)
        payload = stage / "payload"
        info = json.loads((payload / "backup-info.json").read_text(encoding="utf-8"))
        database_name = info.get("database_file")
        database_engine = info.get("database_engine")
        if database_engine not in {"postgresql", "sqlite-development-only"}:
            raise RuntimeError("Backup database engine is unknown")
        if not isinstance(database_name, str):
            raise RuntimeError("Backup database file is missing")
        database_relative = PurePosixPath(database_name)
        if database_relative.is_absolute() or ".." in database_relative.parts or len(database_relative.parts) != 1:
            raise RuntimeError("Backup database path is unsafe")
        if database_name not in {item.get("path") for item in manifest.get("files", []) if isinstance(item, dict)}:
            raise RuntimeError("Backup database file is not listed in the verified manifest")
        staged_database = payload / database_name
        if not staged_database.is_file():
            raise RuntimeError("Verified database file is missing from the backup")
        # Validate the staged database before touching the live database or uploads.
        if database_engine == "postgresql":
            if parsed.get_backend_name() != "postgresql" or not shutil.which("pg_restore") or not shutil.which("pg_dump"):
                raise RuntimeError("PostgreSQL restore requires matching PostgreSQL URL and pg_dump/pg_restore tools")
            listing = subprocess.run(["pg_restore", "--list", str(staged_database)], check=True, capture_output=True, text=True)
            if not listing.stdout.strip():
                raise RuntimeError("PostgreSQL backup contains no restorable objects")
        else:
            if parsed.get_backend_name() != "sqlite":
                raise RuntimeError("Backup database type does not match the configured database")
            with sqlite3.connect(staged_database) as candidate:
                integrity = candidate.execute("PRAGMA integrity_check").fetchone()
                if not integrity or integrity[0] != "ok":
                    raise RuntimeError("SQLite backup database failed PRAGMA integrity_check")
        staged_uploads = payload / "uploads"
        if not staged_uploads.is_dir():
            raise RuntimeError("Verified upload directory is missing from the backup")
        live_uploads = data_dir / "uploads"
        rollback_uploads = stage / "uploads.rollback"
        had_live_uploads = live_uploads.exists()
        # Copy rather than rename: the temp directory may be on a different
        # volume from VETMED_DATA_DIR, and a failed cross-volume rename must
        # never make the exception handler delete the only live attachment copy.
        if had_live_uploads:
            shutil.copytree(live_uploads, rollback_uploads)
        db_backup: Path | None = None
        if info["database_engine"] == "postgresql":
            if parsed.get_backend_name() != "postgresql" or not shutil.which("pg_restore") or not shutil.which("pg_dump"):
                raise RuntimeError("PostgreSQL restore requires matching PostgreSQL URL and pg_dump/pg_restore tools")
            args, env = pg_env(database_url)
            db_backup = stage / "pre_restore.dump"
            subprocess.run(["pg_dump", *args, "--dbname", parsed.database or "vetmed", "--format=custom", "--no-owner", "--file", str(db_backup)], env=env, check=True)
        else:
            if parsed.get_backend_name() != "sqlite":
                raise RuntimeError("Backup database type does not match the configured database")
            db_path = Path(unquote(parsed.database or ""))
            if not db_path.is_absolute(): db_path = Path.cwd() / db_path
            if db_path.exists():
                # A stopped API should leave no active SQLite writers. Checkpoint
                # WAL before copying/replacing the main file so a stale -wal file
                # cannot replay changes over the restored snapshot on next startup.
                live_db = sqlite3.connect(db_path, timeout=15)
                try:
                    checkpoint = live_db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                finally:
                    live_db.close()
                if checkpoint and checkpoint[0] != 0:
                    raise RuntimeError("SQLite WAL checkpoint is busy. Keep the API stopped and retry after all database connections have closed.")
            for suffix in ("-wal", "-shm", "-journal"):
                sidecar = Path(str(db_path) + suffix)
                if sidecar.exists():
                    if sidecar.stat().st_size > 0:
                        raise RuntimeError(f"SQLite sidecar file still contains data: {sidecar.name}. Do not restore until the database is cleanly closed.")
                    sidecar.unlink()
            db_backup = stage / "pre_restore.sqlite"
            if db_path.exists(): shutil.copy2(db_path, db_backup)
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            if live_uploads.exists():
                shutil.rmtree(live_uploads)
            shutil.copytree(staged_uploads, live_uploads)
            if info["database_engine"] == "postgresql":
                args, env = pg_env(database_url)
                subprocess.run(["pg_restore", *args, "--dbname", parsed.database or "vetmed", "--clean", "--if-exists", "--exit-on-error", "--single-transaction", "--no-owner", str(payload / info["database_file"])], env=env, check=True)
            else:
                db_path = Path(unquote(parsed.database or ""))
                if not db_path.is_absolute(): db_path = Path.cwd() / db_path
                _atomic_restore_copy(staged_database, db_path)
        except Exception as restore_error:
            upload_rollback_error: Exception | None = None
            try:
                if live_uploads.exists():
                    shutil.rmtree(live_uploads)
                if had_live_uploads and rollback_uploads.exists():
                    shutil.copytree(rollback_uploads, live_uploads)
            except Exception as exc:
                upload_rollback_error = exc

            database_rollback_error: Exception | None = None
            if info["database_engine"] == "postgresql" and db_backup and db_backup.exists():
                args, env = pg_env(database_url)
                try:
                    subprocess.run(["pg_restore", *args, "--dbname", parsed.database or "vetmed", "--clean", "--if-exists", "--exit-on-error", "--single-transaction", "--no-owner", str(db_backup)], env=env, check=True)
                except Exception as exc:
                    database_rollback_error = exc
            elif info["database_engine"] != "postgresql" and db_backup and db_backup.exists():
                db_path = Path(unquote(parsed.database or ""))
                if not db_path.is_absolute(): db_path = Path.cwd() / db_path
                try:
                    _atomic_restore_copy(db_backup, db_path)
                except Exception as exc:
                    database_rollback_error = exc

            if upload_rollback_error or database_rollback_error:
                failed_parts = []
                if upload_rollback_error: failed_parts.append("attachment-store rollback failed")
                if database_rollback_error: failed_parts.append("database rollback failed")

                # TemporaryDirectory cleanup would otherwise remove the only
                # pre-restore copy when automatic rollback itself fails. Before
                # leaving this scope, preserve an encrypted, independently
                # restorable recovery snapshot next to the source backup; fall
                # back to the protected application data directory if needed.
                recovery_snapshot: Path | None = None
                recovery_snapshot_error: Exception | None = None
                if db_backup and db_backup.is_file():
                    try:
                        recovery_payload = stage / "rollback-recovery"
                        recovery_payload.mkdir(parents=True, exist_ok=True)
                        database_recovery_name = "database.dump" if info["database_engine"] == "postgresql" else "database.sqlite"
                        shutil.copy2(db_backup, recovery_payload / database_recovery_name)
                        recovery_uploads = recovery_payload / "uploads"
                        if rollback_uploads.is_dir():
                            shutil.copytree(rollback_uploads, recovery_uploads)
                        else:
                            recovery_uploads.mkdir()
                        (recovery_payload / "backup-info.json").write_text(
                            json.dumps({
                                "database_file": database_recovery_name,
                                "database_engine": info["database_engine"],
                                "purpose": "pre-restore-rollback",
                            }, indent=2),
                            encoding="utf-8",
                        )
                        recovery_name = f"VetMed_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.vmbak"
                        for recovery_directory in (path.parent, data_dir / "restore-recovery"):
                            try:
                                recovery_directory.mkdir(parents=True, exist_ok=True)
                                candidate = recovery_directory / recovery_name
                                pack_backup(passphrase, recovery_payload, candidate)
                                recovery_snapshot = candidate
                                break
                            except Exception as exc:
                                recovery_snapshot_error = exc
                    except Exception as exc:
                        recovery_snapshot_error = exc

                message = "Restore failed and " + " and ".join(failed_parts) + ". Keep the API stopped."
                if recovery_snapshot:
                    message += f" An encrypted pre-restore recovery snapshot was saved to: {recovery_snapshot}"
                else:
                    message += " WARNING: an encrypted recovery snapshot could not be saved; do not delete the original backup or temporary recovery material until a database administrator completes manual recovery."
                    if recovery_snapshot_error:
                        message += f" Recovery snapshot error: {type(recovery_snapshot_error).__name__}"
                raise RuntimeError(message) from (database_rollback_error or upload_rollback_error)
            raise restore_error
    print(f"Restore completed. Verified manifest created at {manifest.get('created_at')}.")



def record_backup_audit(action: str, path: Path, status_text: str = "success") -> None:
    db = SessionLocal()
    try:
        append_audit(db, actor=None, action=action, entity_type="backup", entity_id=path.name,
                     new_value={"status": status_text, "size_bytes": path.stat().st_size if path.exists() else None,
                                "sha256": sha256(path) if path.exists() and path.is_file() else None},
                     device_id="SERVER-BACKUP-TOOL", ip_address="127.0.0.1")
        db.commit()
    except Exception:
        db.rollback()
        print("WARNING: Backup completed, but the backup audit event could not be written to the configured database.")
    finally:
        db.close()



def _configured_archive_store():
    """Return the archive store selected for normal clinic backup operations."""
    if BACKUP_STORAGE_BACKEND == "s3":
        return _configured_r2_archive_store()
    if BACKUP_STORAGE_BACKEND == "supabase":
        from .backup_storage import SupabaseBackupArchiveStore
        from .storage import get_storage_backend

        return SupabaseBackupArchiveStore(
            storage_backend=get_storage_backend(),
            database_url=DATABASE_URL,
            bucket=BACKUP_SUPABASE_BUCKET,
        )
    raise RuntimeError(
        "Remote archive storage is disabled; configure the approved Supabase or S3 archive backend"
    )


def _configured_r2_archive_store():
    from .backup_storage import S3CompatibleBackupStore

    return S3CompatibleBackupStore(
        endpoint_url=BACKUP_S3_ENDPOINT_URL,
        bucket=BACKUP_S3_BUCKET,
        access_key_id=BACKUP_S3_ACCESS_KEY_ID,
        secret_access_key=BACKUP_S3_SECRET_ACCESS_KEY,
        region=BACKUP_S3_REGION,
        prefix=BACKUP_S3_PREFIX,
    )


def migrate_supabase_archives_to_r2(
    *, filename: str | None = None, delete_source_after_verify: bool = False
) -> list[dict]:
    """Copy temporary Supabase archives to R2 and verify a full download before optional cleanup."""
    if BACKUP_STORAGE_BACKEND != "supabase":
        raise RuntimeError(
            "Archive migration source must be VETMED_BACKUP_STORAGE_BACKEND=supabase"
        )
    source_store = _configured_archive_store()
    destination_store = _configured_r2_archive_store()
    source_store.check_read_health()
    destination_store.check_write_health()
    available = source_store.list_backups()
    if filename is not None:
        available = [item for item in available if item["filename"] == filename]
        if not available:
            raise RuntimeError("The requested temporary Supabase archive was not found")
    destination_names = {
        item["filename"] for item in destination_store.list_backups()
    }
    results = []
    with tempfile.TemporaryDirectory(prefix="vetmed-archive-migration-") as temp:
        root = Path(temp)
        for item in available:
            name = item["filename"]
            source_file = root / name
            destination_check = root / ("r2-" + name)
            source_store.download_file(name, source_file)
            source_digest = sha256(source_file)
            if name not in destination_names:
                uploaded = destination_store.upload_file(source_file)
                if uploaded["sha256"] != source_digest:
                    raise RuntimeError(
                        f"R2 upload checksum mismatch for {name}; the Supabase source was retained"
                    )
            remote = destination_store.download_file(name, destination_check)
            if (
                remote["size_bytes"] != source_file.stat().st_size
                or remote["sha256"] != source_digest
                or sha256(destination_check) != source_digest
            ):
                raise RuntimeError(
                    f"R2 round-trip verification failed for {name}; the Supabase source was retained"
                )
            if delete_source_after_verify:
                source_store.delete(name)
            record_backup_audit("BACKUP_ARCHIVE_MIGRATE", source_file)
            results.append({
                "filename": name,
                "size_bytes": source_file.stat().st_size,
                "sha256": source_digest,
                "source_deleted": bool(delete_source_after_verify),
            })
            destination_check.unlink(missing_ok=True)
            source_file.unlink(missing_ok=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Encrypted Vet med backup/verify/restore")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create")
    create.add_argument("--destination", type=Path, required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("--file", type=Path, required=True)
    restore = sub.add_parser("restore")
    restore.add_argument("--file", type=Path, required=True,
                         help="Local archive path, or a remote archive filename with --from-archive.")
    restore.add_argument("--from-archive", action="store_true",
                         help="Download the named encrypted archive from Supabase Storage or R2.")
    restore.add_argument("--confirm-destructive", action="store_true")
    migrate = sub.add_parser("migrate-archive")
    migrate.add_argument("--filename", help="Migrate one archive; omit to migrate every available archive.")
    migrate.add_argument(
        "--delete-source-after-verify",
        action="store_true",
        help="Delete each Supabase source archive only after the R2 copy has been downloaded and checksum-verified.",
    )
    args = parser.parse_args()

    if args.command == "create":
        first = getpass.getpass("Backup passphrase (minimum 16 characters): ")
        second = getpass.getpass("Confirm backup passphrase: ")
        if first != second:
            raise SystemExit("Passphrases do not match")
        from .storage import get_storage_backend
        backend = get_storage_backend()
        if BACKUP_STORAGE_BACKEND in {"supabase", "s3"}:
            archive_store = _configured_archive_store()
            with tempfile.TemporaryDirectory(prefix="vetmed-backup-create-") as temp:
                destination = Path(temp)
                if getattr(backend, "backend_name", None) == "supabase":
                    from .cloud_backup import create_supabase_backup
                    output = create_supabase_backup(destination, DATABASE_URL, first, backend)
                else:
                    output = create_backup(destination, DATABASE_URL, DATA_DIR, first)
                details = archive_store.upload_file(output)
                record_backup_audit("BACKUP_CREATE", output)
            print(
                f"Encrypted backup uploaded: {details['filename']} "
                f"({details['size_bytes']} bytes; SHA-256 {details['sha256']})"
            )
        else:
            if getattr(backend, "backend_name", None) == "supabase":
                from .cloud_backup import create_supabase_backup
                result = create_supabase_backup(args.destination, DATABASE_URL, first, backend)
            else:
                result = create_backup(args.destination, DATABASE_URL, DATA_DIR, first)
            record_backup_audit("BACKUP_CREATE", result)
            print(f"Encrypted backup created: {result}")

    elif args.command == "verify":
        first = getpass.getpass("Backup passphrase (minimum 16 characters): ")
        with tempfile.TemporaryDirectory(prefix="vetmed-verify-") as temp:
            manifest = decrypt_backup(args.file, first, Path(temp))
            payload = Path(temp) / "payload"
            info = json.loads((payload / "backup-info.json").read_text(encoding="utf-8"))
            storage_count = None
            if info.get("storage_backend") == "supabase":
                from .cloud_backup import verify_supabase_backup_payload
                storage_count = verify_supabase_backup_payload(payload, manifest)
            restore_preflight = inspect_backup_payload(payload, manifest)
        record_backup_audit("BACKUP_VERIFY", args.file)
        suffix = f"; private Storage objects: {storage_count}" if storage_count is not None else ""
        preflight = "ready for maintenance restore" if restore_preflight["ready"] else f"restore preflight blocked ({restore_preflight['status']})"
        print(f"Backup valid. Created: {manifest['created_at']}; files: {len(manifest['files'])}{suffix}; {preflight}")

    elif args.command == "restore":
        first = getpass.getpass("Backup passphrase (minimum 16 characters): ")
        from .storage import get_storage_backend
        backend = get_storage_backend()
        if getattr(backend, "backend_name", None) == "supabase":
            from .cloud_backup import restore_supabase_backup

            archive_store = None
            source_file = args.file
            remote_temp = None
            if args.from_archive:
                if args.file.name != str(args.file) or args.file.parent != Path("."):
                    raise SystemExit("--from-archive expects only the backup filename, not a path.")
                archive_store = _configured_archive_store()
                remote_temp = tempfile.TemporaryDirectory(prefix="vetmed-archive-restore-")
                source_file = Path(remote_temp.name) / args.file.name
                try:
                    archive_store.download_file(args.file.name, source_file)
                except Exception:
                    remote_temp.cleanup()
                    raise SystemExit("Could not download the encrypted backup from the configured archive.") from None
            elif BACKUP_STORAGE_BACKEND in {"s3", "supabase"}:
                # Preserve the live cloud state in the configured archive store
                # before making any destructive Supabase database/Storage change.
                archive_store = _configured_archive_store()

            recovery_details = {}
            try:
                recovery = restore_supabase_backup(
                    source_file,
                    DATABASE_URL,
                    first,
                    args.confirm_destructive,
                    backend,
                    recovery_snapshot_callback=(
                        (lambda recovery_path: recovery_details.update(
                            archive_store.upload_file(recovery_path)
                        ))
                        if archive_store is not None else None
                    ),
                )
                record_backup_audit("BACKUP_RESTORE", source_file)
                if recovery_details:
                    print(
                        "Pre-restore recovery snapshot uploaded to archive: "
                        + recovery_details["filename"]
                    )
                else:
                    print(f"Pre-restore recovery snapshot retained: {recovery}")
            finally:
                if remote_temp is not None:
                    remote_temp.cleanup()
        else:
            if args.from_archive:
                raise SystemExit(
                    "Remote archive restore is currently supported only for Supabase Cloud backups."
                )
            restore_backup(args.file, DATABASE_URL, DATA_DIR, first, args.confirm_destructive)
            record_backup_audit("BACKUP_RESTORE", args.file)

    elif args.command == "migrate-archive":
        if BACKUP_STORAGE_BACKEND != "supabase":
            raise SystemExit(
                "Run archive migration while VETMED_BACKUP_STORAGE_BACKEND=supabase and R2 credentials are configured."
            )
        results = migrate_supabase_archives_to_r2(
            filename=args.filename,
            delete_source_after_verify=args.delete_source_after_verify,
        )
        for row in results:
            status = "source deleted after verification" if row["source_deleted"] else "source retained"
            print(
                f"{row['filename']} · {row['size_bytes']} bytes · "
                f"SHA-256 {row['sha256']} · {status}"
            )
        print(f"Archive migration completed: {len(results)} archive(s).")


if __name__ == "__main__":
    main()
