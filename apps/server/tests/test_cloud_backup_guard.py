from __future__ import annotations

import pytest
from fastapi import HTTPException

from app import main


class _CloudStorage:
    backend_name = "supabase"
    is_local = False

    def list_objects(self, database_url: str):
        return []


class _IncompleteCloudStorage:
    backend_name = "supabase"
    is_local = False


def test_cloud_backup_requires_a_storage_backend_that_can_enumerate_objects(monkeypatch):
    monkeypatch.setattr(main, "get_storage_backend", lambda: _IncompleteCloudStorage())
    assert main._cloud_backup_is_supported() is False

    monkeypatch.setattr(main, "get_storage_backend", lambda: _CloudStorage())
    monkeypatch.setattr(main, "cloud_backup_tools_available", lambda: True)
    assert main._cloud_backup_is_supported() is True


def test_cloud_backup_requires_an_explicit_separate_destination(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "get_storage_backend", lambda: _CloudStorage())
    monkeypatch.setattr(main, "cloud_backup_tools_available", lambda: True)
    monkeypatch.setattr(main, "BACKUP_DIR_CONFIGURED", False)
    with pytest.raises(HTTPException) as error:
        main._require_backup_storage()
    assert error.value.status_code == 503
    assert "VETMED_BACKUP_DIR" in error.value.detail

    monkeypatch.setattr(main, "BACKUP_DIR_CONFIGURED", True)
    monkeypatch.setattr(main, "BACKUP_DIR", tmp_path)
    monkeypatch.setattr(main, "APP_ENV", "development")
    main._require_backup_storage()
