from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError

import pytest

from app.storage import (
    ATTACHMENTS_BUCKET,
    REQUIRED_BUCKETS,
    LocalFileStorage,
    StorageError,
    StorageObjectNotFound,
    SupabaseStorage,
    create_storage_backend,
)


def test_local_storage_round_trip_and_safe_names(tmp_path):
    storage = LocalFileStorage(tmp_path / "uploads")
    content = b"private clinic attachment"

    storage.put(ATTACHMENTS_BUCKET, "record-123.pdf", content, "application/pdf")
    assert storage.get(ATTACHMENTS_BUCKET, "record-123.pdf") == content
    storage.check_health()
    storage.delete(ATTACHMENTS_BUCKET, "record-123.pdf")
    with pytest.raises(StorageObjectNotFound):
        storage.get(ATTACHMENTS_BUCKET, "record-123.pdf")

    storage.put(ATTACHMENTS_BUCKET, "patient-1/lab/report.pdf", content, "application/pdf")
    assert storage.get(ATTACHMENTS_BUCKET, "patient-1/lab/report.pdf") == content
    storage.delete(ATTACHMENTS_BUCKET, "patient-1/lab/report.pdf")

    with pytest.raises(ValueError):
        storage.put(ATTACHMENTS_BUCKET, "../outside.pdf", content, "application/pdf")
    with pytest.raises(ValueError):
        storage.put(ATTACHMENTS_BUCKET, "patient-1//report.pdf", content, "application/pdf")


def test_storage_factory_defaults_to_local_and_rejects_missing_cloud_secrets(tmp_path):
    local = create_storage_backend(data_dir=tmp_path, environ={})
    assert local.backend_name == "local"

    with pytest.raises(StorageError):
        create_storage_backend(
            data_dir=tmp_path,
            environ={"VETMED_STORAGE_BACKEND": "supabase", "SUPABASE_URL": "https://example.supabase.co"},
        )


@pytest.mark.parametrize(
    "project_url",
    [
        "http://project.supabase.co",
        "https://project.supabase.co/storage/v1",
        "https://user:password@project.supabase.co",
        "https://project.supabase.co?unexpected=true",
        "https://project.supabase.co#fragment",
    ],
)
def test_supabase_storage_rejects_non_origin_or_unencrypted_urls(project_url):
    with pytest.raises(StorageError):
        SupabaseStorage(project_url, "server-only-secret")


def test_supabase_storage_requires_a_non_empty_service_role_key():
    with pytest.raises(StorageError):
        SupabaseStorage("https://project.supabase.co", "   ")


def test_supabase_storage_uses_private_service_headers_and_bucket_allowlist(monkeypatch):
    calls = []

    class FakeResponse:
        def __init__(self, payload=b""):
            self.payload = payload

        def read(self):
            return self.payload

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    def fake_urlopen(request, timeout):
        calls.append((request, timeout))
        if request.full_url.endswith("/storage/v1/bucket"):
            payload = json.dumps([
                {
                    "name": name,
                    "public": False,
                    "file_size_limit": (
                        25 * 1024 * 1024 if name == ATTACHMENTS_BUCKET else 5 * 1024 * 1024
                    ),
                    "allowed_mime_types": sorted(
                        {"application/pdf", "image/jpeg", "image/png", "image/webp", "text/plain", "text/csv"}
                        if name == ATTACHMENTS_BUCKET
                        else {"image/jpeg", "image/png", "image/webp"}
                    ),
                }
                for name in REQUIRED_BUCKETS
            ]).encode()
        elif request.method == "GET":
            payload = b"stored-object"
        else:
            payload = b'{"ok":true}'
        return FakeResponse(payload)

    monkeypatch.setattr("app.storage.urlopen", fake_urlopen)
    storage = SupabaseStorage("https://project.supabase.co", "server-only-secret", timeout=9)
    storage.check_health()
    storage.put(ATTACHMENTS_BUCKET, "123.pdf", b"document", "application/pdf")
    assert storage.get(ATTACHMENTS_BUCKET, "123.pdf") == b"stored-object"
    storage.delete(ATTACHMENTS_BUCKET, "123.pdf")

    assert [call[0].method for call in calls] == ["GET", "POST", "GET", "DELETE"]
    assert calls[1][0].full_url == (
        "https://project.supabase.co/storage/v1/object/medical-attachments/123.pdf"
    )
    assert calls[1][0].get_header("X-upsert") == "false"
    assert calls[2][0].full_url == (
        "https://project.supabase.co/storage/v1/object/authenticated/medical-attachments/123.pdf"
    )
    delete_request = calls[3][0]
    assert delete_request.full_url == (
        "https://project.supabase.co/storage/v1/object/medical-attachments"
    )
    assert json.loads(delete_request.data.decode("utf-8")) == {"prefixes": ["123.pdf"]}
    for request, timeout in calls:
        assert request.get_header("Apikey") == "server-only-secret"
        assert request.get_header("Authorization") == "Bearer server-only-secret"
        assert timeout == 9

    with pytest.raises(ValueError):
        storage.put("public", "bad.txt", b"x", "text/plain")


def test_supabase_storage_maps_not_found_without_leaking_provider_body(monkeypatch):
    def missing(request, timeout):
        raise HTTPError(request.full_url, 404, "Not Found", {}, BytesIO(b"secret provider detail"))

    monkeypatch.setattr("app.storage.urlopen", missing)
    storage = SupabaseStorage("https://project.supabase.co", "server-only-secret")
    with pytest.raises(StorageObjectNotFound) as error:
        storage.get(ATTACHMENTS_BUCKET, "missing.pdf")
    assert "secret provider detail" not in str(error.value)

