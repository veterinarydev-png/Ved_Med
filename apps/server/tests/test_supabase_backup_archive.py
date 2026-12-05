from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

import pytest

from app import backup_storage
from app.backup_storage import (
    BackupArchiveError,
    SupabaseBackupArchiveStore,
)


class FakeSupabaseStorage:
    backend_name = "supabase"

    def __init__(self):
        self.objects = {}
        self.fail_on_key = None
        self.bucket_limit = 8 * 1024 * 1024

    def _request(self, method, path, *, body=None, content_type=None, extra_headers=None):
        if method == "GET" and path == "/storage/v1/bucket":
            return json.dumps([{
                "id": "vetmed-backup-archives",
                "name": "vetmed-backup-archives",
                "public": False,
                "file_size_limit": self.bucket_limit,
            }]).encode()

        if path.startswith("/storage/v1/object/authenticated/"):
            rest = path.split("/storage/v1/object/authenticated/", 1)[1]
            bucket, *parts = rest.split("/")
            key = "/".join(unquote(part) for part in parts)
            if bucket != "vetmed-backup-archives" or key not in self.objects:
                raise FileNotFoundError(key)
            return self.objects[key]

        if path.startswith("/storage/v1/object/") and method == "POST":
            rest = path.split("/storage/v1/object/", 1)[1]
            bucket, *parts = rest.split("/")
            key = "/".join(unquote(part) for part in parts)
            assert bucket == "vetmed-backup-archives"
            if self.fail_on_key == key:
                raise OSError("simulated interrupted upload")
            self.objects[key] = body or b""
            return b""

        if path == "/storage/v1/object/vetmed-backup-archives" and method == "DELETE":
            prefixes = json.loads(body.decode())["prefixes"]
            for key in prefixes:
                self.objects.pop(key, None)
            return b""

        raise AssertionError(f"Unexpected Supabase Storage request: {method} {path}")


def make_store(monkeypatch):
    monkeypatch.setattr(backup_storage, "_SUPABASE_ARCHIVE_CHUNK_BYTES", 4)
    monkeypatch.setattr(backup_storage, "_SUPABASE_ARCHIVE_MAX_FILE_BYTES", 128)
    monkeypatch.setattr(backup_storage, "_SUPABASE_ARCHIVE_MAX_TOTAL_BYTES", 256)
    storage = FakeSupabaseStorage()
    store = SupabaseBackupArchiveStore(
        storage_backend=storage,
        database_url="postgresql+psycopg://postgres:secret@localhost:5432/vetmed",
        bucket="vetmed-backup-archives",
    )

    def query(sql, params=()):
        keys = sorted(storage.objects)
        if "SUM((metadata->>'size')" in sql:
            return [(sum(len(value) for value in storage.objects.values()),)]
        if "SELECT name FROM storage.objects" in sql:
            pattern = params[1]
            prefix = pattern[:-1]
            return [(key,) for key in keys if key.startswith(prefix)]
        if "AND name ~" in sql:
            result = []
            for key in keys:
                filename, child = key.split("/", 1)
                data = storage.objects[key]
                result.append((key, len(data), datetime(2026, 12, 1, tzinfo=timezone.utc)))
            return result
        if "SELECT 1" in sql:
            return [(1,)]
        raise AssertionError(f"Unexpected metadata query: {sql}")

    monkeypatch.setattr(store, "_query", query)
    return store, storage


def test_supabase_archive_store_upload_list_download_and_delete(tmp_path, monkeypatch):
    store, storage = make_store(monkeypatch)
    source = tmp_path / "VetMed_20261201_123456_123456.vmbak"
    original = bytes(range(21))
    source.write_bytes(original)

    uploaded = store.upload_file(source)
    assert uploaded["filename"] == source.name
    assert uploaded["size_bytes"] == len(original)
    assert uploaded["sha256"]

    names = sorted(storage.objects)
    assert names == [
        source.name + "/00000000.part",
        source.name + "/00000001.part",
        source.name + "/00000002.part",
        source.name + "/00000003.part",
        source.name + "/00000004.part",
        source.name + "/00000005.part",
        source.name + "/manifest.json",
    ]
    assert all(len(storage.objects[key]) <= 4 for key in names if key.endswith(".part"))

    listed = store.list_backups()
    assert len(listed) == 1
    assert listed[0]["filename"] == source.name
    assert listed[0]["size_bytes"] == len(original)

    destination = tmp_path / "downloaded.vmbak"
    downloaded = store.download_file(source.name, destination)
    assert destination.read_bytes() == original
    assert downloaded["sha256"] == uploaded["sha256"]

    store.delete(source.name)
    assert storage.objects == {}
    assert store.list_backups() == []


def test_supabase_archive_store_does_not_list_partial_uploads(tmp_path, monkeypatch):
    store, storage = make_store(monkeypatch)
    source = tmp_path / "VetMed_20261201_123456_123456.vmbak"
    source.write_bytes(b"partial")
    storage.fail_on_key = source.name + "/00000001.part"

    with pytest.raises(BackupArchiveError):
        store.upload_file(source)

    assert storage.objects == {}
    assert store.list_backups() == []


def test_supabase_archive_store_rejects_checksum_tampering(tmp_path, monkeypatch):
    store, storage = make_store(monkeypatch)
    source = tmp_path / "VetMed_20261201_123456_123456.vmbak"
    source.write_bytes(b"encrypted backup bytes")
    store.upload_file(source)

    storage.objects[source.name + "/00000000.part"] = b"xxxx"
    destination = tmp_path / "tampered.vmbak"
    with pytest.raises(BackupArchiveError, match="checksum"):
        store.download_file(source.name, destination)
    assert not destination.exists()


def test_supabase_archive_store_enforces_file_and_total_storage_caps(tmp_path, monkeypatch):
    store, storage = make_store(monkeypatch)
    oversized = tmp_path / "VetMed_20261201_123456_123456.vmbak"
    oversized.write_bytes(b"x" * 129)
    with pytest.raises(BackupArchiveError, match="512 MiB"):
        store.upload_file(oversized)

    store._storage_used_bytes = lambda: 250
    small = tmp_path / "VetMed_20261201_123457_123456.vmbak"
    small.write_bytes(b"12345678")
    with pytest.raises(BackupArchiveError, match="768 MiB"):
        store.upload_file(small)


def test_supabase_archive_store_requires_private_bucket_and_chunk_size(monkeypatch):
    store, storage = make_store(monkeypatch)
    storage.bucket_limit = 2
    with pytest.raises(BackupArchiveError, match="8 MiB"):
        store.check_read_health()
