from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from app import backup_tool


class FakeArchiveStore:
    def __init__(self, files=None, *, corrupt_download=False):
        self.files = dict(files or {})
        self.corrupt_download = corrupt_download
        self.deleted = []
        self.uploaded = []

    def check_read_health(self):
        return None

    def check_write_health(self):
        return None

    def list_backups(self):
        return [
            {"filename": name, "size_bytes": len(payload)}
            for name, payload in sorted(self.files.items())
        ]

    def download_file(self, filename, destination):
        payload = self.files[filename]
        if self.corrupt_download:
            payload = payload + b"-corrupt"
        destination = Path(destination)
        destination.write_bytes(payload)
        return {
            "filename": filename,
            "size_bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        }

    def upload_file(self, source):
        source = Path(source)
        payload = source.read_bytes()
        self.files[source.name] = payload
        self.uploaded.append(source.name)
        return {
            "filename": source.name,
            "size_bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        }

    def delete(self, filename):
        self.deleted.append(filename)
        self.files.pop(filename, None)


def test_supabase_to_r2_archive_migration_verifies_round_trip_and_keeps_source_by_default(monkeypatch):
    name = "VetMed_20261201_123456_123456.vmbak"
    payload = b"VMBK02-encrypted-archive"
    source = FakeArchiveStore({name: payload})
    destination = FakeArchiveStore()

    monkeypatch.setattr(backup_tool, "BACKUP_STORAGE_BACKEND", "supabase")
    monkeypatch.setattr(backup_tool, "record_backup_audit", lambda *args: None)
    monkeypatch.setattr(backup_tool, "_configured_archive_store", lambda: source)
    monkeypatch.setattr(backup_tool, "_configured_r2_archive_store", lambda: destination)

    result = backup_tool.migrate_supabase_archives_to_r2()

    assert result == [{
        "filename": name,
        "size_bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "source_deleted": False,
    }]
    assert destination.files[name] == payload
    assert source.files[name] == payload
    assert source.deleted == []


def test_supabase_to_r2_archive_migration_deletes_source_only_after_verified_round_trip(monkeypatch):
    name = "VetMed_20261201_123456_123456.vmbak"
    payload = b"VMBK02-encrypted-archive"
    source = FakeArchiveStore({name: payload})
    destination = FakeArchiveStore()

    monkeypatch.setattr(backup_tool, "BACKUP_STORAGE_BACKEND", "supabase")
    monkeypatch.setattr(backup_tool, "record_backup_audit", lambda *args: None)
    monkeypatch.setattr(backup_tool, "_configured_archive_store", lambda: source)
    monkeypatch.setattr(backup_tool, "_configured_r2_archive_store", lambda: destination)

    result = backup_tool.migrate_supabase_archives_to_r2(
        delete_source_after_verify=True
    )

    assert result[0]["source_deleted"] is True
    assert source.deleted == [name]
    assert name not in source.files
    assert destination.files[name] == payload


def test_supabase_to_r2_archive_migration_never_deletes_source_on_corrupt_r2_download(monkeypatch):
    name = "VetMed_20261201_123456_123456.vmbak"
    payload = b"VMBK02-encrypted-archive"
    source = FakeArchiveStore({name: payload})
    destination = FakeArchiveStore(corrupt_download=True)

    monkeypatch.setattr(backup_tool, "BACKUP_STORAGE_BACKEND", "supabase")
    monkeypatch.setattr(backup_tool, "record_backup_audit", lambda *args: None)
    monkeypatch.setattr(backup_tool, "_configured_archive_store", lambda: source)
    monkeypatch.setattr(backup_tool, "_configured_r2_archive_store", lambda: destination)

    with pytest.raises(RuntimeError, match="round-trip verification failed"):
        backup_tool.migrate_supabase_archives_to_r2(
            delete_source_after_verify=True
        )

    assert source.files[name] == payload
    assert source.deleted == []
