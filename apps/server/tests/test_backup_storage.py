from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.backup_storage import (
    BackupArchiveError,
    S3CompatibleBackupStore,
)


class FakePaginator:
    def __init__(self, client):
        self.client = client

    def paginate(self, *, Bucket, Prefix):
        contents = [
            {
                "Key": key,
                "Size": len(row["body"]),
                "LastModified": row["last_modified"],
            }
            for (bucket, key), row in self.client.objects.items()
            if bucket == Bucket and key.startswith(Prefix)
        ]
        yield {"Contents": contents}


class FakeS3Client:
    def __init__(self):
        self.objects = {}
        self.calls = []

    def head_bucket(self, *, Bucket):
        self.calls.append(("head_bucket", Bucket))
        return {}

    def list_objects_v2(self, **kwargs):
        self.calls.append(("list_objects_v2", kwargs))
        return {}

    def put_object(self, *, Bucket, Key, Body, ContentType):
        self.objects[(Bucket, Key)] = {
            "body": Body if isinstance(Body, bytes) else Body.read(),
            "metadata": {},
            "last_modified": datetime.now(timezone.utc),
            "content_type": ContentType,
        }
        self.calls.append(("put_object", Key))
        return {}

    def delete_object(self, *, Bucket, Key):
        self.objects.pop((Bucket, Key), None)
        self.calls.append(("delete_object", Key))
        return {}

    def get_paginator(self, operation):
        assert operation == "list_objects_v2"
        return FakePaginator(self)

    def upload_file(self, filename, bucket, key, *, ExtraArgs):
        data = Path(filename).read_bytes()
        self.objects[(bucket, key)] = {
            "body": data,
            "metadata": dict(ExtraArgs.get("Metadata") or {}),
            "last_modified": datetime.now(timezone.utc),
            "content_type": ExtraArgs.get("ContentType"),
        }

    def head_object(self, *, Bucket, Key):
        row = self.objects[(Bucket, Key)]
        return {
            "ContentLength": len(row["body"]),
            "Metadata": row["metadata"],
            "LastModified": row["last_modified"],
        }

    def download_file(self, bucket, key, filename):
        Path(filename).write_bytes(self.objects[(bucket, key)]["body"])


def make_store(client=None):
    return S3CompatibleBackupStore(
        endpoint_url="https://account-id.r2.cloudflarestorage.com",
        bucket="vetmed-private-backups",
        access_key_id="test-access-key",
        secret_access_key="test-secret-key",
        region="auto",
        prefix="vetmed/clinic-a",
        client=client,
    )


def test_s3_backup_store_validates_endpoint_bucket_credentials_and_prefix():
    with pytest.raises(ValueError, match="HTTPS"):
        S3CompatibleBackupStore(
            endpoint_url="http://account-id.r2.cloudflarestorage.com",
            bucket="vetmed-backups",
            access_key_id="access",
            secret_access_key="secret",
        )

    with pytest.raises(ValueError, match="bucket"):
        S3CompatibleBackupStore(
            endpoint_url="https://account-id.r2.cloudflarestorage.com",
            bucket="Bad_Bucket",
            access_key_id="access",
            secret_access_key="secret",
        )

    with pytest.raises(ValueError, match="prefix"):
        S3CompatibleBackupStore(
            endpoint_url="https://account-id.r2.cloudflarestorage.com",
            bucket="vetmed-backups",
            access_key_id="access",
            secret_access_key="secret",
            prefix="../escape",
        )

    with pytest.raises(ValueError, match="credentials"):
        S3CompatibleBackupStore(
            endpoint_url="https://account-id.r2.cloudflarestorage.com",
            bucket="vetmed-backups",
            access_key_id="",
            secret_access_key="secret",
        )


def test_s3_backup_store_health_check_requires_read_write_and_delete_permissions():
    client = FakeS3Client()
    store = make_store(client)
    store.check_health()
    assert ("head_bucket", "vetmed-private-backups") in client.calls
    assert any(call[0] == "put_object" for call in client.calls)
    assert any(call[0] == "delete_object" for call in client.calls)
    assert client.objects == {}


