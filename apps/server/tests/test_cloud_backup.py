from __future__ import annotations

import hashlib
import json
from contextlib import nullcontext

from app import cloud_backup


class _FakeSupabaseStorage:
    backend_name = "supabase"

    def __init__(self):
        self.objects = {
            ("medical-attachments", "pet-1/report.pdf"): (
                b"%PDF-private-clinic-file", "application/pdf"
            ),
            ("profile-photos", "owner-1/avatar.png"): (
                b"\x89PNG\r\n\x1a\nprivate-photo", "image/png"
            ),
        }

    def list_objects(self, database_url):
        return [
            {
                "bucket": bucket,
                "name": name,
                "content_type": content_type,
                "size_bytes": len(content),
            }
            for (bucket, name), (content, content_type) in sorted(self.objects.items())
        ]

    def get(self, bucket, name):
        return self.objects[(bucket, name)][0]

    def put(self, bucket, name, content, content_type, *, upsert=False):
        assert upsert is True
        self.objects[(bucket, name)] = (content, content_type)

    def delete(self, bucket, name):
        self.objects.pop((bucket, name))


def test_cloud_backup_encrypts_public_schema_dump_and_all_private_objects(
    tmp_path, monkeypatch
):
    storage = _FakeSupabaseStorage()

    def fake_dump(folder, database_url):
        target = folder / "database-public.dump"
        target.write_bytes(b"mock-postgres-public-schema-dump")
        return target.name, "postgresql"

    monkeypatch.setattr(cloud_backup, "_dump_supabase_public_schema", fake_dump)
    monkeypatch.setattr(cloud_backup, "coordinated_backup_lock", lambda database_url: nullcontext())

    backup = cloud_backup.create_supabase_backup(
        tmp_path / "backups",
        "postgresql+psycopg://postgres:secret@localhost:5432/vetmed",
        "Long-Backup-Passphrase-2026",
        storage,
    )

    assert backup.is_file()
    assert backup.read_bytes()[:6] == b"VMBK02"
    output = tmp_path / "verified"
    output.mkdir()
    outer_manifest = cloud_backup.decrypt_backup(backup, "Long-Backup-Passphrase-2026", output)
    payload = output / "payload"
    info = json.loads((payload / "backup-info.json").read_text(encoding="utf-8"))
    storage_manifest = json.loads(
        (payload / "supabase-storage-manifest.json").read_text(encoding="utf-8")
    )

    assert info["database_engine"] == "postgresql"
    assert info["database_scope"] == "public"
    assert info["storage_backend"] == "supabase"
    assert info["storage_object_count"] == 2
    assert storage_manifest["object_count"] == 2
    assert len(outer_manifest["files"]) >= 4
    for entry in storage_manifest["objects"]:
        stored_file = payload / entry["file_path"]
        content = stored_file.read_bytes()
        assert len(content) == entry["size_bytes"]
        assert hashlib.sha256(content).hexdigest() == entry["sha256"]
    assert (payload / "supabase-storage/medical-attachments/pet-1/report.pdf").read_bytes() == b"%PDF-private-clinic-file"


def test_cloud_backup_rejects_unsafe_nested_storage_keys(tmp_path):
    import pytest

    with pytest.raises(ValueError):
        cloud_backup._safe_key_parts("../escape.pdf")
    with pytest.raises(ValueError):
        cloud_backup._safe_key_parts("folder//empty.pdf")
    with pytest.raises(ValueError):
        cloud_backup._safe_key_parts("folder\\escape.pdf")
    with pytest.raises(ValueError):
        cloud_backup._safe_key_parts("CON/report.pdf")
    with pytest.raises(ValueError):
        cloud_backup._safe_key_parts("patient-1/report.pdf:stream")