@pytest.mark.parametrize("bad_setting", ["public", "size", "mime"])
def test_supabase_storage_health_rejects_unsafe_bucket_configuration(monkeypatch, bad_setting):
    buckets = [
        {
            "name": ATTACHMENTS_BUCKET,
            "public": False,
            "file_size_limit": 25 * 1024 * 1024,
            "allowed_mime_types": [
                "application/pdf", "image/jpeg", "image/png", "image/webp", "text/plain", "text/csv"
            ],
        },
        {
            "name": "profile-photos",
            "public": False,
            "file_size_limit": 5 * 1024 * 1024,
            "allowed_mime_types": ["image/jpeg", "image/png", "image/webp"],
        },
        {
            "name": "user-profile-photos",
            "public": False,
            "file_size_limit": 5 * 1024 * 1024,
            "allowed_mime_types": ["image/jpeg", "image/png", "image/webp"],
        },
    ]
    target = next(item for item in buckets if item["name"] == ATTACHMENTS_BUCKET)
    if bad_setting == "public":
        target["public"] = True
    elif bad_setting == "size":
        target["file_size_limit"] = 50 * 1024 * 1024
    else:
        target["allowed_mime_types"].append("application/octet-stream")

    class FakeResponse:
        def read(self):
            return json.dumps(buckets).encode()
        def __enter__(self):
            return self
        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr("app.storage.urlopen", lambda request, timeout: FakeResponse())
    storage = SupabaseStorage("https://project.supabase.co", "server-only-secret")
    with pytest.raises(StorageError):
        storage.check_health()



def test_supabase_storage_lists_only_vetted_file_objects(monkeypatch):
    import sys
    import types

    captured = {}

    class FakeConnection:
        def __enter__(self):
            return self
        def __exit__(self, exc_type, exc, tb):
            return False
        def execute(self, query, params):
            captured["query"] = query
            captured["params"] = params
            return self
        def fetchall(self):
            return [
                (ATTACHMENTS_BUCKET, "pet-1/lab.pdf", "application/pdf", 123, "object-1", "2026-12-01T00:00:00+00:00"),
                ("profile-photos", "owner-1/avatar.png", "image/png", 456, "object-2", "2026-12-01T00:01:00+00:00"),
            ]

    fake_psycopg = types.SimpleNamespace(connect=lambda dsn: FakeConnection())
    monkeypatch.setitem(sys.modules, "psycopg", fake_psycopg)

    storage = SupabaseStorage("https://project.supabase.co", "server-only-secret")
    objects = storage.list_objects(
        "postgresql+psycopg://postgres:secret@localhost:5432/vetmed"
    )

    assert objects == [
        {
            "bucket": ATTACHMENTS_BUCKET,
            "name": "pet-1/lab.pdf",
            "content_type": "application/pdf",
            "size_bytes": 123,
            "object_id": "object-1",
            "updated_at": "2026-12-01T00:00:00+00:00",
        },
        {
            "bucket": "profile-photos",
            "name": "owner-1/avatar.png",
            "content_type": "image/png",
            "size_bytes": 456,
            "object_id": "object-2",
            "updated_at": "2026-12-01T00:01:00+00:00",
        },
    ]
    assert "storage.objects" in captured["query"]
    assert "id IS NOT NULL" in captured["query"]
    assert captured["params"] == (sorted(REQUIRED_BUCKETS),)


def test_supabase_storage_supports_explicit_upsert_and_nested_keys(monkeypatch):
    calls = []

    class FakeResponse:
        def read(self):
            return b""
        def __enter__(self):
            return self
        def __exit__(self, exc_type, exc, tb):
            return False

    def fake_urlopen(request, timeout):
        calls.append(request)
        return FakeResponse()

    monkeypatch.setattr("app.storage.urlopen", fake_urlopen)
    storage = SupabaseStorage("https://project.supabase.co", "server-only-secret")
    storage.put(
        ATTACHMENTS_BUCKET, "patient-1/lab report.pdf",
        b"document", "application/pdf", upsert=True,
    )
    assert calls[0].full_url.endswith(
        "/storage/v1/object/medical-attachments/patient-1/lab%20report.pdf"
    )
    assert calls[0].get_header("X-upsert") == "true"


@pytest.mark.parametrize(
    "content_type,size_bytes",
    [
        ("text/html", 12),
        ("application/pdf", 25 * 1024 * 1024 + 1),
    ],
)
def test_supabase_storage_rejects_objects_outside_bucket_policy(
    monkeypatch, content_type, size_bytes
):
    import sys
    import types

    class FakeConnection:
        def __enter__(self):
            return self
        def __exit__(self, exc_type, exc, tb):
            return False
        def execute(self, query, params):
            return self
        def fetchall(self):
            return [(ATTACHMENTS_BUCKET, "patient-1/report.pdf", content_type, size_bytes, "object-1", "2026-12-01T00:00:00+00:00")]

    monkeypatch.setitem(
        sys.modules, "psycopg",
        types.SimpleNamespace(connect=lambda dsn: FakeConnection()),
    )
    storage = SupabaseStorage("https://project.supabase.co", "server-only-secret")
    with pytest.raises(StorageError):
        storage.list_objects("postgresql+psycopg://postgres:secret@localhost:5432/vetmed")