def test_s3_backup_store_upload_list_download_and_delete_round_trip(tmp_path):
    client = FakeS3Client()
    store = make_store(client)
    source = tmp_path / "VetMed_20261201_123456_123456.vmbak"
    source.write_bytes(b"VMBK02-encrypted-backup-payload")

    uploaded = store.upload_file(source)
    assert uploaded["filename"] == source.name
    assert uploaded["size_bytes"] == source.stat().st_size
    assert uploaded["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()

    listed = store.list_backups()
    assert [item["filename"] for item in listed] == [source.name]

    destination = tmp_path / "downloaded.vmbak"
    downloaded = store.download_file(source.name, destination)
    assert destination.read_bytes() == source.read_bytes()
    assert downloaded["sha256"] == uploaded["sha256"]

    store.delete(source.name)
    assert store.list_backups() == []


def test_s3_backup_store_rejects_bad_filename_and_existing_download_target(tmp_path):
    store = make_store(FakeS3Client())
    with pytest.raises(ValueError, match="filename"):
        store._key("../outside.vmbak")

    existing = tmp_path / "exists.vmbak"
    existing.write_bytes(b"existing")
    with pytest.raises(ValueError, match="already exists"):
        store.download_file(
            "VetMed_20261201_123456_123456.vmbak",
            existing,
        )


def test_s3_backup_store_removes_download_with_wrong_checksum(tmp_path):
    client = FakeS3Client()
    store = make_store(client)
    filename = "VetMed_20261201_123456_123456.vmbak"
    key = "vetmed/clinic-a/" + filename
    client.objects[("vetmed-private-backups", key)] = {
        "body": b"corrupted-payload",
        "metadata": {"sha256": "0" * 64},
        "last_modified": datetime.now(timezone.utc),
        "content_type": "application/octet-stream",
    }
    destination = tmp_path / filename
    with pytest.raises(BackupArchiveError, match="checksum"):
        store.download_file(filename, destination)
    assert not destination.exists()


def test_s3_backup_store_never_lists_keys_outside_its_prefix():
    client = FakeS3Client()
    client.objects[("vetmed-private-backups", "other-clinic/VetMed_20261201_123456_123456.vmbak")] = {
        "body": b"other",
        "metadata": {},
        "last_modified": datetime.now(timezone.utc),
        "content_type": "application/octet-stream",
    }
    assert make_store(client).list_backups() == []


def test_s3_backup_store_builds_boto_client_with_server_credentials(monkeypatch):
    import sys
    import types

    captured = {}

    class FakeConfig:
        def __init__(self, **kwargs):
            captured["config"] = kwargs

    def fake_boto_client(**kwargs):
        captured["client"] = kwargs
        return FakeS3Client()

    boto3_module = types.ModuleType("boto3")
    boto3_module.client = fake_boto_client
    botocore_module = types.ModuleType("botocore")
    botocore_module.__path__ = []
    config_module = types.ModuleType("botocore.config")
    config_module.Config = FakeConfig
    monkeypatch.setitem(sys.modules, "boto3", boto3_module)
    monkeypatch.setitem(sys.modules, "botocore", botocore_module)
    monkeypatch.setitem(sys.modules, "botocore.config", config_module)

    client = make_store()._client_instance()
    assert isinstance(client, FakeS3Client)
    assert captured["client"]["aws_access_key_id"] == "test-access-key"
    assert captured["client"]["aws_secret_access_key"] == "test-secret-key"
    assert captured["client"]["endpoint_url"] == "https://account-id.r2.cloudflarestorage.com"
    assert captured["client"]["region_name"] == "auto"
    assert captured["config"]["signature_version"] == "s3v4"


def test_s3_backup_store_read_health_does_not_require_write_or_delete_permissions():
    client = FakeS3Client()
    store = make_store(client)
    store.check_read_health()
    assert not any(call[0] in {"put_object", "delete_object"} for call in client.calls)


def test_s3_backup_store_write_health_cleans_canary_when_delete_fails():
    client = FakeS3Client()
    original_delete = client.delete_object

    def deny_canary_delete(*, Bucket, Key):
        if ".vetmed-healthcheck-" in Key:
            raise PermissionError("denied")
        return original_delete(Bucket=Bucket, Key=Key)

    client.delete_object = deny_canary_delete
    store = make_store(client)
    with pytest.raises(BackupArchiveError, match="write or delete"):
        store.check_write_health()
    # Cleanup is attempted; a deny-delete policy is surfaced, not hidden.
    assert any(".vetmed-healthcheck-" in key for _, key in client.objects)
