from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from .config import DATA_DIR

ATTACHMENTS_BUCKET = "medical-attachments"
PROFILE_PHOTOS_BUCKET = "profile-photos"
USER_PROFILE_PHOTOS_BUCKET = "user-profile-photos"
BUCKET_CONFIGURATION = {
    ATTACHMENTS_BUCKET: {
        "file_size_limit": 25 * 1024 * 1024,
        "allowed_mime_types": frozenset({
            "application/pdf", "image/jpeg", "image/png", "image/webp",
            "text/plain", "text/csv",
        }),
    },
    PROFILE_PHOTOS_BUCKET: {
        "file_size_limit": 5 * 1024 * 1024,
        "allowed_mime_types": frozenset({"image/jpeg", "image/png", "image/webp"}),
    },
    USER_PROFILE_PHOTOS_BUCKET: {
        "file_size_limit": 5 * 1024 * 1024,
        "allowed_mime_types": frozenset({"image/jpeg", "image/png", "image/webp"}),
    },
}
REQUIRED_BUCKETS = frozenset(BUCKET_CONFIGURATION)
_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{number}" for number in range(1, 10)}
    | {f"LPT{number}" for number in range(1, 10)}
)


class StorageError(RuntimeError):
    """A storage operation failed without exposing provider credentials."""


class StorageObjectNotFound(StorageError):
    """A requested storage object does not exist."""


def _validate_object_name(name: str) -> str:
    """Validate a Storage object key while allowing safe nested folders."""
    if not isinstance(name, str) or not name or name.startswith("/") or "\\" in name or "\x00" in name:
        raise ValueError("Invalid storage object name")
    parts = name.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("Invalid storage object name")
    for part in parts:
        device_name = part.rstrip(" .").split(".", 1)[0].upper()
        if (
            ":" in part
            or part.endswith((" ", "."))
            or any(ord(character) < 32 for character in part)
            or device_name in _WINDOWS_RESERVED_NAMES
        ):
            raise ValueError("Storage object key is not safe on Windows")
    return name


