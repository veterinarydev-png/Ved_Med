from __future__ import annotations

import uuid

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.models import SyncPeer
from app.sync_credentials import (
    SyncCredentialInvalid,
    SyncCredentialKeyUnavailable,
    decrypt_outbound_token,
    encrypt_outbound_token,
    normalize_remote_base_url,
)


def test_outbound_peer_token_is_encrypted_and_round_trips(monkeypatch):
    monkeypatch.setenv("VETMED_SYNC_CREDENTIAL_KEY", Fernet.generate_key().decode("ascii"))
    token = "remote-issued-token-" + ("x" * 48)

    encrypted = encrypt_outbound_token(token)

    assert encrypted != token
    assert token not in encrypted
    assert decrypt_outbound_token(encrypted) == token


def test_sync_token_encryption_fails_closed_without_key(monkeypatch):
    monkeypatch.delenv("VETMED_SYNC_CREDENTIAL_KEY", raising=False)
    with pytest.raises(SyncCredentialKeyUnavailable, match="sync encryption key"):
        encrypt_outbound_token("x" * 64)


def test_remote_origin_requires_https_except_local_loopback_development():
    assert normalize_remote_base_url("https://Clinic.Example.invalid:8765/", app_env="production") == "https://clinic.example.invalid:8765"
    assert normalize_remote_base_url("http://127.0.0.1:8765", app_env="development") == "http://127.0.0.1:8765"
    with pytest.raises(SyncCredentialInvalid):
        normalize_remote_base_url("http://clinic.example.invalid:8765", app_env="development")
    with pytest.raises(SyncCredentialInvalid):
        normalize_remote_base_url("https://clinic.example.invalid/api", app_env="production")
    with pytest.raises(SyncCredentialInvalid):
        normalize_remote_base_url("https://user:password@clinic.example.invalid", app_env="production")


def test_manager_can_save_and_remove_encrypted_outbound_peer_connection(client, admin_headers, monkeypatch):
    monkeypatch.setenv("VETMED_SYNC_CREDENTIAL_KEY", Fernet.generate_key().decode("ascii"))
    peer_uid = str(uuid.uuid4())
    created = client.post(
        "/api/sync/peers",
        headers=admin_headers,
        json={
            "peer_node_uid": peer_uid,
            "display_name": "Remote clinic",
            "allow_push": True,
            "allow_pull": True,
        },
    )
    assert created.status_code == 200, created.text

    token = "remote-issued-token-" + ("z" * 48)
    configured = client.put(
        f"/api/sync/peers/{peer_uid}/connection",
        headers=admin_headers,
        json={"remote_base_url": "https://remote.example.invalid:8765", "outbound_token": token},
    )
    assert configured.status_code == 200, configured.text
    assert configured.json()["credential_storage"] == "fernet_encrypted"
    assert configured.json()["transport_status"] == "disabled_until_manager_opt_in"

    with client.app.state.test_session_factory() as db:
        peer = db.scalar(select(SyncPeer).where(SyncPeer.peer_node_uid == peer_uid))
        assert peer is not None
        assert peer.outbound_token_ciphertext != token
        assert token not in peer.outbound_token_ciphertext
        assert decrypt_outbound_token(peer.outbound_token_ciphertext) == token

    listed = client.get("/api/sync/peers", headers=admin_headers)
    assert listed.status_code == 200
    listed_peer = next(item for item in listed.json()["peers"] if item["peer_node_uid"] == peer_uid)
    assert listed_peer["connection_configured"] is True
    assert listed_peer["remote_base_url"] == "https://remote.example.invalid:8765"
    assert token not in listed.text
    assert "outbound_token_ciphertext" not in listed.text

    cleared = client.delete(f"/api/sync/peers/{peer_uid}/connection", headers=admin_headers)
    assert cleared.status_code == 200
    assert cleared.json()["connection_configured"] is False
    with client.app.state.test_session_factory() as db:
        peer = db.scalar(select(SyncPeer).where(SyncPeer.peer_node_uid == peer_uid))
        assert peer.remote_base_url is None
        assert peer.outbound_token_ciphertext is None


def test_manager_cannot_save_peer_secret_without_encryption_key(client, admin_headers, monkeypatch):
    monkeypatch.delenv("VETMED_SYNC_CREDENTIAL_KEY", raising=False)
    peer_uid = str(uuid.uuid4())
    created = client.post(
        "/api/sync/peers",
        headers=admin_headers,
        json={
            "peer_node_uid": peer_uid,
            "display_name": "Remote clinic",
            "allow_push": True,
            "allow_pull": True,
        },
    )
    assert created.status_code == 200, created.text

    response = client.put(
        f"/api/sync/peers/{peer_uid}/connection",
        headers=admin_headers,
        json={"remote_base_url": "https://remote.example.invalid", "outbound_token": "x" * 64},
    )
    assert response.status_code == 503
    assert "sync encryption key" in response.text.lower()


def test_manager_can_enable_and_disable_outbound_transport(client, admin_headers, monkeypatch):
    monkeypatch.setenv("VETMED_SYNC_CREDENTIAL_KEY", Fernet.generate_key().decode("ascii"))
    peer_uid = str(uuid.uuid4())
    created = client.post(
        "/api/sync/peers",
        headers=admin_headers,
        json={
            "peer_node_uid": peer_uid,
            "display_name": "Outbound peer",
            "allow_push": True,
            "allow_pull": True,
        },
    )
    assert created.status_code == 200, created.text
    token = "remote-issued-token-" + ("q" * 48)
    configured = client.put(
        f"/api/sync/peers/{peer_uid}/connection",
        headers=admin_headers,
        json={"remote_base_url": "https://remote.example.invalid:8765", "outbound_token": token},
    )
    assert configured.status_code == 200, configured.text

    enabled = client.put(
        f"/api/sync/peers/{peer_uid}/transport",
        headers=admin_headers,
        json={"enabled": True},
    )
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["transport_enabled"] is True

    disabled = client.put(
        f"/api/sync/peers/{peer_uid}/transport",
        headers=admin_headers,
        json={"enabled": False},
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["transport_enabled"] is False

    listed = client.get("/api/sync/peers", headers=admin_headers)
    peer = next(item for item in listed.json()["peers"] if item["peer_node_uid"] == peer_uid)
    assert peer["transport_enabled"] is False
    assert token not in listed.text
    assert "outbound_token_ciphertext" not in listed.text


def test_manager_cannot_enable_outbound_transport_without_pull_permission(client, admin_headers, monkeypatch):
    monkeypatch.setenv("VETMED_SYNC_CREDENTIAL_KEY", Fernet.generate_key().decode("ascii"))
    peer_uid = str(uuid.uuid4())
    created = client.post(
        "/api/sync/peers",
        headers=admin_headers,
        json={
            "peer_node_uid": peer_uid,
            "display_name": "Push-only peer",
            "allow_push": True,
            "allow_pull": False,
        },
    )
    assert created.status_code == 200, created.text
    configured = client.put(
        f"/api/sync/peers/{peer_uid}/connection",
        headers=admin_headers,
        json={
            "remote_base_url": "https://remote.example.invalid:8765",
            "outbound_token": "remote-issued-token-" + ("q" * 48),
        },
    )
    assert configured.status_code == 200, configured.text

    response = client.put(
        f"/api/sync/peers/{peer_uid}/transport",
        headers=admin_headers,
        json={"enabled": True},
    )
    assert response.status_code == 409
    assert "not allowed to receive outbound events" in response.text
