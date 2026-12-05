from __future__ import annotations

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app import main
from app.models import User, UserPermission
from app.schemas import BootstrapIn


def _remote_request(host: str = "203.0.113.42") -> Request:
    return Request({
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "https",
        "server": ("vetmed-test.invalid", 443),
        "client": (host, 54321),
        "root_path": "",
        "path": "/api/bootstrap",
        "raw_path": b"/api/bootstrap",
        "query_string": b"",
        "headers": [],
        "state": {},
    })


def _clear_test_users(session_factory) -> None:
    with session_factory() as db:
        db.query(UserPermission).delete()
        db.query(User).delete()
        db.commit()


def test_remote_bootstrap_stays_disabled_without_production_secret(client, monkeypatch, tmp_path):
    _clear_test_users(client.app.state.test_session_factory)
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setattr(main, "BOOTSTRAP_TOKEN", "")
    monkeypatch.setattr(main, "BOOTSTRAP_TOKEN_FILE", tmp_path / "bootstrap.token")
    main.BOOTSTRAP_TOKEN_FILE.write_text("local-only-token", encoding="utf-8")

    with client.app.state.test_session_factory() as db:
        with pytest.raises(HTTPException) as error:
            main.bootstrap(
                BootstrapIn(
                    token="local-only-token",
                    username="cloudadmin",
                    full_name="Cloud Admin",
                    password="CloudAdminStrongPass!2026",
                ),
                _remote_request(),
                db,
            )
    assert error.value.status_code == 403


def test_remote_bootstrap_accepts_configured_secret_only_once(client, monkeypatch, tmp_path):
    _clear_test_users(client.app.state.test_session_factory)
    secret = "r" * 64
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setattr(main, "BOOTSTRAP_TOKEN", secret)
    monkeypatch.setattr(main, "BOOTSTRAP_TOKEN_FILE", tmp_path / "bootstrap.token")

    with client.app.state.test_session_factory() as db:
        user = main.bootstrap(
            BootstrapIn(
                token=secret,
                username="cloudadmin",
                full_name="Cloud Admin",
                password="CloudAdminStrongPass!2026",
            ),
            _remote_request(),
            db,
        )
        assert user.is_admin is True
        assert user.is_primary_admin is True

        with pytest.raises(HTTPException) as error:
            main.bootstrap(
                BootstrapIn(
                    token=secret,
                    username="anotheradmin",
                    full_name="Another Admin",
                    password="AnotherAdminStrongPass!2026",
                ),
                _remote_request(),
                db,
            )
    assert error.value.status_code == 409



def _local_request(origin: str = "tauri://localhost") -> Request:
    return Request({
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "server": ("127.0.0.1", 8765),
        "client": ("127.0.0.1", 54321),
        "root_path": "",
        "path": "/api/bootstrap",
        "raw_path": b"/api/bootstrap",
        "query_string": b"",
        "headers": [(b"origin", origin.encode("ascii"))],
        "state": {},
    })


def test_local_desktop_bootstrap_needs_no_copy_pasted_token_once(client, monkeypatch, tmp_path):
    _clear_test_users(client.app.state.test_session_factory)
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setattr(main, "BOOTSTRAP_TOKEN", "")
    monkeypatch.setattr(main, "BOOTSTRAP_TOKEN_FILE", tmp_path / "bootstrap.token")
    main.BOOTSTRAP_TOKEN_FILE.write_text("local-secret-not-shown-to-user", encoding="utf-8")

    with client.app.state.test_session_factory() as db:
        user = main.bootstrap(
            BootstrapIn(username="localadmin", full_name="Local Clinic Admin", password="LocalAdminStrongPass!2026"),
            _local_request(), db,
        )
        assert user.is_admin is True
        assert user.is_primary_admin is True
        with pytest.raises(HTTPException) as error:
            main.bootstrap(
                BootstrapIn(username="secondadmin", full_name="Second Admin", password="SecondAdminStrongPass!2026"),
                _local_request(), db,
            )
    assert error.value.status_code == 409
    assert not main.BOOTSTRAP_TOKEN_FILE.exists()


def test_local_bootstrap_rejects_tokenless_requests_from_untrusted_origins(client, monkeypatch, tmp_path):
    _clear_test_users(client.app.state.test_session_factory)
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setattr(main, "BOOTSTRAP_TOKEN", "")
    monkeypatch.setattr(main, "BOOTSTRAP_TOKEN_FILE", tmp_path / "bootstrap.token")
    with client.app.state.test_session_factory() as db:
        with pytest.raises(HTTPException) as error:
            main.bootstrap(
                BootstrapIn(username="attacker", full_name="Untrusted Origin", password="UntrustedOriginStrongPass!2026"),
                _local_request("https://attacker.example"), db,
            )
    assert error.value.status_code == 403


def test_bootstrap_status_reports_first_run_without_exposing_secrets(client, monkeypatch):
    _clear_test_users(client.app.state.test_session_factory)
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setattr(main, "BOOTSTRAP_TOKEN", "")
    with client.app.state.test_session_factory() as db:
        status = main.bootstrap_status(_local_request(), db)
    assert status == {
        "setup_required": True, "local_setup_allowed": True,
        "remote_setup_allowed": False, "token_required": False,
    }