class LocalFileStorage:
    """Local file storage used by the clinic LAN installation."""

    backend_name = "local"
    is_local = True

    def __init__(self, root: Path):
        self.root = Path(root)

    def _path(self, object_name: str) -> Path:
        name = _validate_object_name(object_name)
        self.root.mkdir(parents=True, exist_ok=True)
        root = self.root.resolve()
        target = (self.root / Path(*name.split("/"))).resolve()
        if target == root or root not in target.parents:
            raise ValueError("Invalid storage object path")
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def put(self, bucket: str, object_name: str, content: bytes, content_type: str) -> None:
        target = self._path(object_name)
        with target.open("xb") as destination:
            destination.write(content)

    def get(self, bucket: str, object_name: str) -> bytes:
        target = self._path(object_name)
        try:
            return target.read_bytes()
        except FileNotFoundError as exc:
            raise StorageObjectNotFound("Stored file not found") from exc

    def delete(self, bucket: str, object_name: str) -> None:
        self._path(object_name).unlink(missing_ok=True)

    def check_health(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(prefix=".vetmed-storage-check-", dir=self.root, delete=True):
            pass


class SupabaseStorage:
    """Private Supabase Storage access from the trusted FastAPI server only."""

    backend_name = "supabase"
    is_local = False

    def __init__(self, project_url: str, service_role_key: str, timeout: float = 20.0):
        parsed_url = urlsplit(project_url.strip())
        try:
            parsed_url.port
        except ValueError:
            raise StorageError("SUPABASE_URL must be a valid HTTPS origin") from None
        if (
            parsed_url.scheme.lower() != "https"
            or not parsed_url.hostname
            or parsed_url.username
            or parsed_url.password
            or parsed_url.path not in {"", "/"}
            or parsed_url.query
            or parsed_url.fragment
        ):
            raise StorageError(
                "SUPABASE_URL must be an HTTPS origin without credentials, path, query or fragment"
            )
        if not service_role_key.strip():
            raise StorageError("SUPABASE_SERVICE_ROLE_KEY is required")
        self.project_url = f"https://{parsed_url.netloc}"
        self.service_role_key = service_role_key
        self.timeout = timeout

    def _request(self, method: str, path: str, *, body: bytes | None = None,
                 content_type: str | None = None, extra_headers: Mapping[str, str] | None = None) -> bytes:
        headers = {
            "apikey": self.service_role_key,
            "Authorization": f"Bearer {self.service_role_key}",
        }
        if content_type:
            headers["Content-Type"] = content_type
        if extra_headers:
            headers.update(extra_headers)
        request = Request(
            f"{self.project_url}{path}",
            data=body,
            headers=headers,
            method=method,
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return response.read()
        except HTTPError as exc:
            if exc.code == 404:
                raise StorageObjectNotFound("Stored object not found") from None
            raise StorageError(f"Supabase Storage request failed with HTTP {exc.code}") from None
        except (URLError, TimeoutError, OSError) as exc:
            raise StorageError("Supabase Storage is temporarily unavailable") from None

    @staticmethod
    def _object_path(bucket: str, object_name: str) -> str:
        if bucket not in REQUIRED_BUCKETS:
            raise ValueError("Unknown VetMed storage bucket")
        encoded_key = "/".join(
            quote(part, safe="") for part in _validate_object_name(object_name).split("/")
        )
        return f"/storage/v1/object/{quote(bucket, safe='')}/{encoded_key}"

    def put(
        self, bucket: str, object_name: str, content: bytes, content_type: str,
        *, upsert: bool = False,
    ) -> None:
        self._request(
            "POST",
            self._object_path(bucket, object_name),
            body=content,
            content_type=content_type or "application/octet-stream",
            extra_headers={"x-upsert": "true" if upsert else "false"},
        )

    def get(self, bucket: str, object_name: str) -> bytes:
        path = self._object_path(bucket, object_name)
        return self._request(
            "GET",
            path.replace("/storage/v1/object/", "/storage/v1/object/authenticated/", 1),
        )

    def delete(self, bucket: str, object_name: str) -> None:
        if bucket not in REQUIRED_BUCKETS:
            raise ValueError("Unknown VetMed storage bucket")
        name = _validate_object_name(object_name)
        self._request(
            "DELETE",
            f"/storage/v1/object/{quote(bucket, safe='')}",
            body=json.dumps({"prefixes": [name]}).encode("utf-8"),
            content_type="application/json",
        )

    def list_objects(self, database_url: str) -> list[dict]:
        """List actual private objects from Supabase metadata, excluding folder placeholders.

        The database connection is the same trusted PostgreSQL connection used by
        the backup runner. The service-role key never leaves this server process.
        """
        from .backup_tool import pg_connection_string

        try:
            import psycopg
            with psycopg.connect(pg_connection_string(database_url)) as connection:
                rows = connection.execute(
                    """
                    SELECT
                        bucket_id,
                        name,
                        COALESCE(NULLIF(metadata->>'mimetype', ''), 'application/octet-stream'),
                        COALESCE((metadata->>'size')::bigint, 0),
                        id::text,
                        COALESCE(updated_at::text, '')
                    FROM storage.objects
                    WHERE bucket_id = ANY(%s) AND id IS NOT NULL
                    ORDER BY bucket_id, name
                    """,
                    (sorted(REQUIRED_BUCKETS),),
                ).fetchall()
        except Exception:
            raise StorageError("Could not enumerate VetMed private Storage objects") from None

        objects = []
        for bucket, name, content_type, size_bytes, object_id, updated_at in rows:
            if bucket not in REQUIRED_BUCKETS:
                raise StorageError("Supabase returned an unexpected Storage bucket")
            try:
                safe_name = _validate_object_name(name)
            except ValueError:
                raise StorageError("Supabase returned an unsafe Storage object key") from None
            if not isinstance(size_bytes, int) or size_bytes < 0:
                raise StorageError("Supabase returned invalid Storage object metadata")
            bucket_policy = BUCKET_CONFIGURATION[bucket]
            normalized_content_type = (content_type or "application/octet-stream").split(";", 1)[0].strip().lower()
            if size_bytes > bucket_policy["file_size_limit"]:
                raise StorageError("Supabase returned an object that exceeds its bucket size limit")
            if normalized_content_type not in bucket_policy["allowed_mime_types"]:
                raise StorageError("Supabase returned an object with a disallowed content type")
            objects.append({
                "bucket": bucket,
                "name": safe_name,
                "content_type": normalized_content_type,
                "size_bytes": size_bytes,
                "object_id": object_id,
                "updated_at": updated_at,
            })
        return objects

    def check_health(self) -> None:
        payload = self._request("GET", "/storage/v1/bucket")
        try:
            buckets = json.loads(payload.decode("utf-8"))
            if not isinstance(buckets, list):
                raise TypeError("bucket response must be a list")
            available = {
                item.get("name"): item
                for item in buckets
                if isinstance(item, dict) and isinstance(item.get("name"), str)
            }
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, AttributeError):
            raise StorageError("Supabase Storage returned an invalid bucket list") from None

        for bucket_name, expected in BUCKET_CONFIGURATION.items():
            actual = available.get(bucket_name)
            if actual is None:
                raise StorageError("One or more required VetMed storage buckets are missing")
            if actual.get("public") is not False:
                raise StorageError("A required VetMed storage bucket is not private")
            if actual.get("file_size_limit") != expected["file_size_limit"]:
                raise StorageError("A required VetMed storage bucket has an incorrect file-size limit")
            mime_types = actual.get("allowed_mime_types")
            if not isinstance(mime_types, list) or set(mime_types) != expected["allowed_mime_types"]:
                raise StorageError("A required VetMed storage bucket has an incorrect MIME allowlist")


def create_storage_backend(
    *,
    data_dir: Path | None = None,
    environ: Mapping[str, str] | None = None,
):
    settings = os.environ if environ is None else environ
    backend = settings.get("VETMED_STORAGE_BACKEND", "local").strip().lower()
    if backend == "local":
        root = (Path(data_dir) if data_dir is not None else DATA_DIR) / "uploads"
        return LocalFileStorage(root)
    if backend == "supabase":
        project_url = settings.get("SUPABASE_URL", "").strip()
        service_role_key = settings.get("SUPABASE_SERVICE_ROLE_KEY", "")
        if not project_url or not service_role_key:
            raise StorageError(
                "Supabase Storage requires SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY"
            )
        try:
            timeout = float(settings.get("VETMED_STORAGE_TIMEOUT_SECONDS", "20"))
        except (TypeError, ValueError):
            raise StorageError("VETMED_STORAGE_TIMEOUT_SECONDS must be a number") from None
        if not 1 <= timeout <= 60:
            raise StorageError("VETMED_STORAGE_TIMEOUT_SECONDS must be between 1 and 60")
        return SupabaseStorage(project_url, service_role_key, timeout)
    raise StorageError("VETMED_STORAGE_BACKEND must be either 'local' or 'supabase'")


_storage_backend = None


def get_storage_backend():
    global _storage_backend
    if _storage_backend is None:
        _storage_backend = create_storage_backend()
    return _storage_backend


def reset_storage_backend() -> None:
    """Reset the cached backend; intended for isolated tests and configuration reloads."""
    global _storage_backend
    _storage_backend = None
