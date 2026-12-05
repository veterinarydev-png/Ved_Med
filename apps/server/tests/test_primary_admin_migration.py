from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app import config as app_config


SERVER_ROOT = Path(__file__).resolve().parents[1]


def _alembic_config(database_url: str) -> Config:
    cfg = Config(str(SERVER_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVER_ROOT / "migrations"))
    cfg.set_main_option("prepend_sys_path", str(SERVER_ROOT))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def test_0013_migration_handles_columns_and_index_already_created_by_initial_metadata(
    tmp_path, monkeypatch
):
    database_url = f"sqlite:///{tmp_path / 'fresh.db'}"
    monkeypatch.setattr(app_config, "DATABASE_URL", database_url)
    cfg = _alembic_config(database_url)

    # Revision 0001 creates selected tables from current ORM metadata. Since
    # User now declares these fields/index, they can exist before revision 0013.
    command.upgrade(cfg, "0012_inventory_unit_conversions")

    engine = create_engine(database_url)
    try:
        before = inspect(engine)
        before_columns = {column["name"] for column in before.get_columns("users")}
        before_indexes = {index["name"] for index in before.get_indexes("users")}
        assert {"is_primary_admin", "must_change_password"} <= before_columns
        assert "uq_users_single_primary_admin" in before_indexes

        command.upgrade(cfg, "0014_invoice_inventory_posting")

        after = inspect(engine)
        after_columns = {column["name"] for column in after.get_columns("users")}
        after_indexes = {index["name"] for index in after.get_indexes("users")}
        assert {"is_primary_admin", "must_change_password"} <= after_columns
        assert "uq_users_single_primary_admin" in after_indexes
    finally:
        engine.dispose()


def test_0013_migration_adds_policy_to_existing_0012_database_and_preserves_users(
    tmp_path, monkeypatch
):
    database_url = f"sqlite:///{tmp_path / 'legacy.db'}"
    monkeypatch.setattr(app_config, "DATABASE_URL", database_url)
    cfg = _alembic_config(database_url)

    command.upgrade(cfg, "0012_inventory_unit_conversions")
    engine = create_engine(database_url)
    try:
        # Simulate a database created by the published pre-policy source, where
        # revision 0012 is current and the primary-admin columns do not exist.
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP INDEX IF EXISTS uq_users_single_primary_admin")
            connection.exec_driver_sql("ALTER TABLE users DROP COLUMN must_change_password")
            connection.exec_driver_sql("ALTER TABLE users DROP COLUMN is_primary_admin")

            rows = [
                ("disabled-admin", "Disabled Admin", "hash-disabled", True, False, "2026-01-01T00:00:00+00:00"),
                ("oldest-active-admin", "Oldest Active Admin", "hash-primary", True, True, "2026-02-01T00:00:00+00:00"),
                ("second-admin", "Second Admin", "hash-secondary", True, True, "2026-03-01T00:00:00+00:00"),
                ("clinic-staff", "Clinic Staff", "hash-staff", False, True, "2026-04-01T00:00:00+00:00"),
            ]
            for username, full_name, password_hash, is_admin, is_active, created_at in rows:
                connection.execute(
                    text(
                        "INSERT INTO users "
                        "(username, full_name, password_hash, is_admin, is_active, created_at) "
                        "VALUES (:username, :full_name, :password_hash, :is_admin, :is_active, :created_at)"
                    ),
                    {
                        "username": username,
                        "full_name": full_name,
                        "password_hash": password_hash,
                        "is_admin": is_admin,
                        "is_active": is_active,
                        "created_at": created_at,
                    },
                )

        command.upgrade(cfg, "0014_invoice_inventory_posting")

        with engine.connect() as connection:
            version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert version == "0014_invoice_inventory_posting"

            users = connection.execute(
                text(
                    "SELECT username, password_hash, is_admin, is_active, "
                    "is_primary_admin, must_change_password FROM users ORDER BY username"
                )
            ).mappings().all()
            by_username = {row["username"]: row for row in users}

            assert bool(by_username["oldest-active-admin"]["is_primary_admin"]) is True
            assert bool(by_username["oldest-active-admin"]["must_change_password"]) is False
            assert by_username["oldest-active-admin"]["password_hash"] == "hash-primary"
            assert bool(by_username["second-admin"]["is_primary_admin"]) is False
            assert bool(by_username["second-admin"]["must_change_password"]) is False
            assert bool(by_username["disabled-admin"]["is_primary_admin"]) is False
            assert bool(by_username["clinic-staff"]["is_primary_admin"]) is False
            assert all(not bool(row["must_change_password"]) for row in users)

        # The partial unique index must reject a second primary administrator.
        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO users "
                        "(username, full_name, password_hash, is_admin, is_active, created_at, "
                        "is_primary_admin, must_change_password) "
                        "VALUES ('duplicate-primary', 'Duplicate Primary', 'hash-duplicate', "
                        "TRUE, TRUE, :created_at, TRUE, FALSE)"
                    ),
                    {"created_at": datetime(2026, 5, 1, tzinfo=timezone.utc).isoformat()},
                )
    finally:
        engine.dispose()


def test_0013_migration_refuses_to_leave_existing_database_without_active_admin(
    tmp_path, monkeypatch
):
    database_url = f"sqlite:///{tmp_path / 'no-admin.db'}"
    monkeypatch.setattr(app_config, "DATABASE_URL", database_url)
    cfg = _alembic_config(database_url)

    command.upgrade(cfg, "0012_inventory_unit_conversions")
    engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP INDEX IF EXISTS uq_users_single_primary_admin")
            connection.exec_driver_sql("ALTER TABLE users DROP COLUMN must_change_password")
            connection.exec_driver_sql("ALTER TABLE users DROP COLUMN is_primary_admin")
            connection.execute(
                text(
                    "INSERT INTO users "
                    "(username, full_name, password_hash, is_admin, is_active, created_at) "
                    "VALUES ('disabled-admin', 'Disabled Admin', 'hash-disabled', TRUE, FALSE, :created_at)"
                ),
                {"created_at": datetime(2026, 1, 1, tzinfo=timezone.utc).isoformat()},
            )

        with pytest.raises(RuntimeError, match="no active administrator is available"):
            command.upgrade(cfg, "0014_invoice_inventory_posting")
    finally:
        engine.dispose()
