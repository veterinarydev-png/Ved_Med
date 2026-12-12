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
from sqlalchemy.dialects.postgresql.psycopg import PGDialect_psycopg

from .config import DATA_DIR, DATABASE_URL
from .database import SessionLocal, acquire_sqlite_write_lock, release_sqlite_write_lock
from .audit import append_audit

MAGIC = b"VMBK01"  # Legacy one-shot AES-GCM format; retained for restore compatibility.
MAGIC_STREAM = b"VMBK02"  # Chunked AES-GCM format to avoid loading whole backups into RAM.
MAX_ARCHIVE_BYTES = 20 * 1024 * 1024 * 1024
MAX_EXTRACTED_BYTES = 50 * 1024 * 1024 * 1024
MAX_BACKUP_FILES = 250_000
MAX_MANIFEST_BYTES = 32 * 1024 * 1024
CHUNK_BYTES = 1024 * 1024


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


def _pg_ssl_options(parsed, connection_options: dict[str, object] | None = None) -> tuple[str | None, str | None]:
    """Apply Vet med's TLS policy to SQLAlchemy's effective libpq options."""
    connection_options = connection_options or {}
    raw_hosts = connection_options.get("host", parsed.host)
    if isinstance(raw_hosts, (tuple, list)):
        hosts = [str(item).strip().lower() for item in raw_hosts if str(item).strip()]
    elif raw_hosts:
        hosts = [part.strip().lower() for part in str(raw_hosts).split(",") if part.strip()]
    else:
        hosts = []
    loopback_hosts = {"localhost", "127.0.0.1", "::1"}
    # Unknown or absent hosts are treated as remote: never silently weaken TLS.
    loopback = bool(hosts) and all(host in loopback_hosts for host in hosts)

    query = dict(parsed.query)
    configured_mode = str(query.get("sslmode") or connection_options.get("sslmode") or "").strip().lower()
    root_cert = str(
        query.get("sslrootcert")
        or connection_options.get("sslrootcert")
        or os.getenv("VETMED_DATABASE_SSL_ROOT_CERT", "")
    ).strip()

    if loopback:
        # The Windows installer binds its dedicated PostgreSQL instance to
        # loopback. Preserve libpq defaults unless the operator set a mode.
        mode = configured_mode or None
        if mode in {"verify-ca", "verify-full"} and not root_cert:
            raise RuntimeError("PostgreSQL TLS verification requires a trusted CA file.")
        if root_cert and not Path(root_cert).expanduser().is_file():
            raise RuntimeError(f"PostgreSQL trusted CA file does not exist: {root_cert}")
        return mode, str(Path(root_cert).expanduser().resolve()) if root_cert else None

    if configured_mode != "verify-full":
        raise RuntimeError(
            "Remote PostgreSQL backup/restore requires sslmode=verify-full; weaker or missing SSL modes are refused."
        )
    if not root_cert:
        raise RuntimeError(
            "Remote PostgreSQL backup/restore requires sslrootcert or VETMED_DATABASE_SSL_ROOT_CERT."
        )
    cert_path = Path(root_cert).expanduser()
    if not cert_path.is_file():
        raise RuntimeError(f"PostgreSQL trusted CA file does not exist: {cert_path}")
    return "verify-full", str(cert_path.resolve())


def pg_connect_options(url: str) -> dict[str, object]:
    """Return SQLAlchemy's complete effective psycopg/libpq connection options."""
    parsed = make_url(url)
    if parsed.get_backend_name() != "postgresql":
        raise ValueError("Not a PostgreSQL URL")
    _args, options = PGDialect_psycopg().create_connect_args(parsed)
    options = dict(options)
    sslmode, root_cert = _pg_ssl_options(parsed, options)
    if sslmode:
        options["sslmode"] = sslmode
    else:
        options.pop("sslmode", None)
    if root_cert:
        options["sslrootcert"] = root_cert
    else:
        options.pop("sslrootcert", None)
    # SQLAlchemy can expose repeated URL query values as tuples.
    for key in ("host", "hostaddr", "port"):
        value = options.get(key)
        if isinstance(value, (tuple, list)):
            options[key] = ",".join(str(item) for item in value)
    return options


def pg_env(url: str) -> tuple[list[str], dict[str, str]]:
    """Build pg_dump/pg_restore conninfo without leaking secrets into argv."""
    from psycopg.conninfo import make_conninfo
    from psycopg.pq import Conninfo

    options = pg_connect_options(url)
    env = os.environ.copy()
    password = options.pop("password", None)
    if password is not None:
        if "service" in options or env.get("PGSERVICE"):
            raise ValueError("For PostgreSQL backups using a service, configure the password in the service or a passfile")
        env["PGPASSWORD"] = str(password)

    option_metadata = {
        item.keyword.decode("ascii"): item.dispchar
        for item in Conninfo.parse(b"")
    }
    unsupported = set(options) - set(option_metadata)
    if unsupported:
        raise ValueError(
            "PostgreSQL backup URL contains unsupported libpq options: "
            + ", ".join(sorted(unsupported))
        )
    secret_options = {
        key for key, display in option_metadata.items() if display == b"*"
    } | {"scram_client_key", "scram_server_key"}
    if secret_options.intersection(options):
        raise ValueError("Configure PostgreSQL TLS key passwords and other libpq secrets in a service file for backups")

    conninfo = make_conninfo(**options) or "postgresql://"
    return ["--dbname", conninfo], env


