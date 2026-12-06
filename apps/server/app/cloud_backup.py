from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from collections.abc import Callable

from sqlalchemy.engine import make_url

from .backup_tool import (
    coordinated_backup_lock,
    decrypt_backup,
    pack_backup,
    pg_env,
    MAX_EXTRACTED_BYTES,
)
from .storage import (
    BUCKET_CONFIGURATION, REQUIRED_BUCKETS, StorageError, _validate_object_name,
)

_STORAGE_MANIFEST_NAME = "supabase-storage-manifest.json"
_STORAGE_MANIFEST_FORMAT = "VetMedSupabaseStorageBackup"
_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}\Z")


def cloud_backup_tools_available() -> bool:
    """The hosted Cloud backup path requires PostgreSQL client tools for PG17."""
    versions = []
    for executable in ("pg_dump", "pg_restore"):
        if not shutil.which(executable):
            return False
        try:
            result = subprocess.run(
                [executable, "--version"], check=False, capture_output=True,
                text=True, timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        match = re.search(r"\(PostgreSQL\)\s+(\d+)", result.stdout or result.stderr)
        if result.returncode != 0 or not match:
            return False
        versions.append(int(match.group(1)))
    return all(version >= 17 for version in versions)


def _safe_key_parts(name: str) -> tuple[str, ...]:
    return tuple(_validate_object_name(name).split("/"))


def _object_file_path(root: Path, bucket: str, name: str) -> Path:
    if bucket not in REQUIRED_BUCKETS:
        raise ValueError("Backup contains an unapproved Supabase Storage bucket")
    parts = _safe_key_parts(name)
    base = root.resolve()
    target = (root / bucket / Path(*parts)).resolve()
    if target == base or base not in target.parents:
        raise ValueError("Supabase object path escapes the backup directory")
    return target


def _list_supabase_objects(storage_backend, database_url: str) -> list[dict]:
    list_objects = getattr(storage_backend, "list_objects", None)
    if not callable(list_objects):
        raise StorageError("Supabase Storage backend does not support safe object enumeration")
    objects = list_objects(database_url)
    seen: set[tuple[str, str]] = set()
    for item in objects:
        bucket = item.get("bucket")
        name = item.get("name")
        if bucket not in REQUIRED_BUCKETS:
            raise StorageError("Supabase Storage returned an unapproved bucket")
        try:
            _safe_key_parts(name)
        except ValueError:
            raise StorageError("Supabase Storage returned an unsafe object key") from None
        identity = (bucket, name)
        if identity in seen:
            raise StorageError("Supabase Storage returned a duplicate object key")
        seen.add(identity)
        size = item.get("size_bytes")
        if type(size) is not int or size < 0:
            raise StorageError("Supabase Storage returned invalid object size metadata")
        raw_content_type = item.get("content_type")
        if not isinstance(raw_content_type, str) or not raw_content_type:
            raise StorageError("Supabase Storage returned invalid object content type")
        policy = BUCKET_CONFIGURATION[bucket]
        content_type = raw_content_type.split(";", 1)[0].strip().lower()
        if size > policy["file_size_limit"]:
            raise StorageError("Supabase Storage returned an object above the bucket size limit")
        if content_type not in policy["allowed_mime_types"]:
            raise StorageError("Supabase Storage returned a disallowed object content type")
        item["content_type"] = content_type
    return objects


def _download_supabase_objects(storage_backend, database_url: str, payload: Path) -> dict:
    root = payload / "supabase-storage"
    root.mkdir(parents=True, exist_ok=True)
    objects = _list_supabase_objects(storage_backend, database_url)
    initial_fingerprint = [
        (item["bucket"], item["name"], item.get("object_id"), item.get("updated_at"), item["size_bytes"])
        for item in objects
    ]
    entries = []
    total_size = 0
    for item in objects:
        bucket = item["bucket"]
        name = item["name"]
        content = storage_backend.get(bucket, name)
        expected_size = item["size_bytes"]
        if len(content) != expected_size:
            raise RuntimeError(
                f"Supabase object size changed during backup: {bucket}/{name}"
            )
        total_size += len(content)
        if total_size > MAX_EXTRACTED_BYTES:
            raise RuntimeError("Supabase private Storage exceeds the maximum supported backup size")
        target = _object_file_path(root, bucket, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as destination:
            destination.write(content)
        entries.append({
            "bucket": bucket,
            "name": name,
            "content_type": item.get("content_type") or "application/octet-stream",
            "size_bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "file_path": target.relative_to(payload).as_posix(),
        })
    manifest = {
        "format": _STORAGE_MANIFEST_FORMAT,
        "version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "object_count": len(entries),
        "objects": entries,
    }
    final_objects = _list_supabase_objects(storage_backend, database_url)
    final_fingerprint = [
        (item["bucket"], item["name"], item.get("object_id"), item.get("updated_at"), item["size_bytes"])
        for item in final_objects
    ]
    if initial_fingerprint != final_fingerprint:
        raise RuntimeError(
            "Supabase Storage changed during backup. No snapshot was published; retry when uploads are idle."
        )
    (payload / _STORAGE_MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest


def _dump_supabase_public_schema(folder: Path, database_url: str) -> tuple[str, str]:
    parsed = make_url(database_url)
    if parsed.get_backend_name() != "postgresql":
        raise ValueError("Cloud backup requires a PostgreSQL database")
    if not cloud_backup_tools_available():
        raise RuntimeError("PostgreSQL 17 or newer pg_dump and pg_restore tools are required on the cloud API host")
    args, env = pg_env(database_url)
    target = folder / "database-public.dump"
    command = [
        "pg_dump", *args, "--dbname", parsed.database or "postgres",
        "--schema=public", "--format=custom", "--no-owner", "--file", str(target),
    ]
    subprocess.run(command, env=env, check=True, capture_output=True, text=True)
    return target.name, "postgresql"


def create_supabase_backup(
    destination: Path,
    database_url: str,
    passphrase: str,
    storage_backend,
) -> Path:
    """Create one encrypted snapshot of the app's public schema and private Storage files."""
    if getattr(storage_backend, "backend_name", None) != "supabase":
        raise ValueError("Supabase cloud backup requires the Supabase Storage backend")
    parsed = make_url(database_url)
    if parsed.get_backend_name() != "postgresql":
        raise ValueError("Supabase cloud backup requires PostgreSQL")
    health_check = getattr(storage_backend, "check_health", None)
    if callable(health_check):
        health_check()
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    output = destination / f"VetMed_{timestamp}.vmbak"
    with tempfile.TemporaryDirectory(prefix="vetmed-cloud-backup-") as temp:
        payload = Path(temp) / "payload"
        payload.mkdir()
        with coordinated_backup_lock(database_url):
            database_file, database_engine = _dump_supabase_public_schema(payload, database_url)
            storage_manifest = _download_supabase_objects(storage_backend, database_url, payload)
            info = {
                "database_file": database_file,
                "database_engine": database_engine,
                "database_scope": "public",
                "storage_backend": "supabase",
                "storage_object_count": storage_manifest["object_count"],
            }
            (payload / "backup-info.json").write_text(
                json.dumps(info, indent=2), encoding="utf-8"
            )
            pack_backup(passphrase, payload, output)
    return output


def _validated_supabase_manifest(payload: Path, outer_manifest: dict) -> list[dict]:
    manifest_path = payload / _STORAGE_MANIFEST_NAME
    if not manifest_path.is_file():
        raise RuntimeError("Cloud backup is missing its private Storage manifest")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (
        manifest.get("format") != _STORAGE_MANIFEST_FORMAT
        or manifest.get("version") != 1
        or not isinstance(manifest.get("objects"), list)
    ):
        raise RuntimeError("Unsupported cloud Storage backup manifest")
    if manifest.get("object_count") != len(manifest["objects"]):
        raise RuntimeError("Cloud Storage backup object count is inconsistent")
    outer_paths = {
        item.get("path") for item in outer_manifest.get("files", [])
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    }
    entries = []
    seen: set[tuple[str, str]] = set()
    for item in manifest["objects"]:
        if not isinstance(item, dict):
            raise RuntimeError("Cloud Storage backup contains an invalid object entry")
        bucket = item.get("bucket")
        name = item.get("name")
        content_type = item.get("content_type")
        size = item.get("size_bytes")
        digest = item.get("sha256")
        if bucket not in REQUIRED_BUCKETS or not isinstance(content_type, str) or not content_type:
            raise RuntimeError("Cloud Storage backup contains invalid object metadata")
        if type(size) is not int or size < 0:
            raise RuntimeError("Cloud Storage backup contains invalid size or checksum metadata")
        policy = BUCKET_CONFIGURATION[bucket]
        normalized_content_type = content_type.split(";", 1)[0].strip().lower()
        if size > policy["file_size_limit"] or normalized_content_type not in policy["allowed_mime_types"]:
            raise RuntimeError("Cloud Storage backup object exceeds its bucket MIME or size policy")
        try:
            _safe_key_parts(name)
        except ValueError:
            raise RuntimeError("Cloud Storage backup contains an unsafe object key") from None
        identity = (bucket, name)
        if identity in seen:
            raise RuntimeError("Cloud Storage backup contains duplicate object entries")
        seen.add(identity)
        if not isinstance(digest, str) or not _SHA256_PATTERN.fullmatch(digest):
            raise RuntimeError("Cloud Storage backup contains invalid size or checksum metadata")
        expected_path = f"supabase-storage/{bucket}/{name}"
        if item.get("file_path") != expected_path or expected_path not in outer_paths:
            raise RuntimeError("Cloud Storage backup object path is missing from the verified archive")
        object_path = _object_file_path(payload / "supabase-storage", bucket, name)
        if not object_path.is_file() or object_path.is_symlink():
            raise RuntimeError("Cloud Storage backup object file is missing")
        content_hash = hashlib.sha256()
        content_size = 0
        with object_path.open("rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                content_size += len(block)
                content_hash.update(block)
        if content_size != size or content_hash.hexdigest() != digest:
            raise RuntimeError("Cloud Storage backup object failed integrity verification")
        entries.append({**item, "content_type": normalized_content_type, "absolute_path": object_path})
    return entries


def _public_restore_entries(dump_path: Path) -> list[str]:
    if not cloud_backup_tools_available():
        raise RuntimeError("PostgreSQL 17 or newer pg_dump and pg_restore tools are required on the cloud API host")
    listing = subprocess.run(
        ["pg_restore", "--list", str(dump_path)],
        check=True, capture_output=True, text=True,
    )
    lines = listing.stdout.splitlines()
    unexpected_schemas = [
        line for line in lines
        if re.search(r"\bSCHEMA\s+-\s+", line) and not re.search(r"\bSCHEMA\s+-\s+public\b", line)
    ]
    if unexpected_schemas:
        raise RuntimeError("Cloud database backup includes schemas outside public; restore was refused")
    # Keep the existing Supabase-owned public schema and its grants in place.
    # The archive contains only objects from public, so dropping/recreating the
    # schema itself is unnecessary and could reset platform grants.
    selected = [
        line for line in lines
        if not re.search(r"\bSCHEMA\s+-\s+public\b", line)
    ]
    if not selected:
        raise RuntimeError("Cloud database backup contains no restorable public-schema objects")
    if not any(" TABLE " in f" {line} " or " TABLE DATA " in f" {line} " for line in selected):
        raise RuntimeError("Cloud database backup contains no application tables")
    return selected


def verify_supabase_backup_payload(payload: Path, outer_manifest: dict) -> int:
    """Validate cloud backup structure, database archive, and every Storage object."""
    info = json.loads((payload / "backup-info.json").read_text(encoding="utf-8"))
    if (
        info.get("database_engine") != "postgresql"
        or info.get("database_scope") != "public"
        or info.get("storage_backend") != "supabase"
    ):
        raise RuntimeError("Backup is not a supported Supabase cloud snapshot")
    database_file = info.get("database_file")
    if not isinstance(database_file, str) or PurePosixPath(database_file).name != database_file:
        raise RuntimeError("Cloud backup database filename is invalid")
    outer_paths = {
        item.get("path") for item in outer_manifest.get("files", [])
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    }
    if database_file not in outer_paths:
        raise RuntimeError("Cloud database dump is missing from the verified archive")
    dump_path = payload / database_file
    if not dump_path.is_file() or dump_path.is_symlink():
        raise RuntimeError("Cloud database dump file is missing")
    _public_restore_entries(dump_path)
    entries = _validated_supabase_manifest(payload, outer_manifest)
    if info.get("storage_object_count") != len(entries):
        raise RuntimeError("Cloud backup Storage object count does not match its manifest")
    return len(entries)


def _restore_public_schema(database_url: str, dump_path: Path) -> None:
    parsed = make_url(database_url)
    if parsed.get_backend_name() != "postgresql":
        raise ValueError("Cloud restore requires PostgreSQL")
    selected = _public_restore_entries(dump_path)
    list_path = dump_path.with_suffix(".restore-list.txt")
    list_path.write_text("\n".join(selected) + "\n", encoding="utf-8")
    args, env = pg_env(database_url)
    subprocess.run(
        [
            "pg_restore", *args, "--dbname", parsed.database or "postgres",
            "--clean", "--if-exists", "--exit-on-error", "--no-owner",
            "--single-transaction", "--use-list", str(list_path), str(dump_path),
        ],
        env=env, check=True, capture_output=True, text=True,
    )


def _reconcile_supabase_objects(storage_backend, database_url: str, entries: list[dict]) -> None:
    desired = {(item["bucket"], item["name"]) for item in entries}
    # Upload first. A failed transfer therefore leaves all old objects available;
    # callers can roll the whole restore back using the pre-restore encrypted copy.
    for item in entries:
        content = item["absolute_path"].read_bytes()
        storage_backend.put(
            item["bucket"], item["name"], content, item["content_type"], upsert=True
        )
    current = _list_supabase_objects(storage_backend, database_url)
    for item in current:
        identity = (item["bucket"], item["name"])
        if identity not in desired:
            storage_backend.delete(item["bucket"], item["name"])


def _apply_supabase_backup_payload(
    payload: Path,
    outer_manifest: dict,
    database_url: str,
    storage_backend,
) -> None:
    object_count = verify_supabase_backup_payload(payload, outer_manifest)
    info = json.loads((payload / "backup-info.json").read_text(encoding="utf-8"))
    dump_path = payload / info["database_file"]
    _restore_public_schema(database_url, dump_path)
    entries = _validated_supabase_manifest(payload, outer_manifest)
    if len(entries) != object_count:
        raise RuntimeError("Cloud Storage object count changed during restore preflight")
    _reconcile_supabase_objects(storage_backend, database_url, entries)


def restore_supabase_backup(
    path: Path,
    database_url: str,
    passphrase: str,
    confirm: bool,
    storage_backend,
    recovery_snapshot_callback: Callable[[Path], object] | None = None,
) -> Path:
    """Restore public app data plus private Storage files, keeping a rollback snapshot."""
    if not confirm:
        raise RuntimeError(
            "Cloud restore is destructive. Stop the API and pass --confirm-destructive."
        )
    if getattr(storage_backend, "backend_name", None) != "supabase":
        raise ValueError("Supabase cloud restore requires the Supabase Storage backend")
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise RuntimeError("Cloud backup file is unavailable or unsafe")
    # Reject a wrong passphrase, malformed dump, or damaged Storage manifest before
    # creating the rollback snapshot or touching the configured cloud database.
    with tempfile.TemporaryDirectory(prefix="vetmed-cloud-preflight-") as temp:
        preflight_manifest = decrypt_backup(path, passphrase, Path(temp))
        verify_supabase_backup_payload(Path(temp) / "payload", preflight_manifest)
    health_check = getattr(storage_backend, "check_health", None)
    if callable(health_check):
        health_check()
    # Capture the complete current cloud state before the destructive operation.
    recovery = create_supabase_backup(path.parent, database_url, passphrase, storage_backend)
    # For remote archives, persist the recovery snapshot to durable storage before
    # changing Supabase. If upload fails, abort while the live clinic data is intact.
    if recovery_snapshot_callback is not None:
        recovery_snapshot_callback(recovery)
    try:
        with coordinated_backup_lock(database_url):
            with tempfile.TemporaryDirectory(prefix="vetmed-cloud-restore-") as temp:
                manifest = decrypt_backup(path, passphrase, Path(temp))
                _apply_supabase_backup_payload(
                    Path(temp) / "payload", manifest, database_url, storage_backend
                )
    except Exception as restore_error:
        try:
            with coordinated_backup_lock(database_url):
                with tempfile.TemporaryDirectory(prefix="vetmed-cloud-rollback-") as temp:
                    recovery_manifest = decrypt_backup(recovery, passphrase, Path(temp))
                    _apply_supabase_backup_payload(
                        Path(temp) / "payload", recovery_manifest, database_url, storage_backend
                    )
        except Exception as rollback_error:
            raise RuntimeError(
                "Cloud restore failed and automatic rollback also failed. "
                f"Keep the encrypted pre-restore recovery file: {recovery.name}"
            ) from rollback_error
        raise RuntimeError(
            "Cloud restore failed. The previous database and private Storage objects were restored. "
            f"Keep the pre-restore recovery file: {recovery.name}"
        ) from restore_error
    return recovery
