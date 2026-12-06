from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

_FILENAME_PATTERN = re.compile(r"VetMed_[0-9]{8}_[0-9]{6}_[0-9]{6}\.vmbak\Z")
_BUCKET_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]\Z")


class BackupArchiveError(RuntimeError):
    """A remote backup archive operation failed without exposing credentials."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class S3CompatibleBackupStore:
    """Private S3-compatible archive store; compatible with Cloudflare R2.

    The archive itself remains VMBK02 encrypted before it reaches this store.
    Credentials are loaded only by the server process and are never returned
    through API responses or written to application logs.
    """

    def __init__(
        self,
        *,
        endpoint_url: str,
        bucket: str,
        access_key_id: str,
        secret_access_key: str,
        region: str = "auto",
        prefix: str = "vetmed-backups",
        client=None,
    ):
        parsed = urlsplit((endpoint_url or "").strip())
        try:
            parsed.port
        except ValueError:
            raise ValueError("Backup S3 endpoint has an invalid port") from None
        if (
            parsed.scheme.lower() != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Backup S3 endpoint must be a valid HTTPS origin")
        if not _BUCKET_PATTERN.fullmatch(bucket or ""):
            raise ValueError("Backup S3 bucket name is invalid")
        if not access_key_id or not secret_access_key:
            raise ValueError("Backup S3 access credentials are required")
        clean_prefix = (prefix or "").strip().strip("/")
        if (
            not clean_prefix
            or "\\" in clean_prefix
            or "\x00" in clean_prefix
            or any(part in {"", ".", ".."} for part in clean_prefix.split("/"))
        ):
            raise ValueError("Backup S3 prefix is invalid")

        self.endpoint_url = f"https://{parsed.netloc}"
        self.bucket = bucket
        self.prefix = clean_prefix + "/"
        self.region = region or "auto"
        self.access_key_id = access_key_id
        self.secret_access_key = secret_access_key
        self._client = client

    def _client_instance(self):
        if self._client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError as exc:
                raise BackupArchiveError("boto3 is required for S3-compatible backup storage") from exc
            self._client = boto3.client(
                service_name="s3",
                endpoint_url=self.endpoint_url,
                aws_access_key_id=self.access_key_id,
                aws_secret_access_key=self.secret_access_key,
                region_name=self.region,
                config=Config(
                    signature_version="s3v4",
                    connect_timeout=10,
                    read_timeout=120,
                    retries={"max_attempts": 5, "mode": "standard"},
                    s3={"addressing_style": "path"},
                ),
            )
        return self._client

    def _key(self, filename: str) -> str:
        if not isinstance(filename, str) or not _FILENAME_PATTERN.fullmatch(filename):
            raise ValueError("Invalid backup filename")
        return self.prefix + filename

    @property
    def destination(self) -> str:
        return f"s3://{self.bucket}/{self.prefix}"

    def check_read_health(self) -> None:
        try:
            client = self._client_instance()
            client.head_bucket(Bucket=self.bucket)
            client.list_objects_v2(Bucket=self.bucket, Prefix=self.prefix, MaxKeys=1)
        except Exception:
            raise BackupArchiveError(
                "The configured backup bucket is unavailable or list access was denied"
            ) from None

    def check_write_health(self) -> None:
        self.check_read_health()
        client = self._client_instance()
        key = self.prefix + ".vetmed-healthcheck-" + uuid.uuid4().hex
        created = False
        try:
            client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=b"vetmed-backup-storage-healthcheck",
                ContentType="application/octet-stream",
            )
            created = True
            client.delete_object(Bucket=self.bucket, Key=key)
            created = False
        except Exception:
            if created:
                try:
                    client.delete_object(Bucket=self.bucket, Key=key)
                except Exception:
                    pass
            raise BackupArchiveError(
                "The configured backup bucket lacks required write or delete permissions"
            ) from None

    def check_health(self) -> None:
        """Backward-compatible full write/read/delete check."""
        self.check_write_health()

    def list_backups(self) -> list[dict]:
        try:
            client = self._client_instance()
            paginator = client.get_paginator("list_objects_v2")
            items = []
            for page in paginator.paginate(Bucket=self.bucket, Prefix=self.prefix):
                for item in page.get("Contents", []):
                    key = item.get("Key", "")
                    if not isinstance(key, str) or not key.startswith(self.prefix):
                        continue
                    filename = key[len(self.prefix):]
                    if not _FILENAME_PATTERN.fullmatch(filename):
                        continue
                    modified = item.get("LastModified")
                    if not isinstance(modified, datetime):
                        modified = datetime.fromtimestamp(0, timezone.utc)
                    elif modified.tzinfo is None:
                        modified = modified.replace(tzinfo=timezone.utc)
                    items.append({
                        "filename": filename,
                        "size_bytes": int(item.get("Size", 0)),
                        "modified_at": modified.astimezone(timezone.utc),
                    })
            items.sort(key=lambda row: row["modified_at"], reverse=True)
            return items
        except BackupArchiveError:
            raise
        except Exception:
            raise BackupArchiveError("Could not list encrypted backup archives from remote storage") from None

    def upload_file(self, source: Path) -> dict:
        source = Path(source)
        if source.is_symlink() or not source.is_file():
            raise ValueError("Backup source file is unavailable or unsafe")
        filename = source.name
        key = self._key(filename)
        digest = _sha256(source)
        try:
            self._client_instance().upload_file(
                str(source),
                self.bucket,
                key,
                ExtraArgs={
                    "ContentType": "application/octet-stream",
                    "Metadata": {"sha256": digest},
                },
            )
            head = self._client_instance().head_object(Bucket=self.bucket, Key=key)
            if int(head.get("ContentLength", -1)) != source.stat().st_size:
                raise BackupArchiveError("Remote backup size does not match the uploaded archive")
            remote_digest = (head.get("Metadata") or {}).get("sha256")
            if remote_digest and remote_digest.lower() != digest:
                raise BackupArchiveError("Remote backup checksum does not match the uploaded archive")
            modified = head.get("LastModified") or datetime.now(timezone.utc)
            if modified.tzinfo is None:
                modified = modified.replace(tzinfo=timezone.utc)
            return {
                "filename": filename,
                "size_bytes": source.stat().st_size,
                "sha256": digest,
                "modified_at": modified.astimezone(timezone.utc),
            }
        except BackupArchiveError:
            raise
        except Exception:
            raise BackupArchiveError("Could not upload the encrypted backup archive to remote storage") from None

    def download_file(self, filename: str, destination: Path) -> dict:
        key = self._key(filename)
        destination = Path(destination)
        if destination.exists() or destination.is_symlink():
            raise ValueError("Backup download destination already exists")
        try:
            client = self._client_instance()
            head = client.head_object(Bucket=self.bucket, Key=key)
            destination.parent.mkdir(parents=True, exist_ok=True)
            client.download_file(self.bucket, key, str(destination))
            if not destination.is_file() or destination.is_symlink():
                raise BackupArchiveError("Remote backup download did not create a regular file")
            expected_size = int(head.get("ContentLength", -1))
            if destination.stat().st_size != expected_size:
                destination.unlink(missing_ok=True)
                raise BackupArchiveError("Downloaded backup size does not match remote metadata")
            expected_digest = (head.get("Metadata") or {}).get("sha256")
            digest = _sha256(destination)
            if expected_digest and digest.lower() != expected_digest.lower():
                destination.unlink(missing_ok=True)
                raise BackupArchiveError("Downloaded backup checksum does not match remote metadata")
            modified = head.get("LastModified") or datetime.now(timezone.utc)
            if modified.tzinfo is None:
                modified = modified.replace(tzinfo=timezone.utc)
            return {
                "filename": filename,
                "size_bytes": expected_size,
                "sha256": digest,
                "modified_at": modified.astimezone(timezone.utc),
            }
        except BackupArchiveError:
            raise
        except Exception:
            destination.unlink(missing_ok=True)
            raise BackupArchiveError("Could not download the encrypted backup archive from remote storage") from None

    def delete(self, filename: str) -> None:
        key = self._key(filename)
        try:
            self._client_instance().delete_object(Bucket=self.bucket, Key=key)
        except Exception:
            raise BackupArchiveError("Could not delete the remote backup archive") from None



_SUPABASE_ARCHIVE_FILENAME = re.compile(
    r"VetMed_[0-9]{8}_[0-9]{6}_[0-9]{6}\.vmbak\Z"
)
_SUPABASE_ARCHIVE_PART = re.compile(r"[0-9]{8}\.part\Z")
_SUPABASE_ARCHIVE_CHUNK_BYTES = 8 * 1024 * 1024
_SUPABASE_ARCHIVE_MAX_FILE_BYTES = 512 * 1024 * 1024
_SUPABASE_ARCHIVE_MAX_TOTAL_BYTES = 768 * 1024 * 1024
_SUPABASE_ARCHIVE_MANIFEST = "manifest.json"
_SUPABASE_ARCHIVE_FORMAT = "vetmed-supabase-archive-v1"


class SupabaseBackupArchiveStore:
    """Temporary encrypted-archive store using a dedicated private Supabase bucket.

    Archives are split into <=8 MiB objects to stay below the 50 MiB Free-plan
    global upload ceiling. A manifest is written last, so incomplete uploads are
    never listed as usable backups. The encrypted VMBK02 payload is unchanged.
    """

    def __init__(self, *, storage_backend, database_url: str, bucket: str):
        if getattr(storage_backend, "backend_name", None) != "supabase":
            raise ValueError("Temporary Supabase archive storage requires the Supabase file backend")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket or ""):
            raise ValueError("Supabase archive bucket name is invalid")
        self.storage = storage_backend
        self.database_url = database_url
        self.bucket = bucket
        self.destination = f"supabase://{bucket}"

    @staticmethod
    def _filename(filename: str) -> str:
        if not isinstance(filename, str) or not _SUPABASE_ARCHIVE_FILENAME.fullmatch(filename):
            raise ValueError("Invalid backup filename")
        return filename

    def _key(self, filename: str, child: str) -> str:
        filename = self._filename(filename)
        if child != _SUPABASE_ARCHIVE_MANIFEST and not _SUPABASE_ARCHIVE_PART.fullmatch(child):
            raise ValueError("Invalid Supabase archive object key")
        return f"{filename}/{child}"

    def _object_path(self, key: str) -> str:
        parts = key.split("/")
        if len(parts) != 2:
            raise ValueError("Invalid Supabase archive object key")
        encoded = "/".join(quote(part, safe="") for part in parts)
        return f"/storage/v1/object/{quote(self.bucket, safe='')}/{encoded}"

    def _put(self, key: str, content: bytes, content_type: str = "application/octet-stream") -> None:
        self.storage._request(
            "POST",
            self._object_path(key),
            body=content,
            content_type=content_type,
            extra_headers={"x-upsert": "false"},
        )

    def _get(self, key: str) -> bytes:
        path = self._object_path(key).replace(
            "/storage/v1/object/", "/storage/v1/object/authenticated/", 1
        )
        return self.storage._request("GET", path)

    def _delete_keys(self, keys: list[str]) -> None:
        if not keys:
            return
        path = f"/storage/v1/object/{quote(self.bucket, safe='')}"
        for start in range(0, len(keys), 100):
            batch = keys[start:start + 100]
            self.storage._request(
                "DELETE",
                path,
                body=json.dumps({"prefixes": batch}).encode("utf-8"),
                content_type="application/json",
            )

    def _query(self, sql: str, params=()):
        from .backup_tool import pg_connection_string
        try:
            import psycopg
            with psycopg.connect(pg_connection_string(self.database_url)) as connection:
                return connection.execute(sql, params).fetchall()
        except Exception:
            raise BackupArchiveError(
                "Could not read temporary Supabase archive metadata"
            ) from None

    def _storage_used_bytes(self) -> int:
        rows = self._query(
            "SELECT COALESCE(SUM((metadata->>'size')::bigint), 0)::bigint "
            "FROM storage.objects"
        )
        return int(rows[0][0] or 0)

    def _keys_for_archive(self, filename: str) -> list[str]:
        filename = self._filename(filename)
        rows = self._query(
            "SELECT name FROM storage.objects "
            "WHERE bucket_id = %s AND name LIKE %s ORDER BY name",
            (self.bucket, filename + "/%"),
        )
        result = []
        for row in rows:
            name = row[0]
            if not isinstance(name, str) or not name.startswith(filename + "/"):
                continue
            child = name[len(filename) + 1:]
            if child == _SUPABASE_ARCHIVE_MANIFEST or _SUPABASE_ARCHIVE_PART.fullmatch(child):
                result.append(name)
        return result

    def check_read_health(self) -> None:
        try:
            response = self.storage._request("GET", "/storage/v1/bucket")
            buckets = json.loads(response.decode("utf-8"))
            found = next(
                (item for item in buckets if isinstance(item, dict) and item.get("id") == self.bucket),
                None,
            )
            if not found or found.get("public") is not False:
                raise BackupArchiveError(
                    "The temporary Supabase archive bucket is missing or is not private"
                )
            limit = found.get("file_size_limit")
            if not isinstance(limit, int) or limit < _SUPABASE_ARCHIVE_CHUNK_BYTES:
                raise BackupArchiveError(
                    "The Supabase archive bucket must allow at least 8 MiB per object"
                )
            self._query("SELECT 1")
        except BackupArchiveError:
            raise
        except Exception:
            raise BackupArchiveError(
                "The temporary Supabase archive bucket is unavailable"
            ) from None

    def check_write_health(self) -> None:
        self.check_read_health()
        key = ".vetmed-healthcheck-" + uuid.uuid4().hex
        created = False
        try:
            # A one-byte object proves that service-role upload and delete are usable.
            self.storage._request(
                "POST",
                f"/storage/v1/object/{quote(self.bucket, safe='')}/{quote(key, safe='')}",
                body=b"1",
                content_type="application/octet-stream",
                extra_headers={"x-upsert": "false"},
            )
            created = True
            self._delete_keys([key])
            created = False
        except Exception:
            if created:
                try:
                    self._delete_keys([key])
                except Exception:
                    pass
            raise BackupArchiveError(
                "The temporary Supabase archive bucket lacks upload or delete permission"
            ) from None

    def check_health(self) -> None:
        self.check_write_health()

    def list_backups(self) -> list[dict]:
        self.check_read_health()
        rows = self._query(
            "SELECT name, COALESCE((metadata->>'size')::bigint, 0)::bigint, updated_at "
            "FROM storage.objects WHERE bucket_id = %s "
            "AND name ~ '^VetMed_[0-9]{8}_[0-9]{6}_[0-9]{6}\\.vmbak/(manifest\\.json|[0-9]{8}\\.part)$' "
            "ORDER BY name",
            (self.bucket,),
        )
        grouped: dict[str, dict] = {}
        for name, size_bytes, updated_at in rows:
            if not isinstance(name, str) or "/" not in name:
                continue
            filename, child = name.split("/", 1)
            if not _SUPABASE_ARCHIVE_FILENAME.fullmatch(filename):
                continue
            item = grouped.setdefault(filename, {
                "filename": filename,
                "size_bytes": 0,
                "modified_at": updated_at or datetime.fromtimestamp(0, timezone.utc),
                "has_manifest": False,
            })
            if child == _SUPABASE_ARCHIVE_MANIFEST:
                item["has_manifest"] = True
                if updated_at:
                    item["modified_at"] = updated_at
            elif _SUPABASE_ARCHIVE_PART.fullmatch(child):
                item["size_bytes"] += int(size_bytes or 0)
        items = [
            {key: value for key, value in item.items() if key != "has_manifest"}
            for item in grouped.values() if item["has_manifest"]
        ]
        for item in items:
            modified = item["modified_at"]
            if modified.tzinfo is None:
                item["modified_at"] = modified.replace(tzinfo=timezone.utc)
            else:
                item["modified_at"] = modified.astimezone(timezone.utc)
        items.sort(key=lambda item: item["modified_at"], reverse=True)
        return items

    def upload_file(self, source: Path) -> dict:
        source = Path(source)
        if source.is_symlink() or not source.is_file():
            raise ValueError("Backup source file is unavailable or unsafe")
        filename = self._filename(source.name)
        file_size = source.stat().st_size
        if file_size <= 0 or file_size > _SUPABASE_ARCHIVE_MAX_FILE_BYTES:
            raise BackupArchiveError(
                "Temporary Supabase archives are limited to 512 MiB per backup"
            )
        self.check_write_health()
        used = self._storage_used_bytes()
        if used + file_size > _SUPABASE_ARCHIVE_MAX_TOTAL_BYTES:
            raise BackupArchiveError(
                "Temporary Supabase backup storage reached its 768 MiB safety cap; configure R2 before creating more archives"
            )
        if self._keys_for_archive(filename):
            raise BackupArchiveError("A Supabase backup with this filename already exists")

        whole_digest = hashlib.sha256()
        chunk_entries = []
        uploaded_keys = []
        try:
            with source.open("rb") as stream:
                index = 0
                while True:
                    chunk = stream.read(_SUPABASE_ARCHIVE_CHUNK_BYTES)
                    if not chunk:
                        break
                    if index > 99999999:
                        raise BackupArchiveError("Supabase backup has too many chunks")
                    child = f"{index:08d}.part"
                    chunk_hash = hashlib.sha256(chunk).hexdigest()
                    whole_digest.update(chunk)
                    key = self._key(filename, child)
                    self._put(key, chunk)
                    uploaded_keys.append(key)
                    chunk_entries.append({
                        "name": child,
                        "size_bytes": len(chunk),
                        "sha256": chunk_hash,
                    })
                    index += 1
            if not chunk_entries:
                raise BackupArchiveError("Encrypted backup archive is empty")
            manifest = {
                "format": _SUPABASE_ARCHIVE_FORMAT,
                "version": 1,
                "filename": filename,
                "size_bytes": file_size,
                "chunk_size_bytes": _SUPABASE_ARCHIVE_CHUNK_BYTES,
                "sha256": whole_digest.hexdigest(),
                "chunks": chunk_entries,
            }
            manifest_key = self._key(filename, _SUPABASE_ARCHIVE_MANIFEST)
            uploaded_keys.append(manifest_key)
            self._put(
                manifest_key,
                json.dumps(manifest, separators=(",", ":"), sort_keys=True).encode("utf-8"),
                "application/json",
            )
            modified = datetime.now(timezone.utc)
            return {
                "filename": filename,
                "size_bytes": file_size,
                "sha256": manifest["sha256"],
                "modified_at": modified,
            }
        except Exception as exc:
            try:
                self._delete_keys(uploaded_keys)
            except Exception:
                pass
            if isinstance(exc, (ValueError, BackupArchiveError)):
                raise
            raise BackupArchiveError(
                "Could not upload the encrypted archive to temporary Supabase Storage"
            ) from None

    def download_file(self, filename: str, destination: Path) -> dict:
        filename = self._filename(filename)
        destination = Path(destination)
        if destination.exists() or destination.is_symlink():
            raise ValueError("Backup download destination already exists")
        manifest_key = self._key(filename, _SUPABASE_ARCHIVE_MANIFEST)
        temp_path = None
        try:
            raw_manifest = self._get(manifest_key)
            manifest = json.loads(raw_manifest.decode("utf-8"))
            if (
                not isinstance(manifest, dict)
                or manifest.get("format") != _SUPABASE_ARCHIVE_FORMAT
                or manifest.get("version") != 1
                or manifest.get("filename") != filename
                or not isinstance(manifest.get("size_bytes"), int)
                or not 0 < manifest["size_bytes"] <= _SUPABASE_ARCHIVE_MAX_FILE_BYTES
                or not isinstance(manifest.get("chunks"), list)
                or not manifest["chunks"]
                or len(manifest["chunks"]) > 65536
                or not re.fullmatch(r"[0-9a-f]{64}", str(manifest.get("sha256", "")))
            ):
                raise BackupArchiveError("Temporary Supabase archive manifest is invalid")

            destination.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(
                prefix=".vetmed-archive-download-", suffix=".part", dir=destination.parent
            )
            temp_path = Path(temp_name)
            whole_digest = hashlib.sha256()
            total_bytes = 0
            with os.fdopen(fd, "wb") as output:
                for index, entry in enumerate(manifest["chunks"]):
                    if (
                        not isinstance(entry, dict)
                        or entry.get("name") != f"{index:08d}.part"
                        or not isinstance(entry.get("size_bytes"), int)
                        or not 0 < entry["size_bytes"] <= _SUPABASE_ARCHIVE_CHUNK_BYTES
                        or not re.fullmatch(r"[0-9a-f]{64}", str(entry.get("sha256", "")))
                    ):
                        raise BackupArchiveError("Temporary Supabase archive chunk manifest is invalid")
                    chunk = self._get(self._key(filename, entry["name"]))
                    if len(chunk) != entry["size_bytes"]:
                        raise BackupArchiveError("Temporary Supabase backup chunk size mismatch")
                    if hashlib.sha256(chunk).hexdigest() != entry["sha256"]:
                        raise BackupArchiveError("Temporary Supabase backup chunk checksum mismatch")
                    output.write(chunk)
                    whole_digest.update(chunk)
                    total_bytes += len(chunk)
                output.flush()
                os.fsync(output.fileno())

            if total_bytes != manifest["size_bytes"]:
                raise BackupArchiveError("Temporary Supabase backup total size mismatch")
            digest = whole_digest.hexdigest()
            if digest != manifest["sha256"]:
                raise BackupArchiveError("Temporary Supabase backup whole-file checksum mismatch")
            if destination.exists() or destination.is_symlink():
                raise ValueError("Backup download destination already exists")
            os.replace(temp_path, destination)
            temp_path = None
            return {
                "filename": filename,
                "size_bytes": total_bytes,
                "sha256": digest,
                "modified_at": datetime.now(timezone.utc),
            }
        except (BackupArchiveError, ValueError):
            raise
        except Exception:
            raise BackupArchiveError(
                "Could not download or reconstruct the encrypted archive from temporary Supabase Storage"
            ) from None
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    def delete(self, filename: str) -> None:
        keys = self._keys_for_archive(filename)
        if not keys:
            raise BackupArchiveError("Temporary Supabase backup archive was not found")
        self._delete_keys(keys)
