from __future__ import annotations


def test_staff_authentication_is_username_password_and_admin_provisioned(client, admin_headers):
    # Email and phone are deliberately not authentication identifiers.
    email_login = client.post(
        "/api/auth/login",
        json={"email": "staff@example.test", "password": "StaffPass!2026"},
    )
    phone_login = client.post(
        "/api/auth/login",
        json={"phone": "+201000000000", "password": "StaffPass!2026"},
    )
    assert email_login.status_code == 422
    assert phone_login.status_code == 422

    # There is no public self-service registration or external identity flow.
    self_registration = client.post(
        "/api/users",
        json={
            "username": "self-service",
            "full_name": "Self Service",
            "password": "StrongPass!2026",
        },
    )
    assert self_registration.status_code == 401
    for path in ("/api/auth/register", "/api/auth/otp", "/api/auth/google"):
        response = client.post(path, json={})
        assert response.status_code == 404

    # An administrator provisions the account, after which username/password works.
    created = client.post(
        "/api/users",
        headers=admin_headers,
        json={
            "username": "desk-user",
            "full_name": "Reception User",
            "password": "ReceptionPass!2026",
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["username"] == "desk-user"

    email_sign_in = client.post(
        "/api/auth/login",
        json={"email": "staff@example.test", "password": "ReceptionPass!2026"},
    )
    phone_sign_in = client.post(
        "/api/auth/login",
        json={"phone": "+201000000000", "password": "ReceptionPass!2026"},
    )
    username_sign_in = client.post(
        "/api/auth/login",
        json={"username": "desk-user", "password": "ReceptionPass!2026"},
    )
    assert email_sign_in.status_code == 422
    assert phone_sign_in.status_code == 422
    assert username_sign_in.status_code == 200, username_sign_in.text


def test_login_throttle_is_case_insensitive_for_the_same_account(client):
    from app.security import login_throttled, record_login_attempt

    factory = client.app.state.test_session_factory
    address = "192.0.2.45"
    with factory() as db:
        for _ in range(8):
            record_login_attempt(db, "Desk-User", address, False)
        db.commit()
        assert login_throttled(db, "dEsK-uSeR", address) is True


def test_session_expiry_normalizes_existing_timezone_offset():
    from datetime import datetime, timedelta, timezone
    from app.security import _utc_datetime

    local_expiry = datetime(2026, 12, 9, 15, 30, tzinfo=timezone(timedelta(hours=3)))
    assert _utc_datetime(local_expiry) == datetime(2026, 12, 9, 12, 30, tzinfo=timezone.utc)



def test_login_attempt_retention_prunes_records_older_than_30_days(client):
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import select
    from app.models import LoginAttempt
    from app.security import record_login_attempt

    factory = client.app.state.test_session_factory
    old_id = None
    with factory() as db:
        old = LoginAttempt(
            username="old-user",
            ip_address="192.0.2.1",
            succeeded=False,
            attempted_at=datetime.now(timezone.utc) - timedelta(days=31),
        )
        recent = LoginAttempt(
            username="recent-user",
            ip_address="192.0.2.2",
            succeeded=False,
            attempted_at=datetime.now(timezone.utc) - timedelta(days=1),
        )
        db.add_all([old, recent])
        db.flush()
        old_id = old.id
        record_login_attempt(db, "new-user", "192.0.2.3", False)
        db.commit()

    with factory() as db:
        ids = set(db.scalars(select(LoginAttempt.id)).all())
    assert old_id not in ids
    assert recent.id in ids



def test_login_attempt_retention_prunes_records_older_than_30_days(client):
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import select
    from app.models import LoginAttempt
    from app.security import record_login_attempt

    factory = client.app.state.test_session_factory
    with factory() as db:
        old = LoginAttempt(
            username="old-user",
            ip_address="192.0.2.1",
            succeeded=False,
            attempted_at=datetime.now(timezone.utc) - timedelta(days=31),
        )
        recent = LoginAttempt(
            username="recent-user",
            ip_address="192.0.2.2",
            succeeded=False,
            attempted_at=datetime.now(timezone.utc) - timedelta(days=1),
        )
        db.add_all([old, recent])
        db.flush()
        old_id = old.id
        recent_id = recent.id
        record_login_attempt(db, "new-user", "192.0.2.3", False)
        db.commit()

    with factory() as db:
        ids = set(db.scalars(select(LoginAttempt.id)).all())
    assert old_id not in ids
    assert recent_id in ids
