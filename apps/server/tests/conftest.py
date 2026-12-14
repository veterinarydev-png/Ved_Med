from __future__ import annotations

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import (
    Base, SQLITE_VISIT_ANESTHESIA_GUARD, get_db, sqlite_request_needs_write_lock,
    acquire_sqlite_write_lock, release_sqlite_write_lock,
)
from app.main import app
from app.models import User, UserPermission
from app.security import hash_password


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    @event.listens_for(engine, "connect")
    def _configure_test_sqlite(connection, _record):
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=15000")
        finally:
            cursor.close()

    @event.listens_for(engine, "connect")
    def _enable_test_sqlite_integrity(connection, _record):
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=15000")
        finally:
            cursor.close()
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    with engine.begin() as connection:
        connection.exec_driver_sql(SQLITE_VISIT_ANESTHESIA_GUARD)
        connection.exec_driver_sql("CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_events BEGIN SELECT RAISE(ABORT, 'audit_events are append-only'); END")
        connection.exec_driver_sql("CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_events BEGIN SELECT RAISE(ABORT, 'audit_events are append-only'); END")
        connection.exec_driver_sql("CREATE TRIGGER cashbook_entries_no_update BEFORE UPDATE ON cashbook_entries BEGIN SELECT RAISE(ABORT, 'cashbook_entries are append-only'); END")
        connection.exec_driver_sql("CREATE TRIGGER cashbook_entries_no_delete BEFORE DELETE ON cashbook_entries BEGIN SELECT RAISE(ABORT, 'cashbook_entries are append-only'); END")
        connection.exec_driver_sql("CREATE TRIGGER supplier_returns_snapshot_no_update BEFORE UPDATE ON supplier_returns WHEN (NEW.return_code IS NOT OLD.return_code AND NOT (substr(OLD.return_code, 1, 8) = 'SRT-TMP-' AND NEW.return_code = 'SRT-' || printf('%06d', OLD.id))) OR NEW.supplier IS NOT OLD.supplier OR NEW.credit_note_number IS NOT OLD.credit_note_number OR NEW.reason IS NOT OLD.reason OR NEW.total_credit IS NOT OLD.total_credit OR NEW.created_by IS NOT OLD.created_by OR NEW.created_at IS NOT OLD.created_at OR NEW.status NOT IN ('issued', 'partially_settled', 'settled') OR (OLD.status = 'settled' AND NEW.status <> 'settled') OR (OLD.status = 'partially_settled' AND NEW.status = 'issued') BEGIN SELECT RAISE(ABORT, 'supplier_returns are append-only except valid settlement status transitions'); END")
        connection.exec_driver_sql("CREATE TRIGGER supplier_returns_no_delete BEFORE DELETE ON supplier_returns BEGIN SELECT RAISE(ABORT, 'supplier_returns are append-only'); END")
        connection.exec_driver_sql("CREATE TRIGGER supplier_return_lines_no_update BEFORE UPDATE ON supplier_return_lines BEGIN SELECT RAISE(ABORT, 'supplier_return_lines are append-only'); END")
        connection.exec_driver_sql("CREATE TRIGGER supplier_return_lines_no_delete BEFORE DELETE ON supplier_return_lines BEGIN SELECT RAISE(ABORT, 'supplier_return_lines are append-only'); END")
        connection.exec_driver_sql("CREATE TRIGGER supplier_credit_settlements_no_update BEFORE UPDATE ON supplier_credit_settlements BEGIN SELECT RAISE(ABORT, 'supplier_credit_settlements are append-only'); END")
        connection.exec_driver_sql("CREATE TRIGGER supplier_credit_settlements_no_delete BEFORE DELETE ON supplier_credit_settlements BEGIN SELECT RAISE(ABORT, 'supplier_credit_settlements are append-only'); END")
        connection.exec_driver_sql("CREATE TRIGGER stock_movements_no_update BEFORE UPDATE ON stock_movements BEGIN SELECT RAISE(ABORT, 'stock_movements are append-only'); END")
        connection.exec_driver_sql("CREATE TRIGGER stock_movements_no_delete BEFORE DELETE ON stock_movements BEGIN SELECT RAISE(ABORT, 'stock_movements are append-only'); END")
        connection.exec_driver_sql("CREATE TRIGGER inventory_dispenses_no_update BEFORE UPDATE ON inventory_dispenses BEGIN SELECT RAISE(ABORT, 'inventory_dispenses are append-only'); END")
        connection.exec_driver_sql("CREATE TRIGGER inventory_dispenses_no_delete BEFORE DELETE ON inventory_dispenses BEGIN SELECT RAISE(ABORT, 'inventory_dispenses are append-only'); END")
        connection.exec_driver_sql("CREATE TRIGGER inventory_unit_conversions_immutable_update BEFORE UPDATE ON inventory_unit_conversions WHEN NEW.inventory_item_id IS NOT OLD.inventory_item_id OR NEW.unit_label IS NOT OLD.unit_label OR NEW.base_units_per_package IS NOT OLD.base_units_per_package OR NEW.version IS NOT OLD.version OR NEW.created_by IS NOT OLD.created_by OR NEW.created_at IS NOT OLD.created_at OR (OLD.is_active = 0 AND NEW.is_active <> OLD.is_active) BEGIN SELECT RAISE(ABORT, 'inventory unit conversion definitions are immutable'); END")
        connection.exec_driver_sql("CREATE TRIGGER inventory_unit_conversions_no_delete BEFORE DELETE ON inventory_unit_conversions BEGIN SELECT RAISE(ABORT, 'inventory unit conversions cannot be deleted'); END")
    sentinel = object()
    previous_test_session_factory = getattr(app.state, "test_session_factory", sentinel)
    previous_get_db_override = app.dependency_overrides.get(get_db, sentinel)
    app.state.test_session_factory = TestingSession

    def override_get_db(request: Request):
        db = TestingSession()
        locked = sqlite_request_needs_write_lock(request, db.get_bind())
        if locked:
            acquire_sqlite_write_lock()
        try:
            yield db
        finally:
            db.close()
            if locked:
                release_sqlite_write_lock()

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestingSession() as db:
            admin = User(username="admin", full_name="Clinic Admin", password_hash=hash_password("StrongPass!2026"), is_admin=True, staff_role="admin", is_primary_admin=True)
            staff = User(username="staff", full_name="Clinic Staff", password_hash=hash_password("StaffPass!2026"), is_admin=False)
            db.add_all([admin, staff])
            db.flush()
            for key in ["owners.view", "owners.create", "pets.view", "pets.create", "visits.view", "visits.create", "vitals.create", "diagnoses.create", "prescriptions.create", "vaccinations.create", "medical_history.edit", "followups.create", "attachments.create", "attachments.view"]:
                db.add(UserPermission(user_id=staff.id, permission_key=key, allowed=True))
            db.commit()
        with TestClient(app) as test_client:
            yield test_client
    finally:
        if previous_get_db_override is sentinel:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous_get_db_override

        if previous_test_session_factory is sentinel:
            if hasattr(app.state, "test_session_factory"):
                del app.state.test_session_factory
        else:
            app.state.test_session_factory = previous_test_session_factory

        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def auth(client, username="admin", password="StrongPass!2026"):
    response = client.post("/api/auth/login", json={"username": username, "password": password, "device_id": "TEST-PC"})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}", "X-Device-ID": "TEST-PC"}


@pytest.fixture()
def admin_headers(client):
    return auth(client)


@pytest.fixture()
def staff_headers(client):
    return auth(client, "staff", "StaffPass!2026")