def test_cloud_restore_reconciles_objects_and_removes_stale_files(tmp_path):
    storage = _FakeSupabaseStorage()
    replacement = tmp_path / "new-document.pdf"
    replacement.write_bytes(b"%PDF-new-file")
    entries = [
        {
            "bucket": "medical-attachments",
            "name": "visit-7/new-document.pdf",
            "content_type": "application/pdf",
            "size_bytes": len(b"%PDF-new-file"),
            "absolute_path": replacement,
        }
    ]

    cloud_backup._reconcile_supabase_objects(
        storage,
        "postgresql+psycopg://postgres:secret@localhost:5432/vetmed",
        entries,
    )

    assert storage.objects == {
        ("medical-attachments", "visit-7/new-document.pdf"): (
            b"%PDF-new-file", "application/pdf"
        )
    }


def test_cloud_backup_tools_require_postgres_17_or_newer(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(cloud_backup.shutil, "which", lambda executable: f"/usr/bin/{executable}")
    monkeypatch.setattr(
        cloud_backup.subprocess,
        "run",
        lambda command, **kwargs: SimpleNamespace(
            returncode=0,
            stdout=f"{command[0]} (PostgreSQL) 17.3",
            stderr="",
        ),
    )
    assert cloud_backup.cloud_backup_tools_available() is True

    monkeypatch.setattr(
        cloud_backup.subprocess,
        "run",
        lambda command, **kwargs: SimpleNamespace(
            returncode=0,
            stdout=f"{command[0]} (PostgreSQL) 16.9",
            stderr="",
        ),
    )
    assert cloud_backup.cloud_backup_tools_available() is False

    monkeypatch.setattr(
        cloud_backup.subprocess,
        "run",
        lambda command, **kwargs: (_ for _ in ()).throw(cloud_backup.subprocess.TimeoutExpired(command, 10)),
    )
    assert cloud_backup.cloud_backup_tools_available() is False


def test_cloud_backup_rejects_storage_inventory_changes_during_snapshot(tmp_path):
    import pytest

    storage = _FakeSupabaseStorage()
    original_list = storage.list_objects
    calls = {"count": 0}

    def changing_inventory(database_url):
        calls["count"] += 1
        rows = original_list(database_url)
        if calls["count"] == 2:
            rows[0]["updated_at"] = "2026-12-01T00:00:01+00:00"
        return rows

    storage.list_objects = changing_inventory
    payload = tmp_path / "payload"
    payload.mkdir()
    with pytest.raises(RuntimeError, match="changed during backup"):
        cloud_backup._download_supabase_objects(
            storage,
            "postgresql+psycopg://postgres:secret@localhost:5432/vetmed",
            payload,
        )


def test_cloud_backup_rejects_object_content_that_does_not_match_metadata(tmp_path):
    import pytest

    class _WrongSizeStorage(_FakeSupabaseStorage):
        def get(self, bucket, name):
            return b"truncated"

    payload = tmp_path / "payload"
    payload.mkdir()
    with pytest.raises(RuntimeError, match="object size changed"):
        cloud_backup._download_supabase_objects(
            _WrongSizeStorage(),
            "postgresql+psycopg://postgres:secret@localhost:5432/vetmed",
            payload,
        )


def test_cloud_restore_rejects_wrong_passphrase_before_creating_recovery_snapshot(
    tmp_path, monkeypatch
):
    import pytest

    backup = tmp_path / "damaged.vmbak"
    backup.write_bytes(b"not-a-vetmed-backup")
    storage = _FakeSupabaseStorage()

    def unexpected_recovery(*args, **kwargs):
        raise AssertionError("Recovery snapshot must not start before preflight")

    monkeypatch.setattr(cloud_backup, "create_supabase_backup", unexpected_recovery)
    with pytest.raises(ValueError):
        cloud_backup.restore_supabase_backup(
            backup,
            "postgresql+psycopg://postgres:secret@localhost:5432/vetmed",
            "Long-Backup-Passphrase-2026",
            True,
            storage,
        )


def test_cloud_backup_manifest_rejects_mime_or_size_policy_violations(tmp_path):
    import pytest

    payload = tmp_path / "payload"
    payload.mkdir()
    content = b"unsafe"
    relative_path = "supabase-storage/medical-attachments/pet-1/unsafe.html"
    object_path = payload / relative_path
    object_path.parent.mkdir(parents=True, exist_ok=True)
    object_path.write_bytes(content)
    entry = {
        "bucket": "medical-attachments",
        "name": "pet-1/unsafe.html",
        "content_type": "text/html",
        "size_bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "file_path": relative_path,
    }
    (payload / cloud_backup._STORAGE_MANIFEST_NAME).write_text(
        json.dumps({
            "format": cloud_backup._STORAGE_MANIFEST_FORMAT,
            "version": 1,
            "object_count": 1,
            "objects": [entry],
        }),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="MIME or size policy"):
        cloud_backup._validated_supabase_manifest(
            payload, {"files": [{"path": relative_path}]}
        )


def test_cloud_backup_manifest_rejects_non_integer_object_sizes(tmp_path):
    import pytest

    payload = tmp_path / "payload"
    payload.mkdir()
    relative_path = "supabase-storage/medical-attachments/pet-1/report.pdf"
    entry = {
        "bucket": "medical-attachments",
        "name": "pet-1/report.pdf",
        "content_type": "application/pdf",
        "size_bytes": "not-an-integer",
        "sha256": "0" * 64,
        "file_path": relative_path,
    }
    (payload / cloud_backup._STORAGE_MANIFEST_NAME).write_text(
        json.dumps({
            "format": cloud_backup._STORAGE_MANIFEST_FORMAT,
            "version": 1,
            "object_count": 1,
            "objects": [entry],
        }),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="invalid size"):
        cloud_backup._validated_supabase_manifest(
            payload, {"files": [{"path": relative_path}]}
        )


def test_cloud_restore_requires_explicit_confirmation_before_touching_cloud(
    tmp_path, monkeypatch
):
    import pytest

    backup = tmp_path / "existing.vmbak"
    backup.write_bytes(b"not-read-without-confirmation")

    def unexpected_backup(*args, **kwargs):
        raise AssertionError("A recovery snapshot must not start before confirmation")

    monkeypatch.setattr(
        cloud_backup, "create_supabase_backup", unexpected_backup
    )
    with pytest.raises(RuntimeError, match="destructive"):
        cloud_backup.restore_supabase_backup(
            backup,
            "postgresql+psycopg://postgres:secret@localhost:5432/vetmed",
            "Long-Backup-Passphrase-2026",
            False,
            _FakeSupabaseStorage(),
        )



def test_cloud_restore_uploads_recovery_snapshot_before_applying_restore(tmp_path, monkeypatch):
    backup = tmp_path / "incoming.vmbak"
    backup.write_bytes(b"encrypted-source")
    recovery = tmp_path / "recovery.vmbak"
    recovery.write_bytes(b"encrypted-pre-restore-snapshot")
    events = []

    monkeypatch.setattr(cloud_backup, "decrypt_backup", lambda *args, **kwargs: {"files": []})
    monkeypatch.setattr(cloud_backup, "verify_supabase_backup_payload", lambda *args, **kwargs: 0)
    monkeypatch.setattr(
        cloud_backup, "create_supabase_backup",
        lambda *args, **kwargs: recovery,
    )
    monkeypatch.setattr(cloud_backup, "coordinated_backup_lock", lambda *args: nullcontext())
    monkeypatch.setattr(
        cloud_backup, "_apply_supabase_backup_payload",
        lambda *args, **kwargs: events.append("restore_applied"),
    )

    class _Storage(_FakeSupabaseStorage):
        def check_health(self):
            events.append("storage_checked")

    def persist_recovery(path):
        assert path == recovery
        events.append("recovery_uploaded")

    result = cloud_backup.restore_supabase_backup(
        backup,
        "postgresql+psycopg://postgres:secret@localhost:5432/vetmed",
        "Long-Backup-Passphrase-2026",
        True,
        _Storage(),
        recovery_snapshot_callback=persist_recovery,
    )

    assert result == recovery
    assert events == ["storage_checked", "recovery_uploaded", "restore_applied"]
