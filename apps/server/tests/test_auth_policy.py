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
