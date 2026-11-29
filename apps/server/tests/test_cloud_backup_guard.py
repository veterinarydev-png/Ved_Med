from __future__ import annotations

import pytest
from fastapi import HTTPException

from app import main


class _CloudStorage:
    backend_name = "supabase"
    is_local = False


def test_cloud_backup_is_blocked_until_private_objects_are_included(client, admin_headers, monkeypatch):
    monkeypatch.setattr(main, "get_storage_backend", lambda: _CloudStorage())

    with pytest.raises(HTTPException) as error:
        main._require_backup_storage()

    assert error.value.status_code == 503
    assert "private Storage objects" in error.value.detail

    response = client.get("/api/backups", headers=admin_headers)
    assert response.status_code == 200
    assert response.json()["backup_supported"] is False
    assert response.json()["configured"] is False
    assert response.json()["items"] == []