def pg_connection_string(url: str) -> str:
    """Return complete psycopg conninfo, preserving all SQLAlchemy URL options."""
    from psycopg.conninfo import make_conninfo

    return make_conninfo(**pg_connect_options(url))


def dump_database(folder: Path, database_url: str) -> tuple[str, str]:
    parsed = make_url(database_url)
    if parsed.get_backend_name() == "postgresql":
        if not shutil.which("pg_dump"):
            raise RuntimeError("pg_dump is unavailable. Install PostgreSQL command-line tools on the server PC.")
        args, env = pg_env(database_url)
        target = folder / "database.dump"
        command = ["pg_dump", *args, "--format=custom", "--no-owner", "--file", str(target)]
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
    if len(manifest_files) > MAX_BACKUP_FILES:
        raise ValueError(
            f"Backup contains more than the maximum supported {MAX_BACKUP_FILES:,} files"
        )
    manifest = {
        "format": "VetMedBackup",
        "version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "files": manifest_files,
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    # The archive is plaintext until AES-GCM encryption completes. Keep it
    # inside the protected staging directory, never the shared OS temp folder.
    with tempfile.NamedTemporaryFile(suffix=".tar.gz", dir=folder.parent, delete=False) as temp_tar:
        tar_path = Path(temp_tar.name)
    temp_output: Path | None = None
    try:
        with tarfile.open(tar_path, "w:gz") as archive:
            for path in folder.rglob("*"):
                archive.add(path, arcname=path.relative_to(folder).as_posix(), recursive=False)
        tar_size = tar_path.stat().st_size
        if tar_size > MAX_ARCHIVE_BYTES:
            raise ValueError("Backup archive exceeds the configured maximum size")
        salt = os.urandom(16)
        nonce = os.urandom(12)
        key = derive_key(passphrase, salt)
        output.parent.mkdir(parents=True, exist_ok=True)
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
    with tarfile.open(tar_path, "r|gz") as archive:
        member_count = 0
        for member in archive:
            member_count += 1
            if member_count > MAX_BACKUP_FILES + 1:
                raise ValueError("Backup archive contains too many files and directories")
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
            if name.as_posix() == "manifest.json" and member.size > MAX_MANIFEST_BYTES:
                raise ValueError("Backup manifest exceeds the configured metadata memory limit")
            total_size += member.size
            if member.size < 0 or total_size > MAX_EXTRACTED_BYTES:
                raise ValueError("Backup expands beyond the configured extraction limit")
            if name.name == "manifest.json" and member.size > MAX_MANIFEST_BYTES:
                raise ValueError("Backup manifest exceeds the configured metadata memory limit")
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
    manifest_size = manifest_path.stat().st_size
    if manifest_size > MAX_MANIFEST_BYTES:
        raise ValueError("Backup manifest exceeds the configured metadata memory limit")
    with manifest_path.open("rb") as manifest_stream:
        manifest_bytes = manifest_stream.read(MAX_MANIFEST_BYTES + 1)
    if len(manifest_bytes) > MAX_MANIFEST_BYTES:
        raise ValueError("Backup manifest exceeds the configured metadata memory limit")
    manifest = json.loads(manifest_bytes)
    if manifest.get("format") != "VetMedBackup" or manifest.get("version") != 1:
        raise ValueError("Unsupported backup manifest")
    files = manifest.get("files")
    if not isinstance(files, list):
        raise ValueError("Invalid backup manifest file list")
    if len(files) > MAX_BACKUP_FILES:
        raise ValueError("Backup manifest contains too many files")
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
    if parsed.get_backend_name() == "sqlite":
        acquire_sqlite_write_lock()
        try:
            yield
        finally:
            release_sqlite_write_lock()
        return
    if parsed.get_backend_name() != "postgresql":
        raise RuntimeError("Coordinated backup locks support only PostgreSQL and local SQLite.")
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("psycopg is required for coordinated PostgreSQL backup") from exc
    with psycopg.connect(**pg_connect_options(database_url)) as connection:
        connection.execute("SELECT pg_advisory_lock(812734893)")
        try:
            yield
        finally:
            connection.execute("SELECT pg_advisory_unlock(812734893)")


@contextmanager
def coordinated_file_mutation_lock(database_url: str):
    """Hold a shared session-level lock until every file mutation has finished.

    The transaction-level shared lock in request sessions ends at COMMIT, but
    file replacement/deletion often happens immediately after that commit.
    This separate connection keeps backups from snapshotting in that gap.
    It uses the same advisory-lock key as coordinated_backup_lock.
    """
    parsed = make_url(database_url)
    if parsed.get_backend_name() == "sqlite":
        acquire_sqlite_write_lock()
        try:
            yield
        finally:
            release_sqlite_write_lock()
        return
    if parsed.get_backend_name() != "postgresql":
        raise RuntimeError("Coordinated backup locks support only PostgreSQL and local SQLite.")
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("psycopg is required for coordinated file mutation") from exc
    with psycopg.connect(**pg_connect_options(database_url)) as connection:
        connection.execute("SELECT pg_advisory_lock_shared(812734893)")
        try:
            yield
        finally:
            connection.execute("SELECT pg_advisory_unlock_shared(812734893)")


@contextmanager
def coordinated_restore_lock(database_url: str):
    """Take the maintenance lock and refuse restore while any other DB session exists."""
    parsed = make_url(database_url)
    if parsed.get_backend_name() == "sqlite":
        acquire_sqlite_write_lock()
        try:
            yield
        finally:
            release_sqlite_write_lock()
        return
    if parsed.get_backend_name() != "postgresql":
        raise RuntimeError("Coordinated backup locks support only PostgreSQL and local SQLite.")
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("psycopg is required for coordinated PostgreSQL restore") from exc
    with psycopg.connect(**pg_connect_options(database_url)) as connection:
        connection.execute("SELECT pg_advisory_lock(812734893)")
        try:
            active_sessions = connection.execute(
                """
                SELECT pid, usename, application_name, state
                FROM pg_stat_activity
                WHERE datname = current_database()
                  AND pid <> pg_backend_pid()
                  AND backend_type = 'client backend'
                ORDER BY pid
                """
            ).fetchall()
            if active_sessions:
                summaries = [
                    f"pid={row[0]}, user={row[1]}, application={row[2]}, state={row[3]}"
                    for row in active_sessions[:10]
                ]
                raise RuntimeError(
                    "PostgreSQL restore requires an offline database with no other client sessions. "
                    "Stop the Vet med API and close all other database clients, then retry. "
                    + "; ".join(summaries)
                )
            yield
        finally:
            connection.execute("SELECT pg_advisory_unlock(812734893)")


def create_backup(destination: Path, database_url: str, data_dir: Path, passphrase: str) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    output = destination / f"VetMed_{timestamp}.vmbak"
    data_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vetmed-backup-", dir=data_dir) as temp:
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


def _restore_backup_unlocked(path: Path, database_url: str, data_dir: Path, passphrase: str, confirm: bool) -> None:
    if not confirm:
        raise RuntimeError("Restore is destructive. Supply --confirm-destructive after stopping the API and verifying the target.")
    parsed = make_url(database_url)
    data_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vetmed-restore-", dir=data_dir) as temp:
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
            subprocess.run(["pg_dump", *args, "--format=custom", "--no-owner", "--file", str(db_backup)], env=env, check=True)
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
                subprocess.run(["pg_restore", *args, "--clean", "--if-exists", "--exit-on-error", "--no-owner", str(payload / info["database_file"])], env=env, check=True)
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
                    subprocess.run(["pg_restore", *args, "--clean", "--if-exists", "--exit-on-error", "--no-owner", str(db_backup)], env=env, check=True)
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



def restore_backup(path: Path, database_url: str, data_dir: Path, passphrase: str, confirm: bool) -> None:
    """Restore only when the PostgreSQL database is offline and maintenance lock is exclusive."""
    if not confirm:
        raise RuntimeError("Restore is destructive. Supply --confirm-destructive after stopping the API and verifying the target.")
    with coordinated_restore_lock(database_url):
        _restore_backup_unlocked(path, database_url, data_dir, passphrase, confirm)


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


def main() -> None:
    parser = argparse.ArgumentParser(description="Encrypted Vet med backup/verify/restore")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create")
    create.add_argument("--destination", type=Path, required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("--file", type=Path, required=True)
    restore = sub.add_parser("restore")
    restore.add_argument("--file", type=Path, required=True)
    restore.add_argument("--confirm-destructive", action="store_true")
    args = parser.parse_args()
    first = getpass.getpass("Backup passphrase (minimum 16 characters): ")
    if args.command == "create":
        second = getpass.getpass("Confirm backup passphrase: ")
        if first != second: raise SystemExit("Passphrases do not match")
        result = create_backup(args.destination, DATABASE_URL, DATA_DIR, first)
        record_backup_audit("BACKUP_CREATE", result)
        print(f"Encrypted backup created: {result}")
    elif args.command == "verify":
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="vetmed-verify-", dir=DATA_DIR) as temp:
            manifest = decrypt_backup(args.file, first, Path(temp))
        record_backup_audit("BACKUP_VERIFY", args.file)
        print(f"Backup valid. Created: {manifest['created_at']}; files: {len(manifest['files'])}")
    elif args.command == "restore":
        restore_backup(args.file, DATABASE_URL, DATA_DIR, first, args.confirm_destructive)
        record_backup_audit("BACKUP_RESTORE", args.file)


if __name__ == "__main__":
    main()
