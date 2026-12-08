from __future__ import annotations

"""Local-only acceptance: two independent device sessions share one PostgreSQL clinic API."""

import os
import tempfile
from pathlib import Path


def main() -> int:
    database_url = os.environ.get("VETMED_SHARED_DB_URL", "").strip()
    if not database_url.startswith(("postgresql://", "postgresql+psycopg://", "postgres://")):
        raise RuntimeError("VETMED_SHARED_DB_URL must point to the isolated PostgreSQL 17 CI service")

    root = Path(__file__).resolve().parents[1]
    server_dir = root / "apps" / "server"
    os.environ.update(
        {
            "PYTHONPATH": str(server_dir),
            "VETMED_ENV": "development",
            "VETMED_DATABASE_URL": database_url,
            "VETMED_MIGRATION_DATABASE_URL": database_url,
        }
    )

    import sys

    sys.path.insert(0, str(server_dir))

    # Initialize the data paths before Alembic imports app.config. Otherwise
    # the bootstrap-token path is cached from the runner's default directory.
    bootstrap_data_root = Path(tempfile.mkdtemp(prefix="vetmed-shared-clinic-data-"))
    server_data_dir = bootstrap_data_root / "server-data"
    server_data_dir.mkdir(parents=True, exist_ok=True)
    os.environ["VETMED_DATA_DIR"] = str(server_data_dir)
    os.environ["VETMED_BOOTSTRAP_TOKEN_FILE"] = str(server_data_dir / "bootstrap.token")

    from alembic import command
    from alembic.config import Config

    alembic_cfg = Config(str(server_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(server_dir / "migrations"))
    alembic_cfg.set_main_option("prepend_sys_path", str(server_dir))
    alembic_cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(alembic_cfg, "head")
    print("[PASS] Shared clinic PostgreSQL database migrated to Alembic head")

    with tempfile.TemporaryDirectory(prefix="vetmed-shared-clinic-") as data_root:

        from fastapi.testclient import TestClient
        from sqlalchemy import select

        from app.main import app
        from app.database import SessionLocal
        from app.models import AuthSession, User

        password = "Long-Shared-Clinic-Password-2026!"
        with TestClient(app, base_url="http://127.0.0.1") as client:
            bootstrap_token_file = server_data_dir / "bootstrap.token"
            bootstrap_token = bootstrap_token_file.read_text(encoding="utf-8").strip()
            assert len(bootstrap_token) >= 32, "The isolated bootstrap token was not generated securely"
            bootstrap = client.post(
                "/api/bootstrap",
                json={
                    "token": bootstrap_token,
                    "username": "shared-admin",
                    "full_name": "Shared Clinic Administrator",
                    "password": password,
                },
            )
            assert bootstrap.status_code == 200, f"Bootstrap failed: {bootstrap.status_code} {bootstrap.text}"

            login_a = client.post(
                "/api/auth/login",
                json={"username": "shared-admin", "password": password, "device_id": "CI-DESKTOP-A"},
            )
            login_b = client.post(
                "/api/auth/login",
                json={"username": "shared-admin", "password": password, "device_id": "CI-DESKTOP-B"},
            )
            assert login_a.status_code == 200, f"Desktop A login failed: {login_a.status_code} {login_a.text}"
            assert login_b.status_code == 200, f"Desktop B login failed: {login_b.status_code} {login_b.text}"

            token_a = login_a.json()["access_token"]
            token_b = login_b.json()["access_token"]
            assert token_a != token_b, "Independent desktop sessions must receive distinct tokens"
            headers_a = {"Authorization": f"Bearer {token_a}"}
            headers_b = {"Authorization": f"Bearer {token_b}"}

            owner = client.post(
                "/api/owners",
                headers=headers_a,
                json={
                    "full_name": "Shared Session Synthetic Owner",
                    "phone": "+201000000901",
                    "email": "shared-session@example.invalid",
                    "address": "Synthetic CI record",
                },
            )
            assert owner.status_code == 200, f"Desktop A owner creation failed: {owner.status_code} {owner.text}"
            owner_id = owner.json()["id"]

            visible_to_b = client.get("/api/owners", headers=headers_b)
            assert visible_to_b.status_code == 200, f"Desktop B could not read shared owners: {visible_to_b.status_code} {visible_to_b.text}"
            assert any(row["id"] == owner_id for row in visible_to_b.json()), "Desktop B did not see the record created by Desktop A"

            detail_b = client.get(f"/api/owners/{owner_id}", headers=headers_b)
            assert detail_b.status_code == 200, f"Desktop B could not open the shared owner record: {detail_b.status_code} {detail_b.text}"

            pet = client.post(
                f"/api/owners/{owner_id}/pets",
                headers=headers_b,
                json={"name": "Shared Session Synthetic Patient", "species": "Dog"},
            )
            assert pet.status_code == 200, f"Desktop B pet creation failed: {pet.status_code} {pet.text}"

            visible_to_a = client.get("/api/owners", headers=headers_a)
            assert visible_to_a.status_code == 200, f"Desktop A session stopped responding: {visible_to_a.status_code} {visible_to_a.text}"
            detail_a = client.get(f"/api/owners/{owner_id}", headers=headers_a)
            assert detail_a.status_code == 200, f"Desktop A could not read the owner updated by Desktop B: {detail_a.status_code} {detail_a.text}"
            assert any(row["id"] == pet.json()["id"] for row in detail_a.json()["pets"]), "Desktop A did not see the pet created by Desktop B"

            with SessionLocal() as db:
                user = db.scalar(select(User).where(User.username == "shared-admin"))
                assert user is not None
                active_sessions = db.scalars(
                    select(AuthSession).where(
                        AuthSession.user_id == user.id,
                        AuthSession.revoked_at.is_(None),
                    )
                ).all()
                active_devices = {session.device_id for session in active_sessions}
                assert {"CI-DESKTOP-A", "CI-DESKTOP-B"}.issubset(active_devices), (
                    f"Expected two independent active sessions, got {sorted(active_devices)}"
                )

            logout_a = client.post("/api/auth/logout", headers=headers_a)
            assert logout_a.status_code == 200, f"Desktop A logout failed: {logout_a.status_code} {logout_a.text}"
            rejected_a = client.get("/api/owners", headers=headers_a)
            still_live_b = client.get("/api/owners", headers=headers_b)
            assert rejected_a.status_code == 401, f"Logged-out Desktop A token remained valid: {rejected_a.status_code}"
            assert still_live_b.status_code == 200, f"Logging out Desktop A invalidated Desktop B: {still_live_b.status_code} {still_live_b.text}"

            with SessionLocal() as db:
                remaining = db.scalars(
                    select(AuthSession).where(
                        AuthSession.user_id == user.id,
                        AuthSession.revoked_at.is_(None),
                    )
                ).all()
                assert {session.device_id for session in remaining} == {"CI-DESKTOP-B"}

            print("[PASS] Two independent desktop sessions shared the same clinic records")
            print("[PASS] Each session received its own token and server-side session row")
            print("[PASS] Logging out Desktop A did not revoke Desktop B")
            print("[PASS] Shared clinic session acceptance completed")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
