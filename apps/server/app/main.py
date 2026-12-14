from __future__ import annotations

import asyncio
import secrets
import hashlib
import json
import os
import tempfile
from io import BytesIO
import re
import uuid
from contextlib import asynccontextmanager
from functools import wraps
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import and_, case, func, inspect, or_, select, text as sql_text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload
from .database import SessionLocal

from .audit import append_audit, verify_audit_chain
from .backup_tool import (
    acquire_sqlite_write_lock,
    release_sqlite_write_lock,
    coordinated_backup_lock,
    coordinated_file_mutation_lock,
    create_backup as create_encrypted_backup,
    decrypt_backup,
    sha256 as backup_sha256,
)
from .config import (
    APP_ENV, BACKUP_DIR, BACKUP_DIR_CONFIGURED, BOOTSTRAP_TOKEN_FILE, CLINIC_NAME, CURRENCY,
    DATABASE_URL, DATA_DIR, DEFAULT_ROLE_PERMISSIONS, PERMISSION_KEYS,
)
from .database import Base, SQLITE_VISIT_ANESTHESIA_GUARD, engine, get_db
from .models import (
    AnesthesiaObservation, AnesthesiaRecord, Attachment, AuthSession, AuditEvent, CashbookEntry,
    Diagnosis, DiagnosticTest, Expense, FollowUp, Hospitalization, InventoryAdjustment, InventoryBatch,
    InventoryItem, InventoryDispense, InventoryReceipt, InventoryUnitConversion, SupplierCreditSettlement, SupplierReturn, SupplierReturnLine, StockMovement, ClinicProfile, Invoice, InvoiceItem, LoginAttempt,
    Owner, Payment, Pet, Prescription, ProcedureRecord, ProfilePhoto, User, UserPermission,
    UserProfilePhoto, Vaccination, Visit, VitalSign,
)
from .schemas import (
    AnesthesiaObservationIn, AnesthesiaRecordCreateIn, AnesthesiaRecordIn, AnesthesiaRecordOut, BootstrapIn, ClinicProfileUpdate, DiagnosisIn, DiagnosticTestIn, DischargeIn, FollowUpIn, HospitalizationIn,
    BackupPassphraseIn, ExpenseCreate, InventoryAdjustmentCreate, InventoryItemCreate, InventoryItemUpdate, InventoryUnitConversionCreate, InventoryReceiptCreate, InventoryReceiptPay, InventoryStocktake, SupplierCreditSettlementCreate, SupplierReturnCreate,
    InvoiceCreate, ChangePasswordIn, LoginIn, MedicalHistoryIn, OpeningBalanceCreate, OwnerCreate, OwnerOut, PaymentIn, PetCreate,
    PetOut, PermissionIn, PrescriptionIn, ProcedureIn, RefundIn, UserCreate, UserOut,
    VaccinationIn, VisitCreate, VisitOut, VitalIn,
)
from .schema_guard import assert_database_schema_current
from .security import (
    get_current_user, hash_password, issue_session, login_throttled,
    record_login_attempt, require_permission, token_digest, verify_password, _utc_datetime,
)
from .models import utcnow

@asynccontextmanager
async def lifespan(application: FastAPI):
    # Development uses create_all for instant local startup. Production is PostgreSQL + Alembic only.
    if APP_ENV == "production" and engine.dialect.name != "postgresql":
        raise RuntimeError("Production Vet med must use PostgreSQL; SQLite is single-process development only")
    if APP_ENV != "production":
        Base.metadata.create_all(bind=engine)

        # Local-first databases may predate Alembic-managed deployments. create_all()
        # does not add columns to existing tables, so evolve the users table safely
        # before ORM queries start using the primary-admin/password-policy fields.
        user_columns = {column["name"] for column in inspect(engine).get_columns("users")}
        with engine.begin() as connection:
            if "is_primary_admin" not in user_columns:
                connection.exec_driver_sql(
                    "ALTER TABLE users ADD COLUMN is_primary_admin BOOLEAN NOT NULL DEFAULT FALSE"
                )
            if "must_change_password" not in user_columns:
                connection.exec_driver_sql(
                    "ALTER TABLE users ADD COLUMN must_change_password BOOLEAN NOT NULL DEFAULT FALSE"
                )
            connection.exec_driver_sql(
                "UPDATE users SET is_primary_admin = TRUE "
                "WHERE id = ("
                "SELECT id FROM users WHERE is_admin = TRUE AND is_active = TRUE "
                "ORDER BY created_at ASC, id ASC LIMIT 1"
                ") AND NOT EXISTS (SELECT 1 FROM users WHERE is_primary_admin = TRUE)"
            )
            connection.exec_driver_sql(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_users_single_primary_admin "
                "ON users (is_primary_admin) WHERE is_primary_admin = TRUE"
            )

        # Fail closed when a development database contains foreign-currency invoices.
        # Existing values are never relabeled as EGP without an audited FX conversion.
        with SessionLocal() as db:
            foreign_invoice_count = db.scalar(
                select(func.count()).select_from(Invoice).where(Invoice.currency != "EGP")
            ) or 0
            if foreign_invoice_count:
                raise RuntimeError(
                    f"Vet med found {foreign_invoice_count} non-EGP invoice(s). "
                    "The amounts were not relabeled. Reconcile legacy invoices using documented "
                    "historical exchange rates before starting the EGP-only build."
                )
            clinic_profile = db.get(ClinicProfile, 1)
            if clinic_profile and clinic_profile.currency != "EGP":
                clinic_profile.currency = "EGP"
                db.commit()

            # Local-first SQLite databases use create_all rather than production
            # Alembic startup. Backfill any legacy invoice payments/refunds once.
            for payment in db.scalars(select(Payment).order_by(Payment.id)):
                is_refund = payment.kind == "refund"
                source_type = "refund" if is_refund else "payment"
                exists = db.scalar(
                    select(CashbookEntry.id).where(
                        CashbookEntry.source_type == source_type,
                        CashbookEntry.source_id == payment.id,
                    ).limit(1)
                )
                if exists:
                    continue
                prefix = "REF" if is_refund else "PAY"
                db.add(CashbookEntry(
                    entry_code=f"CB-{prefix}-{payment.id:010d}",
                    direction="expense" if is_refund else "income",
                    source_type=source_type, source_id=payment.id,
                    category="invoice_refund" if is_refund else "invoice_payment",
                    description=f"Invoice #{payment.invoice_id} refund" if is_refund else f"Invoice #{payment.invoice_id} payment",
                    amount=payment.amount, currency=CURRENCY, method=payment.method,
                    reference=payment.reference, occurred_at=payment.paid_at,
                    created_by=payment.created_by, created_at=payment.paid_at,
                ))
            db.commit()
        with engine.begin() as connection:
            if engine.dialect.name == "sqlite":
                connection.exec_driver_sql(SQLITE_VISIT_ANESTHESIA_GUARD)
                connection.exec_driver_sql("CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_events BEGIN SELECT RAISE(ABORT, 'audit_events are append-only'); END")
                connection.exec_driver_sql("CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_events BEGIN SELECT RAISE(ABORT, 'audit_events are append-only'); END")
                connection.exec_driver_sql("CREATE TRIGGER IF NOT EXISTS cashbook_entries_no_update BEFORE UPDATE ON cashbook_entries BEGIN SELECT RAISE(ABORT, 'cashbook_entries are append-only'); END")
                connection.exec_driver_sql("CREATE TRIGGER IF NOT EXISTS cashbook_entries_no_delete BEFORE DELETE ON cashbook_entries BEGIN SELECT RAISE(ABORT, 'cashbook_entries are append-only'); END")
                connection.exec_driver_sql("CREATE TRIGGER IF NOT EXISTS stock_movements_no_update BEFORE UPDATE ON stock_movements BEGIN SELECT RAISE(ABORT, 'stock_movements are append-only'); END")
                connection.exec_driver_sql("CREATE TRIGGER IF NOT EXISTS stock_movements_no_delete BEFORE DELETE ON stock_movements BEGIN SELECT RAISE(ABORT, 'stock_movements are append-only'); END")
                connection.exec_driver_sql("CREATE TRIGGER IF NOT EXISTS inventory_dispenses_no_update BEFORE UPDATE ON inventory_dispenses BEGIN SELECT RAISE(ABORT, 'inventory_dispenses are append-only'); END")
                connection.exec_driver_sql("CREATE TRIGGER IF NOT EXISTS inventory_dispenses_no_delete BEFORE DELETE ON inventory_dispenses BEGIN SELECT RAISE(ABORT, 'inventory_dispenses are append-only'); END")
    if not BOOTSTRAP_TOKEN_FILE.exists():
        token = secrets.token_urlsafe(36)
        BOOTSTRAP_TOKEN_FILE.write_text(token, encoding="utf-8")
        try:
            BOOTSTRAP_TOKEN_FILE.chmod(0o600)
        except OSError:
            pass
        print(f"Vet med one-time bootstrap token saved to: {BOOTSTRAP_TOKEN_FILE}")
    yield


class RequestBodyTooLarge(Exception):
    pass


class RequestBodyLimitMiddleware:
    """Reject oversized HTTP bodies before FastAPI parses multipart uploads."""

    def __init__(self, app, max_body_bytes: int = 32 * 1024 * 1024):
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        raw_length = headers.get(b"content-length")
        if raw_length is not None:
            try:
                declared_length = int(raw_length)
            except (TypeError, ValueError):
                await self._reject(send, 400, "Invalid Content-Length header")
                return
            if declared_length < 0:
                await self._reject(send, 400, "Invalid Content-Length header")
                return
            if declared_length > self.max_body_bytes:
                await self._reject(send, 413, "Request body exceeds the 32 MiB limit")
                return

        received_bytes = 0
        response_started = False

        async def limited_receive():
            nonlocal received_bytes
            message = await receive()
            if message.get("type") == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > self.max_body_bytes:
                    raise RequestBodyTooLarge()
            return message

        async def tracked_send(message):
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except RequestBodyTooLarge:
            if not response_started:
                await self._reject(send, 413, "Request body exceeds the 32 MiB limit")

    @staticmethod
    async def _reject(send, status_code: int, detail: str):
        body = json.dumps({"detail": detail}).encode("utf-8")
        await send({
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        })
        await send({"type": "http.response.body", "body": body})


app = FastAPI(
    title="Vet med API", version="0.4.21", description="LAN-first veterinary clinic management API", lifespan=lifespan,
    docs_url=None if APP_ENV == "production" else "/docs",
    redoc_url=None if APP_ENV == "production" else "/redoc",
    openapi_url=None if APP_ENV == "production" else "/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["tauri://localhost", "http://tauri.localhost", "https://tauri.localhost", "http://localhost:1420", "http://127.0.0.1:1420"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Device-ID", "X-Bootstrap-Token"],
)
# Global cap is slightly above the 25 MiB attachment allowance to account for
# multipart boundaries and headers; this runs before multipart parsing/temp files.
app.add_middleware(RequestBodyLimitMiddleware, max_body_bytes=32 * 1024 * 1024)


@app.middleware("http")
async def record_denied_access(request: Request, call_next):
    response = await call_next(request)
    permission = getattr(request.state, "denied_permission", None)
    actor_id = getattr(request.state, "user_id", None)
    is_denied = response.status_code == 403 and permission
    is_untracked_api_action = (
        actor_id
        and request.url.path.startswith("/api/")
        and not request.url.path.startswith("/api/audit/")
        and not getattr(request.state, "audit_event_written", False)
    )
    if is_denied or is_untracked_api_action:
        session_factory = getattr(request.app.state, "test_session_factory", SessionLocal)
        db = session_factory()
        try:
            actor = db.get(User, actor_id) if actor_id else None
            if is_denied:
                device, ip = request_context(request)
                append_audit(
                    db, actor=actor, action="ACCESS_DENIED", entity_type="permission",
                    entity_id=permission,
                    new_value={"path": request.url.path, "method": request.method},
                    device_id=device, ip_address=ip,
                )
            elif actor:
                # Detailed business events are written by log_event. This fallback
                # records authenticated API actions that do not have a route-specific
                # audit entry, without storing request bodies or sensitive values.
                log_event(
                    db, request, actor, "API_REQUEST", "api_request",
                    request.url.path, field_name=request.method,
                    new_value={"status_code": response.status_code},
                )
            db.commit()
            request.state.audit_event_written = True
        except Exception:
            db.rollback()
        finally:
            db.close()
    return response


def request_context(request: Request) -> tuple[str, str]:
    device_id = request.headers.get("X-Device-ID", "unknown")[:120]
    ip = request.client.host if request.client else "unknown"
    return device_id, ip


def log_event(
    db: Session, request: Request, actor: User | None, action: str,
    entity_type: str, entity_id: int | str | None = None,
    field_name: str | None = None, old_value=None, new_value=None,
) -> None:
    device, ip = request_context(request)
    append_audit(
        db, actor=actor, action=action, entity_type=entity_type,
        entity_id=entity_id, field_name=field_name, old_value=old_value,
        new_value=new_value, device_id=device, ip_address=ip,
    )
    request.state.audit_event_written = True


def next_code(db: Session, model, field: str, prefix: str) -> str:
    # Temporary unique value satisfies NOT NULL/UNIQUE before INSERT. Replace it
    # after flush with a code derived from the DB-generated primary key, avoiding
    # count()+1 collisions when several clinic PCs create records concurrently.
    # Keep the temporary value within the actual database column length: PostgreSQL
    # enforces VARCHAR(n), unlike SQLite's developer/test database.
    temporary = f"{prefix}-TMP-{uuid.uuid4().hex[:16].upper()}"
    max_length = model.__table__.c[field].type.length
    if max_length is not None and len(temporary) > max_length:
        raise ValueError(
            f"Temporary {model.__name__}.{field} code exceeds its {max_length}-character column"
        )
    return temporary


def finalize_code(row, field: str, prefix: str) -> None:
    setattr(row, field, f"{prefix}-{row.id:06d}")


def ensure_pet_access(db: Session, pet_id: int) -> Pet:
    pet = db.get(Pet, pet_id)
    if not pet or pet.archived:
        raise HTTPException(404, "Pet not found")
    return pet


def ensure_parent_pet_view(db: Session, user: User, pet_id: int) -> Pet:
    pet = ensure_pet_access(db, pet_id)
    if not user.is_admin and not _has_permission(db, user.id, "pets.view"):
        raise HTTPException(403, "Pet record view permission is required")
    return pet


def ensure_visit_scope(db: Session, user: User, visit_id: int) -> Visit:
    visit = db.get(Visit, visit_id)
    if not visit:
        raise HTTPException(404, "Visit not found")
    ensure_parent_pet_view(db, user, visit.pet_id)
    return visit


def money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def clinic_today() -> date:
    return datetime.now(ZoneInfo("Africa/Cairo")).date()


def stock_quantity(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.001"))


def stock_unit_cost(value: Decimal) -> Decimal:
    """Keep fractional per-base-unit costs without prematurely rounding to cents."""
    return Decimal(value).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)


def _create_stock_movement(
    db: Session, *, item_id: int, batch_id: int, source_type: str,
    source_id: int, direction: str, quantity: Decimal, unit_cost: Decimal,
    reason: str, created_by: int, occurred_at: datetime | None = None,
) -> StockMovement:
    movement = StockMovement(
        movement_code=f"SM-{uuid.uuid4().hex[:16].upper()}",
        item_id=item_id, batch_id=batch_id, source_type=source_type, source_id=source_id,
        direction=direction, quantity=stock_quantity(quantity), unit_cost=stock_unit_cost(unit_cost),
        reason=reason[:500], occurred_at=occurred_at or utcnow(), created_by=created_by,
    )
    db.add(movement)
    db.flush()
    return movement


def _create_cashbook_entry(
    db: Session, *, direction: str, source_type: str, source_id: int,
    category: str, description: str, amount: Decimal, method: str,
    reference: str | None, occurred_at: datetime, created_by: int | None,
) -> CashbookEntry:
    entry = CashbookEntry(
        # The final code is assigned before INSERT so the append-only trigger
        # never needs a follow-up UPDATE after the row is written.
        entry_code=f"CB-{uuid.uuid4().hex[:12].upper()}",
        direction=direction, source_type=source_type, source_id=source_id,
        category=category, description=description[:240], amount=money(amount),
        currency=CURRENCY, method=method, reference=reference,
        occurred_at=occurred_at, created_by=created_by,
    )
    db.add(entry)
    db.flush()
    return entry


@app.get("/health")
def health():
    return {"status": "ok", "service": "vetmed-api", "version": app.version}


@app.get("/health/ready")
def readiness():
    """Readiness probe: verify the configured database and local file store."""
    session_factory = getattr(app.state, "test_session_factory", SessionLocal)
    try:
        with session_factory() as db:
            db.execute(sql_text("SELECT 1"))
            if APP_ENV == "production":
                server_root = Path(__file__).resolve().parents[1]
                assert_database_schema_current(db.connection(), server_root)
        uploads = DATA_DIR / "uploads"
        uploads.mkdir(parents=True, exist_ok=True)
        if not uploads.is_dir() or not os.access(uploads, os.W_OK):
            raise OSError("Local upload store is not writable")
    except Exception:
        raise HTTPException(503, "Vet med is not ready: database, schema or file storage unavailable")
    return {"status": "ready", "service": "vetmed-api", "version": app.version, "database": "reachable", "storage": "writable"}


_BACKUP_FILENAME_PATTERN = re.compile(r"VetMed_[0-9]{8}_[0-9]{6}_[0-9]{6}\.vmbak\Z")


def _require_backup_storage(*, require_write: bool = True) -> None:
    # Never fall back to the application data disk when an external target is
    # missing. A disconnected USB target must fail closed rather than silently
    # creating a second copy on the same system disk.
    if not BACKUP_DIR_CONFIGURED:
        raise HTTPException(503, "Configure VETMED_BACKUP_DIR on the server before creating or verifying backups")
    if not BACKUP_DIR.is_dir():
        raise HTTPException(503, "The configured backup destination is unavailable. Check the server drive or network mount")
    if require_write and not os.access(BACKUP_DIR, os.W_OK):
        raise HTTPException(503, "The configured backup destination is not writable")
    if not require_write and not os.access(BACKUP_DIR, os.R_OK):
        raise HTTPException(503, "The configured backup destination is not readable")
    if APP_ENV == "production":
        try:
            same_volume = os.stat(BACKUP_DIR).st_dev == os.stat(DATA_DIR).st_dev
        except OSError as exc:
            raise HTTPException(503, "Could not verify that the backup destination is on a separate volume") from exc
        if same_volume:
            raise HTTPException(503, "Production backups must be stored on a separate filesystem from the clinic data directory")


@app.get("/api/backups")
def list_backups(user: User = Depends(require_permission("backups.view"))):
    configured = BACKUP_DIR_CONFIGURED
    available = configured and BACKUP_DIR.is_dir() and os.access(BACKUP_DIR, os.R_OK)
    writable = available and os.access(BACKUP_DIR, os.W_OK)
    if available and APP_ENV == "production":
        try:
            available = os.stat(BACKUP_DIR).st_dev != os.stat(DATA_DIR).st_dev
        except OSError:
            available = False
        if not available:
            writable = False
    items = []
    if available:
        for path in BACKUP_DIR.glob("VetMed_*.vmbak"):
            if path.is_symlink() or not path.is_file():
                continue
            stat = path.stat()
            items.append({
                "filename": path.name,
                "size_bytes": stat.st_size,
                "modified_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc),
            })
        items.sort(key=lambda item: item["modified_at"], reverse=True)
    return {
        "configured": configured,
        "destination": str(BACKUP_DIR) if configured else None,
        "directory_available": available,
        "directory_writable": writable,
        "items": items,
    }


def _commit_backup_audit(db: Session, request: Request, user: User, action: str,
                        entity_id: str | None = None, new_value=None) -> None:
    # Backup creation itself holds the shared SQLite lock while it snapshots the
    # database and uploads. Reacquire it for the audit transaction after that
    # snapshot lock is released, so the chain append is serialized with all API writes.
    sqlite_locked = DATABASE_URL.startswith("sqlite")
    if sqlite_locked:
        acquire_sqlite_write_lock()
    try:
        log_event(db, request, user, action, "backup", entity_id, new_value=new_value)
        db.commit()
    finally:
        if sqlite_locked:
            release_sqlite_write_lock()


@app.post("/api/backups")
def create_backup_route(
    payload: BackupPassphraseIn,
    request: Request,
    user: User = Depends(require_permission("backups.create")),
    db: Session = Depends(get_db),
):
    _require_backup_storage()
    try:
        output = create_encrypted_backup(BACKUP_DIR, DATABASE_URL, DATA_DIR, payload.passphrase)
    except Exception as exc:
        _commit_backup_audit(db, request, user, "BACKUP_CREATE_FAILED", new_value={"error_type": type(exc).__name__})
        raise HTTPException(503, "Backup creation failed. Check the server configuration and keep the clinic database unchanged") from exc
    details = {"size_bytes": output.stat().st_size, "sha256": backup_sha256(output)}
    _commit_backup_audit(db, request, user, "BACKUP_CREATE", output.name, details)
    return {"filename": output.name, **details, "modified_at": datetime.fromtimestamp(output.stat().st_mtime, timezone.utc)}


@app.post("/api/backups/{filename}/verify")
def verify_backup_route(
    filename: str,
    payload: BackupPassphraseIn,
    request: Request,
    user: User = Depends(require_permission("backups.verify")),
    db: Session = Depends(get_db),
):
    _require_backup_storage(require_write=False)
    if not _BACKUP_FILENAME_PATTERN.fullmatch(filename):
        raise HTTPException(422, "Invalid backup filename")
    path = BACKUP_DIR / filename
    try:
        # Serialize verification with backup creation and file mutations. The
        # SQLite request dependency is deliberately exempt for this exact route,
        # so the audit write below can acquire the request lock after this one
        # has been released without recursively taking a non-reentrant Lock.
        with coordinated_backup_lock(DATABASE_URL):
            if path.is_symlink() or not path.is_file() or path.resolve().parent != BACKUP_DIR.resolve():
                raise HTTPException(404, "Backup file not found")
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="vetmed-verify-", dir=DATA_DIR) as temp:
                manifest = decrypt_backup(path, payload.passphrase, Path(temp))
                info_path = Path(temp) / "payload" / "backup-info.json"
                info = json.loads(info_path.read_text(encoding="utf-8"))
            result = {
                "valid": True,
                "created_at": manifest.get("created_at"),
                "file_count": len(manifest.get("files", [])),
                "database_engine": info.get("database_engine"),
                "size_bytes": path.stat().st_size,
                "sha256": backup_sha256(path),
            }
    except HTTPException:
        raise
    except Exception as exc:
        _commit_backup_audit(db, request, user, "BACKUP_VERIFY_FAILED", filename, {"error_type": type(exc).__name__})
        raise HTTPException(422, "Backup verification failed. Check the passphrase and file integrity") from exc
    _commit_backup_audit(db, request, user, "BACKUP_VERIFY", filename, {"sha256": result["sha256"], "file_count": result["file_count"]})
    return result



def _lock_clinic_profile_for_invoice_snapshot(db: Session) -> None:
    """Serialize clinic-profile edits with invoice creation on PostgreSQL.

    This guarantees that an invoice captures one coherent clinic identity
    snapshot even when an administrator edits the profile concurrently.
    """
    if db.get_bind().dialect.name == "postgresql":
        db.execute(sql_text("SELECT pg_advisory_xact_lock(812734894)"))


def _clinic_profile_payload(db: Session) -> dict:
    row = db.get(ClinicProfile, 1)
    if row and row.currency != "EGP":
        raise HTTPException(
            503,
            "قاعدة البيانات تحتوي على إعداد عملة قديم غير متوافق. يلزم ترحيل آمن إلى الجنيه المصري قبل استخدام المالية.",
        )
    return {
        "name": row.name if row else CLINIC_NAME,
        "phone": row.phone if row else "",
        "email": row.email if row else None,
        "address": row.address if row else None,
        "license_number": row.license_number if row else None,
        "currency": row.currency if row else (CURRENCY or "EGP").strip().upper(),
        "currency_locked": bool(db.scalar(select(func.count()).select_from(Invoice)) or 0),
        "local_first": True,
    }


@app.get("/api/public/clinic")
def public_clinic_info(db: Session = Depends(get_db)):
    """Return only clinic details suitable for the unauthenticated login screen."""
    profile = _clinic_profile_payload(db)
    return {
        "name": profile["name"],
        "phone": profile["phone"],
        "currency": profile["currency"],
        "currency_locked": False,
        "local_first": True,
    }


@app.get("/api/clinic")
def clinic_info(user: User = Depends(require_permission("clinic.manage")), db: Session = Depends(get_db)):
    # Private clinic identity (email/address/license) is limited to administrators
    # and users explicitly granted the clinic-management permission.
    return _clinic_profile_payload(db)


@app.put("/api/clinic")
def update_clinic_info(
    payload: ClinicProfileUpdate, request: Request,
    user: User = Depends(require_permission("clinic.manage")),
    db: Session = Depends(get_db),
):
    _lock_clinic_profile_for_invoice_snapshot(db)
    current = _clinic_profile_payload(db)
    changes = payload.model_dump()
    # Currency is a system invariant (EGP), not an editable clinic preference.
    changes["currency"] = "EGP"
    row = db.get(ClinicProfile, 1)
    if row is None:
        row = ClinicProfile(
            id=1, name=changes["name"], phone=changes["phone"],
            email=changes["email"], address=changes["address"],
            license_number=changes["license_number"], currency=changes["currency"],
            updated_by_id=user.id,
        )
        db.add(row)
        db.flush()
    else:
        changed_fields = [field for field, value in changes.items() if current.get(field) != value]
        for field in changed_fields:
            setattr(row, field, changes[field])
        if changed_fields:
            row.updated_by_id = user.id
    # Persist an old -> new event for every changed identity field, including
    # the first save when the singleton row is created from environment defaults.
    for field, value in changes.items():
        old_value = current.get(field)
        if old_value != value:
            log_event(db, request, user, "UPDATE", "clinic", 1, field, old_value, value)
    db.commit()
    return _clinic_profile_payload(db)


@app.post("/api/bootstrap", response_model=UserOut)
def bootstrap(payload: BootstrapIn, request: Request, db: Session = Depends(get_db)):
    host = request.client.host if request.client else ""
    if host not in {"127.0.0.1", "::1", "testclient"}:
        raise HTTPException(403, "Bootstrap is restricted to loopback")
    # Serialize the one-time bootstrap check on PostgreSQL so two local setup
    # attempts cannot race and create two initial administrators.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(sql_text("SELECT pg_advisory_xact_lock(812734892)"))
    if db.scalar(select(func.count()).select_from(User)):
        raise HTTPException(409, "Initial administrator already exists")
    try:
        expected = BOOTSTRAP_TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        raise HTTPException(503, "Bootstrap token unavailable")
    if not secrets.compare_digest(payload.token, expected):
        raise HTTPException(403, "Invalid bootstrap token")
    user = User(username=payload.username.strip(), full_name=payload.full_name.strip(), password_hash=hash_password(payload.password), is_admin=True, staff_role="admin", is_primary_admin=True, must_change_password=False)
    db.add(user)
    db.flush()
    log_event(db, request, user, "BOOTSTRAP_ADMIN", "user", user.id, new_value={"username": user.username})
    db.commit()
    # Delete the token only after the administrator transaction has committed.
    BOOTSTRAP_TOKEN_FILE.unlink(missing_ok=True)
    return user


@app.post("/api/auth/login")
def login(payload: LoginIn, request: Request, db: Session = Depends(get_db)):
    _, ip = request_context(request)
    username = payload.username.strip()
    if login_throttled(db, username, ip):
        record_login_attempt(db, username, ip, False)
        db.commit()
        raise HTTPException(429, "Too many failed attempts. Try again in 15 minutes.")
    user = db.scalar(select(User).where(func.lower(User.username) == username.lower()).with_for_update().execution_options(populate_existing=True))
    ok = bool(user and user.is_active and verify_password(user.password_hash, payload.password))
    record_login_attempt(db, username, ip, ok)
    if not ok:
        if user:
            log_event(db, request, user, "LOGIN_FAILED", "user", user.id)
        db.commit()
        raise HTTPException(401, "Invalid username or password")
    token, session = issue_session(db, user, payload.device_id)
    log_event(db, request, user, "LOGIN", "session", session.id, new_value={"device_id": payload.device_id})
    db.commit()
    return {"access_token": token, "token_type": "bearer", "expires_at": session.expires_at, "user": UserOut.model_validate(user)}


@app.post("/api/auth/change-password", response_model=UserOut)
def change_password(
    payload: ChangePasswordIn,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Serialize password rotation against new logins. On PostgreSQL the row lock
    # prevents a login that verified the old hash from committing a fresh session
    # after this transaction revokes every previous session.
    user = db.scalar(
        select(User).where(User.id == user.id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if not user or not user.is_active:
        raise HTTPException(401, "Account is no longer active")
    if not verify_password(user.password_hash, payload.current_password):
        raise HTTPException(400, "Current password is incorrect")
    if payload.current_password == payload.new_password:
        raise HTTPException(422, "New password must be different from the current password")

    was_required = user.must_change_password
    request_session = request.state.session
    current_session = db.scalar(
        select(AuthSession).where(
            AuthSession.id == request_session.id,
            AuthSession.user_id == user.id,
            AuthSession.revoked_at.is_(None),
        ).with_for_update().execution_options(populate_existing=True)
    )
    if current_session is None:
        raise HTTPException(401, "Session expired or revoked")
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    db.query(AuthSession).filter(
        AuthSession.user_id == user.id,
        AuthSession.id != current_session.id,
        AuthSession.revoked_at.is_(None),
    ).update({"revoked_at": utcnow()})
    log_event(
        db, request, user, "PASSWORD_CHANGED", "user", user.id,
        old_value={"must_change_password": was_required},
        new_value={"must_change_password": False},
    )
    db.commit()
    return user


@app.post("/api/auth/logout")
def logout(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    session = request.state.session
    session.revoked_at = utcnow()
    log_event(db, request, user, "LOGOUT", "session", session.id)
    db.commit()
    return {"ok": True}


@app.get("/api/auth/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@app.get("/api/auth/me/permissions")
def my_permissions(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.is_admin:
        return {"is_admin": True, "permissions": PERMISSION_KEYS}
    rows = db.scalars(select(UserPermission).where(UserPermission.user_id == user.id, UserPermission.allowed.is_(True))).all()
    return {"is_admin": False, "permissions": [row.permission_key for row in rows]}


@app.get("/api/users", response_model=list[UserOut])
def list_users(user: User = Depends(require_permission("users.view")), db: Session = Depends(get_db)):
    users = db.scalars(select(User).order_by(User.full_name)).all()
    photo_user_ids = set(db.scalars(select(UserProfilePhoto.user_id)).all())
    return [UserOut.model_validate(row).model_copy(update={"photo_available": row.id in photo_user_ids}) for row in users]


@app.post("/api/users", response_model=UserOut)
def create_user(payload: UserCreate, request: Request, user: User = Depends(require_permission("users.create")), db: Session = Depends(get_db)):
    if payload.is_admin and not user.is_primary_admin:
        request.state.denied_permission = "users.manage"
        raise HTTPException(403, "Only the primary administrator can create administrator accounts")
    if not user.is_admin:
        request.state.denied_permission = "users.manage"
        raise HTTPException(403, "Only an administrator can create staff accounts")
    if db.scalar(select(User).where(func.lower(User.username) == payload.username.lower())):
        raise HTTPException(409, "Username already exists")
    staff_role = "admin" if payload.is_admin else payload.staff_role
    created = User(
        username=payload.username.strip(), full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password), is_admin=payload.is_admin,
        staff_role=staff_role, must_change_password=True,
    )
    db.add(created)
    db.flush()
    for key in DEFAULT_ROLE_PERMISSIONS.get(staff_role, set()):
        db.add(UserPermission(user_id=created.id, permission_key=key, allowed=True))
    log_event(db, request, user, "CREATE", "user", created.id, new_value={"username": created.username, "is_admin": created.is_admin, "must_change_password": True})
    db.commit()
    return created


@app.get("/api/permissions/catalog")
def permission_catalog(user: User = Depends(require_permission("permissions.view"))):
    return {"permission_keys": PERMISSION_KEYS}


@app.get("/api/users/{user_id}/permissions")
def get_user_permissions(user_id: int, user: User = Depends(require_permission("permissions.view")), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    rows = db.scalars(select(UserPermission).where(UserPermission.user_id == user_id)).all()
    values = {key: False for key in PERMISSION_KEYS}
    values.update({row.permission_key: row.allowed for row in rows})
    return {"user_id": user_id, "is_admin": target.is_admin, "permissions": values}


@app.put("/api/users/{user_id}/permissions")
def set_user_permissions(user_id: int, permissions: list[PermissionIn], request: Request, user: User = Depends(require_permission("permissions.manage")), db: Session = Depends(get_db)):
    if not user.is_admin:
        raise HTTPException(403, "Only an administrator can grant or revoke permissions")
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if target.is_admin:
        raise HTTPException(400, "Administrator accounts have full access; individual permissions do not apply")
    before = {p.permission_key: p.allowed for p in target.permissions}
    for item in permissions:
        if item.permission_key not in PERMISSION_KEYS:
            raise HTTPException(422, f"Unknown permission: {item.permission_key}")
        row = db.scalar(select(UserPermission).where(UserPermission.user_id == user_id, UserPermission.permission_key == item.permission_key))
        if row:
            row.allowed = item.allowed
            row.updated_at = utcnow()
        else:
            db.add(UserPermission(user_id=user_id, permission_key=item.permission_key, allowed=item.allowed))
    log_event(db, request, user, "PERMISSIONS_UPDATED", "user", user_id, old_value=before, new_value={p.permission_key: p.allowed for p in permissions})
    db.commit()
    return {"ok": True}


@app.patch("/api/users/{user_id}/disable")
def disable_user(user_id: int, request: Request, user: User = Depends(require_permission("users.manage")), db: Session = Depends(get_db)):
    if not user.is_admin:
        raise HTTPException(403, "Only an administrator can disable user accounts")
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if target.id == user.id:
        raise HTTPException(400, "You cannot disable your own active account")
    if target.is_primary_admin:
        raise HTTPException(403, "The primary administrator account cannot be disabled")
    if target.is_admin and not user.is_primary_admin:
        raise HTTPException(403, "Only the primary administrator can disable another administrator")
    target.is_active = False
    # Flush the inactive state while holding the user row lock so a concurrent
    # login observes the disabled account before it can issue a new session.
    db.flush()
    db.query(AuthSession).filter(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None)).update({"revoked_at": utcnow()})
    log_event(db, request, user, "USER_DISABLED", "user", user_id, old_value=True, new_value=False)
    db.commit()
    return {"ok": True}


@app.post("/api/users/{user_id}/reset-password")
def reset_user_password(user_id: int, payload: dict, request: Request, user: User = Depends(require_permission("users.manage")), db: Session = Depends(get_db)):
    if not user.is_admin:
        raise HTTPException(403, "Only an administrator can reset another user's password")
    password = payload.get("new_password") if isinstance(payload, dict) else None
    if not isinstance(password, str) or len(password) < 12 or len(password) > 256:
        raise HTTPException(422, "New password must contain 12 to 256 characters")
    target = db.scalar(
        select(User).where(User.id == user_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if not target:
        raise HTTPException(404, "User not found")
    if target.is_primary_admin:
        raise HTTPException(403, "The primary administrator must change their own password")
    if target.is_admin and not user.is_primary_admin:
        raise HTTPException(403, "Only the primary administrator can reset another administrator's password")
    target.password_hash = hash_password(password)
    target.must_change_password = True
    db.query(AuthSession).filter(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None)).update({"revoked_at": utcnow()})
    log_event(
        db, request, user, "PASSWORD_RESET", "user", user_id,
        new_value={"must_change_password": True},
    )
    db.commit()
    return {"ok": True, "sessions_revoked": True}


@app.get("/api/owners", response_model=list[OwnerOut])
def search_owners(q: str = "", user: User = Depends(require_permission("owners.view")), db: Session = Depends(get_db)):
    stmt = select(Owner).where(Owner.archived.is_(False))
    if q.strip():
        term = f"%{q.strip()}%"
        matches = [Owner.full_name.ilike(term), Owner.phone.ilike(term), Owner.owner_code.ilike(term)]
        # Pet-name/code searches are included only when the user can view pet files;
        # otherwise a search must not disclose that a hidden pet or owner match exists.
        if user.is_admin or _has_permission(db, user.id, "pets.view"):
            pet_owner_ids = select(Pet.owner_id).where(
                Pet.archived.is_(False),
                or_(Pet.name.ilike(term), Pet.pet_code.ilike(term), Pet.microchip_id.ilike(term)),
            )
            matches.append(Owner.id.in_(pet_owner_ids))
        stmt = stmt.where(or_(*matches))
    return db.scalars(stmt.order_by(Owner.full_name).limit(200)).all()


@app.post("/api/owners", response_model=OwnerOut)
def create_owner(payload: OwnerCreate, request: Request, user: User = Depends(require_permission("owners.create")), db: Session = Depends(get_db)):
    row = Owner(owner_code=next_code(db, Owner, "owner_code", "OWN"), **payload.model_dump())
    db.add(row)
    db.flush()
    finalize_code(row, "owner_code", "OWN")
    log_event(db, request, user, "CREATE", "owner", row.id, new_value=payload.model_dump())
    db.commit()
    return row


@app.get("/api/owners/{owner_id}")
def owner_detail(owner_id: int, request: Request, user: User = Depends(require_permission("owners.view")), db: Session = Depends(get_db)):
    owner = db.get(Owner, owner_id)
    if not owner or owner.archived:
        raise HTTPException(404, "Owner not found")
    pets = db.scalars(select(Pet).where(Pet.owner_id == owner_id, Pet.archived.is_(False)).order_by(Pet.name)).all()
    log_event(db, request, user, "VIEW", "owner", owner.id)
    db.commit()
    # Pet list is independently protected; no clinical content is exposed here.
    phone_digits = re.sub(r"\D", "", owner.phone or "")
    if phone_digits.startswith("00"):
        phone_digits = phone_digits[2:]
    elif phone_digits.startswith("0") and len(phone_digits) == 11:
        phone_digits = "20" + phone_digits[1:]
    whatsapp_url = f"https://wa.me/{phone_digits}" if 8 <= len(phone_digits) <= 15 else None
    pet_rows = []
    if user.is_admin or _has_permission(db, user.id, "pets.view"):
        pet_rows = [PetOut.model_validate(p).model_dump(exclude={"medical_history"}) for p in pets]
    return {"owner": OwnerOut.model_validate(owner), "pet_count": len(pets), "whatsapp_url": whatsapp_url, "pets": pet_rows}


def _has_permission(db: Session, user_id: int, key: str) -> bool:
    row = db.scalar(select(UserPermission).where(UserPermission.user_id == user_id, UserPermission.permission_key == key))
    return bool(row and row.allowed)


def _can_view_finance(db: Session, user: User) -> bool:
    return bool(user.is_admin or _has_permission(db, user.id, "finance.view"))


@app.post("/api/owners/{owner_id}/pets", response_model=PetOut)
def create_pet(owner_id: int, payload: PetCreate, request: Request, user: User = Depends(require_permission("pets.create")), db: Session = Depends(get_db)):
    owner = db.get(Owner, owner_id)
    if not owner or owner.archived:
        raise HTTPException(404, "Owner not found")
    if not user.is_admin and not _has_permission(db, user.id, "owners.view"):
        raise HTTPException(403, "Owner record view permission is required")
    row = Pet(owner_id=owner_id, pet_code=next_code(db, Pet, "pet_code", "PET"), medical_history={}, **payload.model_dump())
    db.add(row)
    db.flush()
    finalize_code(row, "pet_code", "PET")
    log_event(db, request, user, "CREATE", "pet", row.id, new_value={"pet_code": row.pet_code, "name": row.name, "species": row.species})
    db.commit()
    return row


@app.get("/api/pets/{pet_id}")
def pet_detail(pet_id: int, request: Request, user: User = Depends(require_permission("pets.view")), db: Session = Depends(get_db)):
    pet = ensure_pet_access(db, pet_id)
    log_event(db, request, user, "VIEW", "pet", pet.id)
    db.commit()
    owner_data = OwnerOut.model_validate(pet.owner) if (user.is_admin or _has_permission(db, user.id, "owners.view")) else None
    pet_data = PetOut.model_validate(pet).model_dump(exclude={"medical_history"})
    if user.is_admin or _has_permission(db, user.id, "medical_history.view"):
        pet_data["medical_history"] = pet.medical_history or {}
    return {"pet": pet_data, "owner": owner_data}


@app.put("/api/pets/{pet_id}/medical-history")
def update_medical_history(pet_id: int, payload: MedicalHistoryIn, request: Request, user: User = Depends(require_permission("medical_history.edit")), db: Session = Depends(get_db)):
    pet = ensure_parent_pet_view(db, user, pet_id)
    old = pet.medical_history or {}
    pet.medical_history = payload.model_dump()
    log_event(db, request, user, "UPDATE", "pet", pet.id, "medical_history", old, pet.medical_history)
    db.commit()
    return {"pet_id": pet.id, "medical_history": pet.medical_history}


@app.post("/api/pets/{pet_id}/visits", response_model=VisitOut)
def create_visit(pet_id: int, payload: VisitCreate, request: Request, user: User = Depends(require_permission("visits.create")), db: Session = Depends(get_db)):
    pet = ensure_parent_pet_view(db, user, pet_id)
    row = Visit(visit_code=next_code(db, Visit, "visit_code", "VIS"), pet_id=pet.id, created_by=user.id, **payload.model_dump(exclude_none=True))
    db.add(row)
    db.flush()
    finalize_code(row, "visit_code", "VIS")
    log_event(db, request, user, "CREATE", "visit", row.id, new_value={"pet_id": pet.id, "chief_complaint": row.chief_complaint})
    db.commit()
    return row


@app.get("/api/pets/{pet_id}/visits", response_model=list[VisitOut])
def pet_visits(pet_id: int, request: Request, user: User = Depends(require_permission("visits.view")), db: Session = Depends(get_db)):
    pet = ensure_parent_pet_view(db, user, pet_id)
    rows = db.scalars(select(Visit).where(Visit.pet_id == pet.id).order_by(Visit.visited_at.desc())).all()
    log_event(db, request, user, "VIEW_HISTORY", "pet", pet.id)
    db.commit()
    return rows


@app.post("/api/visits/{visit_id}/vitals")
def add_vitals(visit_id: int, payload: VitalIn, request: Request, user: User = Depends(require_permission("vitals.create")), db: Session = Depends(get_db)):
    visit = ensure_visit_scope(db, user, visit_id)
    row = VitalSign(visit_id=visit.id, **payload.model_dump())
    db.add(row)
    db.flush()
    log_event(db, request, user, "CREATE", "vital_sign", row.id, new_value=payload.model_dump())
    db.commit()
    return {"id": row.id, **payload.model_dump()}


@app.post("/api/visits/{visit_id}/diagnoses")
def add_diagnosis(visit_id: int, payload: DiagnosisIn, request: Request, user: User = Depends(require_permission("diagnoses.create")), db: Session = Depends(get_db)):
    ensure_visit_scope(db, user, visit_id)
    row = Diagnosis(visit_id=visit_id, **payload.model_dump())
    db.add(row)
    db.flush()
    log_event(db, request, user, "CREATE", "diagnosis", row.id, new_value=payload.model_dump())
    db.commit()
    return {"id": row.id, **payload.model_dump()}


@app.post("/api/visits/{visit_id}/prescriptions")
def add_prescription(visit_id: int, payload: PrescriptionIn, request: Request, user: User = Depends(require_permission("prescriptions.create")), db: Session = Depends(get_db)):
    ensure_visit_scope(db, user, visit_id)
    inventory_item = None
    batches = []
    requested_quantity = payload.dispense_quantity

    if payload.inventory_item_id is not None:
        if not user.is_admin and not _has_permission(db, user.id, "inventory.create"):
            request.state.denied_permission = "inventory.create"
            raise HTTPException(403, "Inventory create permission is required to dispense stock")
        inventory_item = db.scalar(
            select(InventoryItem).where(
                InventoryItem.id == payload.inventory_item_id,
                InventoryItem.category == "medication",
                InventoryItem.is_active.is_(True),
            ).with_for_update()
        )
        if not inventory_item:
            raise HTTPException(404, "Active inventory item not found")

        today = clinic_today()
        batches = db.scalars(
            select(InventoryBatch)
            .where(
                InventoryBatch.item_id == inventory_item.id,
                InventoryBatch.remaining_quantity > 0,
                InventoryBatch.expiry_date.is_not(None),
                InventoryBatch.expiry_date >= today,
            )
            .order_by(
                case((InventoryBatch.expiry_date.is_(None), 1), else_=0),
                InventoryBatch.expiry_date.asc(),
                InventoryBatch.received_at.asc(),
                InventoryBatch.id.asc(),
            )
            .with_for_update()
        ).all()
        available = sum((stock_quantity(Decimal(batch.remaining_quantity)) for batch in batches), Decimal("0.000"))
        if requested_quantity is None or available < requested_quantity:
            raise HTTPException(
                409,
                f"Insufficient non-expired stock for {inventory_item.name}: "
                f"requested {requested_quantity or '—'} {inventory_item.stock_unit}, available {available} {inventory_item.stock_unit}",
            )

    prescription_data = payload.model_dump(exclude={"inventory_item_id", "dispense_quantity"})
    if inventory_item:
        prescription_data["medication_name"] = inventory_item.name
        prescription_data["active_ingredient"] = inventory_item.active_ingredient or payload.active_ingredient
    row = Prescription(visit_id=visit_id, **prescription_data)
    db.add(row)
    db.flush()
    dispense_record = None
    if inventory_item and requested_quantity is not None:
        dispense_record = InventoryDispense(
            prescription_id=row.id,
            inventory_item_id=inventory_item.id,
            dispensed_quantity=requested_quantity,
            created_by=user.id,
        )
        db.add(dispense_record)
        db.flush()

    allocations = []
    if inventory_item and requested_quantity is not None:
        left = requested_quantity
        for batch in batches:
            if left <= 0:
                break
            available_in_batch = stock_quantity(Decimal(batch.remaining_quantity))
            taken = min(available_in_batch, left)
            if taken <= 0:
                continue
            batch.remaining_quantity = stock_quantity(available_in_batch - taken)
            movement = _create_stock_movement(
                db, item_id=inventory_item.id, batch_id=batch.id,
                source_type="prescription", source_id=row.id, direction="out",
                quantity=taken, unit_cost=Decimal(batch.unit_cost),
                reason=f"Dispensed for prescription #{row.id}", created_by=user.id,
            )
            allocations.append({
                "batch_id": batch.id, "batch_number": batch.batch_number,
                "quantity": str(taken), "movement_code": movement.movement_code,
            })
            left = stock_quantity(left - taken)

    log_event(
        db, request, user, "CREATE", "prescription", row.id,
        new_value=prescription_data,
    )
    if dispense_record and inventory_item:
        log_event(
            db, request, user, "STOCK_DISPENSE", "inventory_dispense", dispense_record.id,
            new_value={
                "prescription_id": row.id,
                "inventory_item_id": inventory_item.id,
                "dispensed_quantity": str(requested_quantity),
                "stock_unit": inventory_item.stock_unit,
                "stock_allocations": allocations,
            },
        )
    db.commit()
    return {
        "id": row.id, **prescription_data,
        "inventory_item_id": inventory_item.id if inventory_item else None,
        "dispensed_quantity": str(requested_quantity) if inventory_item else None,
        "stock_unit": inventory_item.stock_unit if inventory_item else None,
        "stock_allocations": allocations,
    }


@app.post("/api/pets/{pet_id}/vaccinations")
def add_vaccination(pet_id: int, payload: VaccinationIn, request: Request, user: User = Depends(require_permission("vaccinations.create")), db: Session = Depends(get_db)):
    pet = ensure_parent_pet_view(db, user, pet_id)
    inventory_item = None
    selected_batch = None
    requested_quantity = payload.dispense_quantity

    if payload.inventory_item_id is not None:
        if not user.is_admin and not _has_permission(db, user.id, "inventory.create"):
            request.state.denied_permission = "inventory.create"
            raise HTTPException(403, "Inventory create permission is required to dispense vaccine stock")
        inventory_item = db.scalar(
            select(InventoryItem).where(
                InventoryItem.id == payload.inventory_item_id,
                InventoryItem.category == "vaccine",
                InventoryItem.is_active.is_(True),
            ).with_for_update()
        )
        if not inventory_item:
            raise HTTPException(404, "Active vaccine inventory item not found")

        today = clinic_today()
        batches = db.scalars(
            select(InventoryBatch)
            .where(
                InventoryBatch.item_id == inventory_item.id,
                InventoryBatch.remaining_quantity > 0,
                InventoryBatch.expiry_date.is_not(None),
                InventoryBatch.expiry_date >= max(
                today, payload.administered_at.astimezone(ZoneInfo("Africa/Cairo")).date()
            ),
            )
            .order_by(
                InventoryBatch.expiry_date.asc(),
                InventoryBatch.received_at.asc(),
                InventoryBatch.id.asc(),
            )
            .with_for_update()
        ).all()
        # A single vaccine administration must come from one physical lot so
        # its lot number and expiry remain exact in the patient's record.
        selected_batch = next(
            (batch for batch in batches if Decimal(batch.remaining_quantity) >= requested_quantity),
            None,
        )
        if selected_batch is None:
            available = sum(
                (stock_quantity(Decimal(batch.remaining_quantity)) for batch in batches),
                Decimal("0.000"),
            )
            raise HTTPException(
                409,
                f"No single non-expired vaccine batch can supply {requested_quantity} {inventory_item.stock_unit}; "
                f"total available across valid batches is {available}",
            )

    vaccination_data = payload.model_dump(exclude={"inventory_item_id", "dispense_quantity"})
    if inventory_item and selected_batch:
        vaccination_data["vaccine_name"] = inventory_item.name
        vaccination_data["lot_number"] = selected_batch.batch_number
        vaccination_data["batch_expiry"] = selected_batch.expiry_date

    row = Vaccination(pet_id=pet.id, **vaccination_data)
    db.add(row)
    db.flush()

    dispense_record = None
    allocations = []
    if inventory_item and selected_batch and requested_quantity is not None:
        dispense_record = InventoryDispense(
            prescription_id=None,
            vaccination_id=row.id,
            inventory_item_id=inventory_item.id,
            dispensed_quantity=requested_quantity,
            created_by=user.id,
        )
        db.add(dispense_record)
        db.flush()
        before = stock_quantity(Decimal(selected_batch.remaining_quantity))
        selected_batch.remaining_quantity = stock_quantity(before - requested_quantity)
        movement = _create_stock_movement(
            db, item_id=inventory_item.id, batch_id=selected_batch.id,
            source_type="vaccination", source_id=row.id, direction="out",
            quantity=requested_quantity, unit_cost=Decimal(selected_batch.unit_cost),
            reason=f"Vaccine administered for vaccination record #{row.id}",
            created_by=user.id,
        )
        allocations.append({
            "batch_id": selected_batch.id, "batch_number": selected_batch.batch_number,
            "expiry_date": selected_batch.expiry_date.isoformat(),
            "quantity": str(requested_quantity), "movement_code": movement.movement_code,
        })

    log_event(db, request, user, "CREATE", "vaccination", row.id, new_value=vaccination_data)
    if dispense_record and inventory_item:
        log_event(
            db, request, user, "STOCK_DISPENSE", "inventory_dispense", dispense_record.id,
            new_value={
                "vaccination_id": row.id, "inventory_item_id": inventory_item.id,
                "dispensed_quantity": str(requested_quantity),
                "stock_unit": inventory_item.stock_unit, "stock_allocations": allocations,
            },
        )
    db.commit()
    return {
        "id": row.id, "pet_id": pet.id, **vaccination_data,
        "inventory_item_id": inventory_item.id if inventory_item else None,
        "dispensed_quantity": str(requested_quantity) if inventory_item else None,
        "stock_unit": inventory_item.stock_unit if inventory_item else None,
        "stock_allocations": allocations,
    }


@app.post("/api/pets/{pet_id}/followups")
def add_followup(pet_id: int, payload: FollowUpIn, request: Request, user: User = Depends(require_permission("followups.create")), db: Session = Depends(get_db)):
    pet = ensure_parent_pet_view(db, user, pet_id)
    if payload.visit_id:
        visit = db.get(Visit, payload.visit_id)
        if not visit or visit.pet_id != pet.id:
            raise HTTPException(422, "Follow-up visit does not belong to this pet")
    row = FollowUp(pet_id=pet.id, created_by=user.id, **payload.model_dump())
    db.add(row)
    db.flush()
    log_event(db, request, user, "CREATE", "followup", row.id, new_value=payload.model_dump())
    db.commit()
    return {"id": row.id, "pet_id": pet.id, "due_at": row.due_at, "description": row.description, "status": row.status}


@app.get("/api/finance/invoices")
def list_invoices(owner_id: int | None = None, user: User = Depends(require_permission("finance.view")), db: Session = Depends(get_db)):
    stmt = select(Invoice, Owner.full_name, Pet.name, Visit.visit_code).join(Owner, Owner.id == Invoice.owner_id).join(Visit, Visit.id == Invoice.visit_id).join(Pet, Pet.id == Visit.pet_id)
    if owner_id is not None:
        stmt = stmt.where(Invoice.owner_id == owner_id)
    records = db.execute(stmt.order_by(Invoice.created_at.desc()).limit(200)).all()
    result = []
    for invoice, owner_name, pet_name, visit_code in records:
        paid, total = _invoice_balances(db, invoice)
        result.append({"id": invoice.id, "invoice_code": invoice.invoice_code, "owner_id": invoice.owner_id,
                       "owner_name": owner_name, "pet_name": pet_name, "visit_code": visit_code,
                       "currency": invoice.currency,
                       "subtotal": str(invoice.subtotal), "discount": str(invoice.discount),
                       "total": str(total), "paid": str(paid), "outstanding": str(total - paid),
                       "status": invoice.status, "created_at": invoice.created_at})
    return result


@app.post("/api/finance/invoices")
def create_invoice(payload: InvoiceCreate, request: Request, user: User = Depends(require_permission("finance.create")), db: Session = Depends(get_db)):
    fingerprint_payload = payload.model_dump(mode="json", exclude={"idempotency_key"})
    request_fingerprint = hashlib.sha256(
        json.dumps(fingerprint_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    def response_for(existing: Invoice):
        return {
            "id": existing.id, "invoice_code": existing.invoice_code,
            "subtotal": str(existing.subtotal), "discount": str(existing.discount),
            "total": str(existing.total), "currency": existing.currency,
            "status": existing.status, "duplicate_request": True,
        }

    def recover_integrity_conflict(exc: IntegrityError):
        db.rollback()
        if payload.idempotency_key:
            existing = db.scalar(
                select(Invoice).where(Invoice.idempotency_key == payload.idempotency_key)
            )
            if existing:
                if existing.request_fingerprint != request_fingerprint:
                    raise HTTPException(
                        409, "This idempotency key was already used for a different invoice request"
                    ) from exc
                return response_for(existing)
        raise HTTPException(
            409,
            "Invoice creation or stock posting conflicted with another transaction; no partial stock change was committed",
        ) from exc

    if payload.idempotency_key:
        existing = db.scalar(select(Invoice).where(Invoice.idempotency_key == payload.idempotency_key))
        if existing:
            if existing.request_fingerprint != request_fingerprint:
                raise HTTPException(409, "This idempotency key was already used for a different invoice request")
            return response_for(existing)

    visit = db.get(Visit, payload.visit_id)
    if not visit:
        raise HTTPException(404, "Visit not found")
    pet = db.get(Pet, visit.pet_id)
    if not pet or not db.get(Owner, pet.owner_id):
        raise HTTPException(409, "Invoice parent records are unavailable")

    stock_lines = [line for line in payload.items if line.inventory_item_id is not None]
    prepared_stock_lines = []
    if stock_lines:
        if not user.is_admin and not _has_permission(db, user.id, "inventory.create"):
            request.state.denied_permission = "inventory.create"
            raise HTTPException(403, "Inventory create permission is required to post stock from an invoice")

        item_ids = sorted({line.inventory_item_id for line in stock_lines})
        item_rows = db.scalars(
            select(InventoryItem)
            .where(InventoryItem.id.in_(item_ids))
            .order_by(InventoryItem.id)
            .with_for_update()
        ).all()
        items_by_id = {item.id: item for item in item_rows}
        # A concurrent request with the same idempotency key may have committed
        # while this request waited for the inventory-item row lock. Re-check
        # after acquiring that lock and before stock availability checks, so a
        # retry can return the original invoice even when its sale exhausted stock.
        if payload.idempotency_key:
            concurrent_existing = db.scalar(
                select(Invoice).where(Invoice.idempotency_key == payload.idempotency_key)
            )
            if concurrent_existing:
                if concurrent_existing.request_fingerprint != request_fingerprint:
                    raise HTTPException(
                        409, "This idempotency key was already used for a different invoice request"
                    )
                return response_for(concurrent_existing)
        if len(items_by_id) != len(item_ids) or any(not item.is_active for item in item_rows):
            raise HTTPException(422, "Every stock-linked invoice line must reference an active inventory item")

        conversion_ids = sorted({
            line.unit_conversion_id for line in stock_lines if line.unit_conversion_id is not None
        })
        conversions_by_id = {}
        if conversion_ids:
            conversion_rows = db.scalars(
                select(InventoryUnitConversion)
                .where(InventoryUnitConversion.id.in_(conversion_ids))
                .order_by(InventoryUnitConversion.id)
                .with_for_update()
            ).all()
            conversions_by_id = {row.id: row for row in conversion_rows}
            if len(conversions_by_id) != len(conversion_ids):
                raise HTTPException(422, "One or more selected sales units no longer exist")

        required_by_item: dict[int, Decimal] = {}
        for line in stock_lines:
            item = items_by_id[line.inventory_item_id]
            conversion = conversions_by_id.get(line.unit_conversion_id) if line.unit_conversion_id is not None else None
            if line.unit_conversion_id is not None:
                if conversion is None or conversion.inventory_item_id != item.id or not conversion.is_active:
                    raise HTTPException(422, f"Selected sales unit is inactive or does not belong to {item.name}")
                unit_label = conversion.unit_label
                factor = Decimal(conversion.base_units_per_package)
            else:
                unit_label = item.stock_unit
                factor = Decimal("1.000000")

            raw_base_quantity = line.quantity * factor
            base_quantity = stock_quantity(raw_base_quantity)
            if base_quantity <= 0 or base_quantity != raw_base_quantity:
                raise HTTPException(
                    422,
                    f"Invoice quantity for {item.name} does not convert exactly to the supported 0.001 {item.stock_unit} precision",
                )
            if base_quantity > Decimal("999999999.999"):
                raise HTTPException(422, f"Invoice stock quantity exceeds the supported precision for {item.name}")
            required_by_item[item.id] = required_by_item.get(item.id, Decimal("0.000")) + base_quantity
            prepared_stock_lines.append({
                "line": line, "item": item, "conversion": conversion,
                "unit_label": unit_label, "factor": factor, "base_quantity": base_quantity,
            })

        today = clinic_today()
        valid_expiry = or_(
            and_(
                InventoryItem.category.in_(("medication", "vaccine")),
                InventoryBatch.expiry_date.is_not(None),
                InventoryBatch.expiry_date >= today,
            ),
            and_(
                InventoryItem.category.not_in(("medication", "vaccine")),
                or_(InventoryBatch.expiry_date.is_(None), InventoryBatch.expiry_date >= today),
            ),
        )
        locked_batches = db.scalars(
            select(InventoryBatch)
            .join(InventoryItem, InventoryItem.id == InventoryBatch.item_id)
            .where(
                InventoryBatch.item_id.in_(item_ids),
                InventoryBatch.remaining_quantity > 0,
                valid_expiry,
            )
            .order_by(
                InventoryBatch.item_id.asc(),
                case((InventoryBatch.expiry_date.is_(None), 1), else_=0),
                InventoryBatch.expiry_date.asc(),
                InventoryBatch.received_at.asc(),
                InventoryBatch.id.asc(),
            )
            .with_for_update(of=InventoryBatch)
        ).all()
        batches_by_item: dict[int, list[InventoryBatch]] = {item_id: [] for item_id in item_ids}
        remaining_by_batch: dict[int, Decimal] = {}
        for batch in locked_batches:
            batches_by_item[batch.item_id].append(batch)
            remaining_by_batch[batch.id] = stock_quantity(Decimal(batch.remaining_quantity))

        for item_id, required in required_by_item.items():
            available = sum(
                (remaining_by_batch[batch.id] for batch in batches_by_item[item_id]),
                Decimal("0.000"),
            )
            if available < required:
                item = items_by_id[item_id]
                raise HTTPException(
                    409,
                    f"Insufficient eligible stock for {item.name}: requested {required} {item.stock_unit}, available {available} {item.stock_unit}",
                )
        for prepared in prepared_stock_lines:
            prepared["batches"] = batches_by_item[prepared["item"].id]
            prepared["remaining_by_batch"] = remaining_by_batch

    subtotal = money(sum((money(item.quantity * item.unit_price) for item in payload.items), Decimal("0")))
    discount = money(payload.discount)
    if discount > subtotal:
        raise HTTPException(422, "Discount cannot exceed subtotal")
    total = money(subtotal - discount)
    _lock_clinic_profile_for_invoice_snapshot(db)
    clinic_snapshot = _clinic_profile_payload(db)
    invoice = Invoice(
        invoice_code=next_code(db, Invoice, "invoice_code", "INV"),
        visit_id=visit.id, owner_id=pet.owner_id,
        idempotency_key=payload.idempotency_key,
        request_fingerprint=request_fingerprint if payload.idempotency_key else None,
        subtotal=subtotal, discount=discount, total=total,
        currency=clinic_snapshot["currency"], clinic_name=clinic_snapshot["name"],
        clinic_phone=clinic_snapshot["phone"], clinic_email=clinic_snapshot["email"],
        clinic_address=clinic_snapshot["address"], clinic_license_number=clinic_snapshot["license_number"],
        status="unpaid",
    )
    db.add(invoice)
    try:
        db.flush()
    except IntegrityError as exc:
        return recover_integrity_conflict(exc)
    finalize_code(invoice, "invoice_code", "INV")

    prepared_by_line = {id(entry["line"]): entry for entry in prepared_stock_lines}
    stock_result = []
    for line in payload.items:
        prepared = prepared_by_line.get(id(line))
        inventory_item = prepared["item"] if prepared else None
        conversion = prepared["conversion"] if prepared else None
        invoice_item = InvoiceItem(
            invoice_id=invoice.id,
            description=line.description,
            quantity=line.quantity,
            unit_price=line.unit_price,
            line_total=money(line.quantity * line.unit_price),
            inventory_item_id=inventory_item.id if inventory_item else None,
            unit_conversion_id=conversion.id if conversion else None,
            inventory_sku_snapshot=inventory_item.sku if inventory_item else None,
            inventory_name_snapshot=inventory_item.name if inventory_item else None,
            inventory_unit_label=prepared["unit_label"] if prepared else None,
            base_units_per_sale_unit=prepared["factor"] if prepared else None,
        )
        db.add(invoice_item)
        try:
            db.flush()
        except IntegrityError as exc:
            return recover_integrity_conflict(exc)

        if not prepared:
            continue

        dispense = InventoryDispense(
            invoice_item_id=invoice_item.id,
            inventory_item_id=inventory_item.id,
            dispensed_quantity=prepared["base_quantity"],
            created_by=user.id,
        )
        db.add(dispense)
        try:
            db.flush()
        except IntegrityError as exc:
            return recover_integrity_conflict(exc)

        remaining = prepared["base_quantity"]
        allocations = []
        for batch in prepared["batches"]:
            if remaining <= 0:
                break
            batch_available = prepared["remaining_by_batch"][batch.id]
            taken = min(batch_available, remaining)
            if taken <= 0:
                continue
            new_remaining = stock_quantity(batch_available - taken)
            batch.remaining_quantity = new_remaining
            prepared["remaining_by_batch"][batch.id] = new_remaining
            movement = _create_stock_movement(
                db, item_id=inventory_item.id, batch_id=batch.id,
                source_type="invoice", source_id=invoice_item.id,
                direction="out", quantity=taken, unit_cost=Decimal(batch.unit_cost),
                reason=f"Sold on invoice {invoice.invoice_code} ({line.quantity} {prepared['unit_label']})",
                created_by=user.id,
            )
            allocations.append({
                "batch_id": batch.id, "batch_number": batch.batch_number,
                "quantity": str(taken), "movement_code": movement.movement_code,
            })
            remaining = stock_quantity(remaining - taken)
        if remaining != Decimal("0.000"):
            raise HTTPException(409, f"Stock changed while issuing the invoice for {inventory_item.name}; no invoice or stock changes were committed")
        stock_result.append({
            "invoice_item_id": invoice_item.id,
            "inventory_item_id": inventory_item.id,
            "inventory_name": inventory_item.name,
            "sale_unit": prepared["unit_label"],
            "sale_quantity": str(line.quantity),
            "base_quantity": str(prepared["base_quantity"]),
            "stock_unit": inventory_item.stock_unit,
            "allocations": allocations,
        })
        log_event(
            db, request, user, "STOCK_DISPENSE", "inventory_dispense", dispense.id,
            new_value={
                "source": "invoice", "invoice_id": invoice.id,
                "invoice_item_id": invoice_item.id, "inventory_item_id": inventory_item.id,
                "dispensed_quantity": str(prepared["base_quantity"]),
                "stock_unit": inventory_item.stock_unit, "stock_allocations": allocations,
            },
        )

    log_event(
        db, request, user, "CREATE", "invoice", invoice.id,
        new_value={
            "visit_id": visit.id, "total": str(total),
            "stock_linked_items": len(stock_result),
            "stock_allocations": stock_result,
        },
    )
    try:
        db.commit()
    except IntegrityError as exc:
        return recover_integrity_conflict(exc)

    return {
        "id": invoice.id, "invoice_code": invoice.invoice_code,
        "subtotal": str(subtotal), "discount": str(discount),
        "total": str(total), "currency": invoice.currency,
        "status": invoice.status, "duplicate_request": False,
        "stock_allocations": stock_result,
    }


def _invoice_balances(db: Session, invoice: Invoice) -> tuple[Decimal, Decimal]:
    paid = db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.invoice_id == invoice.id, Payment.kind == "payment")) or Decimal("0")
    refunded = db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.invoice_id == invoice.id, Payment.kind == "refund")) or Decimal("0")
    return money(Decimal(paid) - Decimal(refunded)), money(Decimal(invoice.total))


@app.get("/api/finance/invoices/{invoice_id}")
def invoice_detail(invoice_id: int, request: Request, user: User = Depends(require_permission("finance.view")), db: Session = Depends(get_db)):
    invoice = db.execute(
        select(Invoice).where(Invoice.id == invoice_id)
        .options(joinedload(Invoice.items), joinedload(Invoice.payments))
    ).unique().scalar_one_or_none()
    if not invoice:
        raise HTTPException(404, "Invoice not found")
    owner = db.get(Owner, invoice.owner_id)
    visit = db.get(Visit, invoice.visit_id)
    pet = db.get(Pet, visit.pet_id) if visit else None
    if not owner or not visit or not pet:
        raise HTTPException(409, "Invoice parent records are unavailable")
    paid, total = _invoice_balances(db, invoice)
    invoice_item_ids = [row.id for row in invoice.items]
    invoice_stock_movements: dict[int, list[tuple[StockMovement, InventoryBatch]]] = {}
    if invoice_item_ids:
        movement_rows = db.execute(
            select(StockMovement, InventoryBatch)
            .join(InventoryBatch, InventoryBatch.id == StockMovement.batch_id)
            .where(
                StockMovement.source_type == "invoice",
                StockMovement.source_id.in_(invoice_item_ids),
            )
            .order_by(StockMovement.id.asc())
        ).all()
        for movement, batch in movement_rows:
            invoice_stock_movements.setdefault(movement.source_id, []).append((movement, batch))
    log_event(db, request, user, "VIEW_FINANCIAL_DETAIL", "invoice", invoice.id)
    db.commit()
    return {
        "id": invoice.id, "invoice_code": invoice.invoice_code,
        "owner_id": owner.id, "owner_name": owner.full_name, "owner_phone": owner.phone,
        "pet_id": pet.id, "pet_name": pet.name, "pet_species": pet.species,
        "visit_id": visit.id, "visit_code": visit.visit_code,
        "created_at": invoice.created_at, "currency": invoice.currency,
        "clinic_name": invoice.clinic_name, "clinic_phone": invoice.clinic_phone,
        "clinic_email": invoice.clinic_email, "clinic_address": invoice.clinic_address,
        "clinic_license_number": invoice.clinic_license_number,
        "subtotal": str(invoice.subtotal), "discount": str(invoice.discount), "total": str(total), "paid": str(paid),
        "outstanding": str(total - paid), "status": invoice.status,
        "items": [{
            "id": row.id, "description": row.description, "quantity": str(row.quantity),
            "unit_price": str(row.unit_price), "line_total": str(row.line_total),
            "inventory_item_id": row.inventory_item_id,
            "inventory_sku": row.inventory_sku_snapshot,
            "inventory_name": row.inventory_name_snapshot,
            "inventory_unit_label": row.inventory_unit_label,
            "base_units_per_sale_unit": str(row.base_units_per_sale_unit) if row.base_units_per_sale_unit is not None else None,
            "stock_allocations": [{
                "movement_id": movement.id,
                "batch_id": movement.batch_id,
                "batch_number": batch.batch_number,
                "quantity": str(movement.quantity),
                "returned_quantity": str(stock_quantity(Decimal("0"))),
                "returnable_quantity": str(stock_quantity(Decimal(movement.quantity))),
                "movement_code": movement.movement_code,
            } for movement, batch in invoice_stock_movements.get(row.id, [])],
        } for row in invoice.items],
        "payments": [{"id": row.id, "amount": str(row.amount), "method": row.method,
                      "reference": row.reference, "kind": row.kind, "paid_at": row.paid_at,
                      "created_by": row.created_by} for row in sorted(invoice.payments, key=lambda item: item.paid_at)],
    }


@app.post("/api/finance/invoices/{invoice_id}/print")
def log_invoice_print(invoice_id: int, request: Request, user: User = Depends(require_permission("finance.print")), db: Session = Depends(get_db)):
    invoice = db.get(Invoice, invoice_id)
    if not invoice:
        raise HTTPException(404, "Invoice not found")
    log_event(db, request, user, "PRINT", "invoice", invoice.id)
    db.commit()
    return {"ok": True}


@app.post("/api/finance/invoices/{invoice_id}/payments")
def add_payment(invoice_id: int, payload: PaymentIn, request: Request, user: User = Depends(require_permission("finance.create")), db: Session = Depends(get_db)):
    invoice = db.scalar(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    if not invoice:
        raise HTTPException(404, "Invoice not found")
    paid, total = _invoice_balances(db, invoice)
    amount = money(payload.amount)
    if amount <= 0:
        raise HTTPException(422, "Payment must be at least 0.01 after currency rounding")
    if paid + amount > total:
        raise HTTPException(422, "Payment exceeds outstanding balance")
    row = Payment(invoice_id=invoice.id, amount=amount, method=payload.method, reference=payload.reference, kind="payment", created_by=user.id)
    db.add(row)
    db.flush()
    _create_cashbook_entry(
        db, direction="income", source_type="payment", source_id=row.id,
        category="invoice_payment", description=f"Invoice {invoice.invoice_code} payment",
        amount=amount, method=row.method, reference=row.reference,
        occurred_at=row.paid_at, created_by=user.id,
    )
    new_paid = paid + amount
    invoice.status = "paid" if new_paid == total else "partial"
    log_event(db, request, user, "PAYMENT", "invoice", invoice.id, old_value={"paid": str(paid), "status": "unpaid" if paid == 0 else "partial"}, new_value={"paid": str(new_paid), "status": invoice.status, "amount": str(amount)})
    db.commit()
    return {"payment_id": row.id, "paid": str(new_paid), "outstanding": str(total - new_paid), "status": invoice.status}


@app.post("/api/finance/invoices/{invoice_id}/refunds")
def refund_payment(invoice_id: int, payload: RefundIn, request: Request, user: User = Depends(require_permission("finance.manage")), db: Session = Depends(get_db)):
    invoice = db.scalar(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    if not invoice:
        raise HTTPException(404, "Invoice not found")
    paid, total = _invoice_balances(db, invoice)
    amount = money(payload.amount)
    if amount <= 0:
        raise HTTPException(422, "Refund must be at least 0.01 after currency rounding")
    if amount > paid:
        raise HTTPException(422, "Refund exceeds net paid amount")
    row = Payment(invoice_id=invoice.id, amount=amount, method=payload.method, reference=payload.reference, kind="refund", created_by=user.id)
    db.add(row)
    db.flush()
    _create_cashbook_entry(
        db, direction="expense", source_type="refund", source_id=row.id,
        category="invoice_refund", description=f"Refund for invoice {invoice.invoice_code}",
        amount=amount, method=row.method, reference=row.reference,
        occurred_at=row.paid_at, created_by=user.id,
    )
    net = paid - amount
    invoice.status = "refunded" if net == 0 and paid == total else ("unpaid" if net == 0 else "partial" if net < total else "paid")
    log_event(db, request, user, "REFUND", "invoice", invoice.id, old_value={"net_paid": str(paid)}, new_value={"net_paid": str(net), "refund": str(amount)})
    db.commit()
    return {"refund_id": row.id, "net_paid": str(net), "outstanding": str(total - net), "status": invoice.status}


@app.get("/api/finance/expenses")
def list_expenses(
    request: Request,
    from_date: date | None = None,
    to_date: date | None = None,
    limit: int = 200,
    user: User = Depends(require_permission("expenses.view")),
    db: Session = Depends(get_db),
):
    if from_date and to_date and from_date > to_date:
        raise HTTPException(422, "from_date cannot be later than to_date")
    if not 1 <= limit <= 500:
        raise HTTPException(422, "limit must be between 1 and 500")
    filters = []
    if from_date:
        filters.append(Expense.occurred_at >= datetime.combine(from_date, datetime.min.time(), tzinfo=timezone.utc))
    if to_date:
        filters.append(Expense.occurred_at < datetime.combine(to_date + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc))
    rows = db.execute(
        select(Expense, User.full_name).outerjoin(User, User.id == Expense.created_by)
        .where(*filters).order_by(Expense.occurred_at.desc(), Expense.id.desc()).limit(limit)
    ).all()
    log_event(db, request, user, "VIEW_EXPENSES", "expense")
    db.commit()
    return [{
        "id": item.id, "expense_code": item.expense_code, "category": item.category,
        "description": item.description, "amount": str(item.amount), "currency": item.currency,
        "method": item.payment_method, "reference": item.reference, "vendor": item.vendor,
        "occurred_at": item.occurred_at, "notes": item.notes, "created_by_name": actor_name,
    } for item, actor_name in rows]


@app.post("/api/finance/expenses")
def create_expense(
    payload: ExpenseCreate,
    request: Request,
    user: User = Depends(require_permission("expenses.create")),
    db: Session = Depends(get_db),
):
    amount = money(payload.amount)
    if amount <= 0:
        raise HTTPException(422, "Expense must be at least 0.01 after currency rounding")
    occurred_at = payload.occurred_at or utcnow()
    expense = Expense(
        expense_code=next_code(db, Expense, "expense_code", "EXP"),
        category=payload.category, description=payload.description,
        amount=amount, currency=CURRENCY, payment_method=payload.method,
        reference=payload.reference, vendor=payload.vendor,
        occurred_at=occurred_at, notes=payload.notes, created_by=user.id,
    )
    db.add(expense)
    db.flush()
    finalize_code(expense, "expense_code", "EXP")
    _create_cashbook_entry(
        db, direction="expense", source_type="expense", source_id=expense.id,
        category=expense.category, description=expense.description, amount=amount,
        method=expense.payment_method, reference=expense.reference,
        occurred_at=expense.occurred_at, created_by=user.id,
    )
    log_event(
        db, request, user, "EXPENSE_CREATE", "expense", expense.id,
        new_value={"category": expense.category, "amount": str(amount), "method": expense.payment_method},
    )
    db.commit()
    return {
        "id": expense.id, "expense_code": expense.expense_code,
        "category": expense.category, "description": expense.description,
        "amount": str(amount), "currency": CURRENCY, "method": expense.payment_method,
        "occurred_at": expense.occurred_at,
    }


@app.get("/api/finance/cashbook")
def cashbook(
    request: Request,
    from_date: date | None = None,
    to_date: date | None = None,
    method: str | None = None,
    direction: str | None = None,
    limit: int = 200,
    user: User = Depends(require_permission("finance.view")),
    db: Session = Depends(get_db),
):
    if from_date and to_date and from_date > to_date:
        raise HTTPException(422, "from_date cannot be later than to_date")
    if not 1 <= limit <= 500:
        raise HTTPException(422, "limit must be between 1 and 500")
    if method is not None and method not in {"cash", "card", "bank_transfer", "wallet"}:
        raise HTTPException(422, "Unsupported payment method")
    if direction is not None and direction not in {"income", "expense"}:
        raise HTTPException(422, "Unsupported cashbook direction")
    filters = []
    if from_date:
        filters.append(CashbookEntry.occurred_at >= datetime.combine(from_date, datetime.min.time(), tzinfo=timezone.utc))
    if to_date:
        filters.append(CashbookEntry.occurred_at < datetime.combine(to_date + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc))
    if method:
        filters.append(CashbookEntry.method == method)
    if direction:
        filters.append(CashbookEntry.direction == direction)

    operational_filters = [*filters, CashbookEntry.source_type != "opening_balance"]
    totals = db.execute(select(
        func.coalesce(func.sum(case((CashbookEntry.direction == "income", CashbookEntry.amount), else_=0)), 0),
        func.coalesce(func.sum(case((CashbookEntry.direction == "expense", CashbookEntry.amount), else_=0)), 0),
    ).where(*operational_filters)).one()
    method_rows = db.execute(
        select(CashbookEntry.method, CashbookEntry.direction, func.sum(CashbookEntry.amount))
        .where(*operational_filters).group_by(CashbookEntry.method, CashbookEntry.direction)
    ).all()
    method_totals = {key: {"income": Decimal("0.00"), "expense": Decimal("0.00")} for key in ("cash", "card", "bank_transfer", "wallet")}
    for row_method, row_direction, row_amount in method_rows:
        method_totals[row_method][row_direction] = money(Decimal(row_amount or 0))
    opening_rows = db.execute(
        select(CashbookEntry.direction, CashbookEntry.amount)
        .where(CashbookEntry.source_type == "opening_balance")
    ).all()
    opening_balance = sum(
        (money(Decimal(amount) * (1 if direction == "income" else -1)) for direction, amount in opening_rows),
        Decimal("0.00"),
    )
    cash_lifetime = db.execute(select(
        func.coalesce(func.sum(case((CashbookEntry.direction == "income", CashbookEntry.amount), else_=0)), 0),
        func.coalesce(func.sum(case((CashbookEntry.direction == "expense", CashbookEntry.amount), else_=0)), 0),
    ).where(CashbookEntry.method == "cash", CashbookEntry.source_type != "opening_balance")).one()
    cash_balance = opening_balance + money(Decimal(cash_lifetime[0] or 0)) - money(Decimal(cash_lifetime[1] or 0))
    rows = db.execute(
        select(CashbookEntry, User.full_name)
        .outerjoin(User, User.id == CashbookEntry.created_by)
        .where(*filters)
        .order_by(CashbookEntry.occurred_at.desc(), CashbookEntry.id.desc())
        .limit(limit)
    ).all()
    count = db.scalar(select(func.count()).select_from(CashbookEntry).where(*filters)) or 0
    opening_balance_set = bool(db.scalar(select(func.count()).select_from(CashbookEntry).where(CashbookEntry.source_type == "opening_balance")))
    log_event(db, request, user, "VIEW_CASHBOOK", "cashbook", new_value={"from_date": str(from_date) if from_date else None, "to_date": str(to_date) if to_date else None})
    db.commit()
    income_total, expense_total = money(Decimal(totals[0] or 0)), money(Decimal(totals[1] or 0))
    return {
        "currency": CURRENCY,
        "summary": {
            "total_income": str(income_total),
            "total_expenses": str(expense_total),
            "net_movement": str(income_total - expense_total),
            "opening_balance": str(opening_balance),
            "cash_balance": str(cash_balance),
            "entries_count": count,
            "opening_balance_set": opening_balance_set,
        },
        "method_totals": [{
            "method": key, "income": str(value["income"]), "expenses": str(value["expense"]),
            "net": str(value["income"] - value["expense"]),
        } for key, value in method_totals.items()],
        "entries": [{
            "id": entry.id, "entry_code": entry.entry_code, "direction": entry.direction,
            "source_type": entry.source_type, "source_id": entry.source_id,
            "category": entry.category, "description": entry.description,
            "amount": str(entry.amount), "currency": entry.currency, "method": entry.method,
            "reference": entry.reference, "occurred_at": entry.occurred_at,
            "created_by_name": actor_name,
        } for entry, actor_name in rows],
    }


@app.post("/api/finance/cashbook/opening-balance")
def set_opening_balance(
    payload: OpeningBalanceCreate,
    request: Request,
    user: User = Depends(require_permission("finance.manage")),
    db: Session = Depends(get_db),
):
    exists = db.scalar(select(CashbookEntry.id).where(CashbookEntry.source_type == "opening_balance").limit(1))
    if exists:
        raise HTTPException(409, "Opening balance has already been recorded; use an audited adjustment entry instead")
    amount = money(payload.amount)
    if amount <= 0:
        raise HTTPException(422, "Opening balance must be at least 0.01")
    try:
        entry = _create_cashbook_entry(
            db, direction=payload.direction, source_type="opening_balance", source_id=1,
            category="opening_balance", description="الرصيد الافتتاحي للنقدية",
            amount=amount, method="cash", reference=None, occurred_at=utcnow(), created_by=user.id,
        )
        log_event(
            db, request, user, "OPENING_BALANCE_SET", "cashbook", entry.id,
            new_value={"direction": payload.direction, "amount": str(amount), "currency": CURRENCY},
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Opening balance has already been recorded; use an audited adjustment entry instead") from exc
    return {"entry_id": entry.id, "entry_code": entry.entry_code, "direction": entry.direction, "amount": str(amount), "currency": CURRENCY}


@app.get("/api/inventory/items")
def list_inventory_items(
    request: Request,
    q: str = "",
    include_inactive: bool = False,
    user: User = Depends(require_permission("inventory.view")),
    db: Session = Depends(get_db),
):
    today = clinic_today()
    filters = []
    if not include_inactive:
        filters.append(InventoryItem.is_active.is_(True))
    query = q.strip()
    if query:
        pattern = f"%{query}%"
        filters.append(or_(
            InventoryItem.name.ilike(pattern),
            InventoryItem.sku.ilike(pattern),
            InventoryItem.active_ingredient.ilike(pattern),
        ))
    items = db.scalars(select(InventoryItem).where(*filters).order_by(InventoryItem.name.asc()).limit(500)).all()
    available_condition = or_(
        and_(
            InventoryItem.category.in_(("medication", "vaccine")),
            InventoryBatch.expiry_date.is_not(None),
            InventoryBatch.expiry_date >= today,
        ),
        and_(
            InventoryItem.category.not_in(("medication", "vaccine")),
            or_(InventoryBatch.expiry_date.is_(None), InventoryBatch.expiry_date >= today),
        ),
    )
    unverified_condition = and_(
        InventoryItem.category.in_(("medication", "vaccine")),
        InventoryBatch.expiry_date.is_(None),
    )
    totals = db.execute(
        select(
            InventoryBatch.item_id,
            func.coalesce(func.sum(InventoryBatch.remaining_quantity), 0),
            func.coalesce(func.sum(case((available_condition, InventoryBatch.remaining_quantity), else_=0)), 0),
            func.coalesce(func.sum(case((
                InventoryBatch.expiry_date < today, InventoryBatch.remaining_quantity,
            ), else_=0)), 0),
            func.coalesce(func.sum(case((unverified_condition, InventoryBatch.remaining_quantity), else_=0)), 0),
        )
        .join(InventoryItem, InventoryItem.id == InventoryBatch.item_id)
        .group_by(InventoryBatch.item_id)
    ).all()
    by_item = {
        item_id: (
            stock_quantity(Decimal(on_hand or 0)),
            stock_quantity(Decimal(available or 0)),
            stock_quantity(Decimal(expired or 0)),
            stock_quantity(Decimal(unverified or 0)),
        )
        for item_id, on_hand, available, expired, unverified in totals
    }
    log_event(db, request, user, "VIEW_INVENTORY", "inventory_item")
    db.commit()
    result = []
    for item in items:
        on_hand, available, expired, unverified = by_item.get(
            item.id, (Decimal("0.000"), Decimal("0.000"), Decimal("0.000"), Decimal("0.000"))
        )
        item_payload = {
            "id": item.id, "sku": item.sku, "name": item.name, "category": item.category,
            "active_ingredient": item.active_ingredient, "dosage_form": item.dosage_form,
            "stock_unit": item.stock_unit, "reorder_level": str(item.reorder_level),
            "is_active": item.is_active, "on_hand": str(on_hand),
            "available_quantity": str(available), "expired_quantity": str(expired),
            "unverified_quantity": str(unverified),
            "low_stock": Decimal(item.reorder_level) > 0 and available <= Decimal(item.reorder_level),
        }
        if _can_view_finance(db, user):
            item_payload["default_sale_price"] = (
                str(money(Decimal(item.default_sale_price))) if item.default_sale_price is not None else None
            )
        result.append(item_payload)
    return result


@app.post("/api/inventory/items")
def create_inventory_item(
    payload: InventoryItemCreate,
    request: Request,
    user: User = Depends(require_permission("inventory.create")),
    db: Session = Depends(get_db),
):
    can_view_finance = _can_view_finance(db, user)
    if not can_view_finance and payload.default_sale_price is not None:
        raise HTTPException(403, "Finance view permission is required to set an inventory sale price")
    item = InventoryItem(
        sku=payload.sku, name=payload.name, category=payload.category,
        active_ingredient=payload.active_ingredient, dosage_form=payload.dosage_form,
        stock_unit=payload.stock_unit, reorder_level=payload.reorder_level,
        default_sale_price=payload.default_sale_price, created_by=user.id,
    )
    db.add(item)
    try:
        db.flush()
        log_event(
            db, request, user, "INVENTORY_ITEM_CREATE", "inventory_item", item.id,
            new_value={"sku": item.sku, "name": item.name, "category": item.category, "stock_unit": item.stock_unit},
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "SKU already exists or inventory item conflicts with a database constraint") from exc
    response = {
        "id": item.id, "sku": item.sku, "name": item.name, "category": item.category,
        "active_ingredient": item.active_ingredient, "dosage_form": item.dosage_form,
        "stock_unit": item.stock_unit, "reorder_level": str(stock_quantity(Decimal(item.reorder_level))),
        "is_active": item.is_active, "on_hand": "0.000", "available_quantity": "0.000",
        "expired_quantity": "0.000", "unverified_quantity": "0.000",
        "low_stock": Decimal(item.reorder_level) > 0,
    }
    if can_view_finance:
        response["default_sale_price"] = (
            str(money(Decimal(item.default_sale_price))) if item.default_sale_price is not None else None
        )
    return response


@app.put("/api/inventory/items/{item_id}")
def update_inventory_item(
    item_id: int,
    payload: InventoryItemUpdate,
    request: Request,
    user: User = Depends(require_permission("inventory.manage")),
    db: Session = Depends(get_db),
):
    item = db.scalar(
        select(InventoryItem).where(InventoryItem.id == item_id).with_for_update()
    )
    if not item:
        raise HTTPException(404, "Inventory item not found")

    has_batches = bool(db.scalar(
        select(func.count()).select_from(InventoryBatch).where(InventoryBatch.item_id == item.id)
    ) or 0)
    has_package_units = bool(db.scalar(
        select(func.count()).select_from(InventoryUnitConversion)
        .where(InventoryUnitConversion.inventory_item_id == item.id)
    ) or 0)
    if has_batches and payload.category != item.category:
        raise HTTPException(
            409,
            "An inventory item's category cannot change after batch history exists; create a new SKU instead",
        )
    if (has_batches or has_package_units) and payload.stock_unit != item.stock_unit:
        raise HTTPException(
            409,
            "An inventory item's base stock unit cannot change after batch history or package-unit definitions exist; create a new SKU and controlled stock migration",
        )

    can_view_finance = _can_view_finance(db, user)
    if not can_view_finance and "default_sale_price" in payload.model_fields_set:
        raise HTTPException(403, "Finance view permission is required to change an inventory sale price")
    changes = payload.model_dump()
    if not can_view_finance:
        changes.pop("default_sale_price", None)
    old_value = {
        "sku": item.sku,
        "name": item.name,
        "category": item.category,
        "active_ingredient": item.active_ingredient,
        "dosage_form": item.dosage_form,
        "stock_unit": item.stock_unit,
        "reorder_level": str(item.reorder_level),
        "default_sale_price": str(item.default_sale_price) if item.default_sale_price is not None else None,
        "is_active": item.is_active,
    }
    for field, value in changes.items():
        setattr(item, field, value)

    new_value = {
        "sku": item.sku,
        "name": item.name,
        "category": item.category,
        "active_ingredient": item.active_ingredient,
        "dosage_form": item.dosage_form,
        "stock_unit": item.stock_unit,
        "reorder_level": str(item.reorder_level),
        "default_sale_price": str(item.default_sale_price) if item.default_sale_price is not None else None,
        "is_active": item.is_active,
    }
    try:
        log_event(
            db, request, user, "INVENTORY_ITEM_UPDATE", "inventory_item", item.id,
            old_value=old_value, new_value=new_value,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "SKU already exists or inventory item conflicts with a database constraint") from exc

    response = {"id": item.id, **new_value}
    if not can_view_finance:
        response.pop("default_sale_price", None)
    return response


@app.get("/api/inventory/receipts")
def list_inventory_receipts(
    request: Request,
    limit: int = 100,
    user: User = Depends(require_permission("inventory.view")),
    db: Session = Depends(get_db),
):
    if not 1 <= limit <= 500:
        raise HTTPException(422, "limit must be between 1 and 500")
    rows = db.execute(
        select(InventoryReceipt, User.full_name)
        .join(User, User.id == InventoryReceipt.created_by)
        .order_by(InventoryReceipt.received_at.desc(), InventoryReceipt.id.desc())
        .limit(limit)
    ).all()
    can_view_finance = _can_view_finance(db, user)
    log_event(db, request, user, "VIEW_INVENTORY_RECEIPTS", "inventory_receipt")
    db.commit()
    result = []
    for receipt, actor_name in rows:
        receipt_payload = {
            "id": receipt.id, "receipt_code": receipt.receipt_code,
            "supplier": receipt.supplier, "reference": receipt.reference,
            "status": receipt.status, "received_at": receipt.received_at,
            "created_by_name": actor_name,
        }
        if can_view_finance:
            receipt_payload.update({
                "total_cost": str(receipt.total_cost),
                "payment_method": receipt.payment_method,
                "paid_at": receipt.paid_at,
            })
        result.append(receipt_payload)
    return result


@app.get("/api/inventory/items/{item_id}/unit-conversions")
def list_inventory_unit_conversions(
    item_id: int,
    request: Request,
    include_inactive: bool = False,
    user: User = Depends(require_permission("inventory.view")),
    db: Session = Depends(get_db),
):
    item = db.get(InventoryItem, item_id)
    if not item:
        raise HTTPException(404, "Inventory item not found")
    if include_inactive and not user.is_admin and not _has_permission(db, user.id, "inventory.manage"):
        request.state.denied_permission = "inventory.manage"
        raise HTTPException(403, "Inventory manage permission is required to view inactive package units")
    filters = [InventoryUnitConversion.inventory_item_id == item_id]
    if not include_inactive:
        filters.append(InventoryUnitConversion.is_active.is_(True))
    rows = db.scalars(
        select(InventoryUnitConversion).where(*filters)
        .order_by(InventoryUnitConversion.unit_label.asc(), InventoryUnitConversion.version.desc())
    ).all()
    log_event(db, request, user, "VIEW_INVENTORY_UNIT_CONVERSIONS", "inventory_item", item_id)
    db.commit()
    return [
        {
            "id": row.id,
            "inventory_item_id": row.inventory_item_id,
            "unit_label": row.unit_label,
            "base_units_per_package": str(row.base_units_per_package),
            "version": row.version,
            "is_active": row.is_active,
            "created_at": row.created_at,
        }
        for row in rows
    ]


@app.post("/api/inventory/items/{item_id}/unit-conversions")
def create_inventory_unit_conversion(
    item_id: int,
    payload: InventoryUnitConversionCreate,
    request: Request,
    user: User = Depends(require_permission("inventory.manage")),
    db: Session = Depends(get_db),
):
    item = db.scalar(
        select(InventoryItem).where(InventoryItem.id == item_id).with_for_update()
    )
    if not item:
        raise HTTPException(404, "Inventory item not found")
    if not item.is_active:
        raise HTTPException(409, "Cannot add a package unit to an inactive inventory item")
    existing = db.scalars(
        select(InventoryUnitConversion)
        .where(InventoryUnitConversion.inventory_item_id == item_id)
        .order_by(InventoryUnitConversion.id)
        .with_for_update()
    ).all()
    if any(row.is_active and row.unit_label.casefold() == payload.unit_label.casefold() for row in existing):
        raise HTTPException(409, "An active package unit with this label already exists")
    version = max(
        (row.version for row in existing if row.unit_label.casefold() == payload.unit_label.casefold()),
        default=0,
    ) + 1
    conversion = InventoryUnitConversion(
        inventory_item_id=item_id,
        unit_label=payload.unit_label,
        base_units_per_package=payload.base_units_per_package,
        version=version,
        is_active=True,
        created_by=user.id,
    )
    db.add(conversion)
    try:
        db.flush()
        log_event(
            db, request, user, "INVENTORY_UNIT_CONVERSION_CREATE",
            "inventory_item", item_id,
            new_value={
                "conversion_id": conversion.id,
                "unit_label": conversion.unit_label,
                "base_units_per_package": str(conversion.base_units_per_package),
                "version": conversion.version,
            },
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Package unit conflicts with an existing conversion") from exc
    return {
        "id": conversion.id,
        "inventory_item_id": conversion.inventory_item_id,
        "unit_label": conversion.unit_label,
        "base_units_per_package": str(conversion.base_units_per_package),
        "version": conversion.version,
        "is_active": conversion.is_active,
        "created_at": conversion.created_at,
    }


@app.post("/api/inventory/unit-conversions/{conversion_id}/deactivate")
def deactivate_inventory_unit_conversion(
    conversion_id: int,
    request: Request,
    user: User = Depends(require_permission("inventory.manage")),
    db: Session = Depends(get_db),
):
    conversion = db.scalar(
        select(InventoryUnitConversion)
        .where(InventoryUnitConversion.id == conversion_id)
        .with_for_update()
    )
    if not conversion:
        raise HTTPException(404, "Package unit conversion not found")
    if conversion.is_active:
        conversion.is_active = False
        log_event(
            db, request, user, "INVENTORY_UNIT_CONVERSION_DEACTIVATE",
            "inventory_item", conversion.inventory_item_id,
            old_value={
                "conversion_id": conversion.id,
                "unit_label": conversion.unit_label,
                "base_units_per_package": str(conversion.base_units_per_package),
                "version": conversion.version,
            },
            new_value={"is_active": False},
        )
        db.commit()
    return {
        "id": conversion.id,
        "inventory_item_id": conversion.inventory_item_id,
        "unit_label": conversion.unit_label,
        "base_units_per_package": str(conversion.base_units_per_package),
        "version": conversion.version,
        "is_active": conversion.is_active,
    }


@app.post("/api/inventory/receipts")
def create_inventory_receipt(
    payload: InventoryReceiptCreate,
    request: Request,
    user: User = Depends(require_permission("inventory.create")),
    db: Session = Depends(get_db),
):
    if payload.paid and not user.is_admin and not _has_permission(db, user.id, "finance.create"):
        request.state.denied_permission = "finance.create"
        raise HTTPException(403, "Finance create permission is required to post a paid stock receipt")
    item_ids = sorted({line.inventory_item_id for line in payload.items})
    item_rows = db.scalars(
        select(InventoryItem).where(InventoryItem.id.in_(item_ids)).order_by(InventoryItem.id).with_for_update()
    ).all()
    items_by_id = {item.id: item for item in item_rows}
    if len(items_by_id) != len(item_ids) or any(not item.is_active for item in item_rows):
        raise HTTPException(422, "Every receipt line must reference an active inventory item")

    conversion_ids = sorted({
        line.unit_conversion_id for line in payload.items if line.unit_conversion_id is not None
    })
    conversion_rows = []
    if conversion_ids:
        conversion_rows = db.scalars(
            select(InventoryUnitConversion)
            .where(InventoryUnitConversion.id.in_(conversion_ids))
            .order_by(InventoryUnitConversion.id)
            .with_for_update()
        ).all()
    conversions_by_id = {row.id: row for row in conversion_rows}
    if len(conversions_by_id) != len(conversion_ids):
        raise HTTPException(422, "One or more selected package units no longer exist")

    received_at = payload.received_at or utcnow()
    received_local_date = received_at.astimezone(ZoneInfo("Africa/Cairo")).date()
    prepared_lines = []
    total_cost = Decimal("0.00")
    max_base_quantity = Decimal("999999999.999")
    max_base_unit_cost = Decimal("9999999999.99999999")

    for line in payload.items:
        item = items_by_id[line.inventory_item_id]
        if item.category in {"medication", "vaccine"} and line.expiry_date is None:
            raise HTTPException(422, f"Expiry date is required for {item.category} stock: {item.name}")
        if line.expiry_date is not None and line.expiry_date < received_local_date:
            raise HTTPException(422, f"Cannot receive already expired stock: {item.name} / {line.batch_number}")

        if line.unit_conversion_id is None:
            conversion = None
            unit_label = item.stock_unit
            factor = Decimal("1.000000")
        else:
            conversion = conversions_by_id[line.unit_conversion_id]
            if conversion.inventory_item_id != item.id:
                raise HTTPException(422, "Selected package unit does not belong to the selected inventory item")
            if not conversion.is_active:
                raise HTTPException(422, "Selected package unit is inactive; choose an active unit")
            unit_label = conversion.unit_label
            factor = Decimal(conversion.base_units_per_package)

        raw_base_quantity = line.quantity * factor
        base_quantity = stock_quantity(raw_base_quantity)
        if base_quantity <= 0 or base_quantity != raw_base_quantity:
            raise HTTPException(
                422,
                f"Package quantity for {item.name} does not convert exactly to the supported 0.001 {item.stock_unit} precision",
            )
        if base_quantity > max_base_quantity:
            raise HTTPException(422, f"Converted stock quantity exceeds the supported precision for {item.name}")

        raw_base_unit_cost = line.unit_cost / factor
        base_unit_cost = stock_unit_cost(raw_base_unit_cost)
        if base_unit_cost > max_base_unit_cost:
            raise HTTPException(422, f"Converted base-unit cost exceeds the supported precision for {item.name}")
        if line.unit_cost > 0 and base_unit_cost <= 0:
            raise HTTPException(422, f"Package cost is too small to represent for {item.stock_unit}")

        total_cost += line.quantity * line.unit_cost
        prepared_lines.append({
            "line": line,
            "item": item,
            "conversion": conversion,
            "unit_label": unit_label,
            "factor": factor,
            "base_quantity": base_quantity,
            "base_unit_cost": base_unit_cost,
        })

    total_cost = money(total_cost)
    if payload.paid and total_cost <= 0:
        raise HTTPException(422, "Rounded purchase total must be greater than 0.00 for a paid receipt")
    if total_cost > Decimal("9999999999.99"):
        raise HTTPException(422, "Stock receipt total exceeds the supported EGP precision")
    receipt = InventoryReceipt(
        receipt_code=f"RCV-{uuid.uuid4().hex[:12].upper()}",
        supplier=payload.supplier, reference=payload.reference,
        status="unpaid",
        total_cost=total_cost, payment_method=None,
        received_at=received_at, paid_at=None,
        created_by=user.id,
    )
    db.add(receipt)
    db.flush()

    created_batches = []
    for prepared in prepared_lines:
        line = prepared["line"]
        item = prepared["item"]
        conversion = prepared["conversion"]
        base_quantity = prepared["base_quantity"]
        base_unit_cost = prepared["base_unit_cost"]
        batch = InventoryBatch(
            item_id=item.id,
            receipt_id=receipt.id,
            unit_conversion_id=conversion.id if conversion else None,
            receipt_unit_label=prepared["unit_label"],
            receipt_quantity=line.quantity,
            base_units_per_receipt_unit=prepared["factor"],
            receipt_unit_cost=line.unit_cost,
            batch_number=line.batch_number,
            expiry_date=line.expiry_date,
            received_quantity=base_quantity,
            remaining_quantity=base_quantity,
            unit_cost=base_unit_cost,
            received_at=received_at,
            created_by=user.id,
        )
        db.add(batch)
        db.flush()
        movement = _create_stock_movement(
            db, item_id=item.id, batch_id=batch.id, source_type="receipt",
            source_id=receipt.id, direction="in", quantity=base_quantity,
            unit_cost=base_unit_cost,
            reason=f"Stock receipt {receipt.receipt_code} from {receipt.supplier} ({line.quantity} {prepared['unit_label']})",
            created_by=user.id, occurred_at=received_at,
        )
        created_batches.append({
            "batch_id": batch.id, "item_id": item.id, "sku": item.sku,
            "batch_number": batch.batch_number, "quantity": str(batch.remaining_quantity),
            "stock_unit": item.stock_unit,
            "receipt_unit_label": batch.receipt_unit_label,
            "receipt_quantity": str(batch.receipt_quantity),
            "base_units_per_receipt_unit": str(batch.base_units_per_receipt_unit),
            "movement_code": movement.movement_code,
        })

    cashbook_entry = None
    cash_expense = None
    if payload.paid:
        paid_at = utcnow()
        cash_expense = Expense(
            expense_code=next_code(db, Expense, "expense_code", "EXP"),
            category="medicines",
            description=f"Stock purchase from {receipt.supplier}",
            amount=total_cost, currency=CURRENCY,
            payment_method=payload.payment_method or "cash",
            reference=payload.reference, vendor=receipt.supplier,
            occurred_at=paid_at, notes=f"Inventory receipt {receipt.receipt_code}",
            created_by=user.id,
        )
        db.add(cash_expense)
        db.flush()
        finalize_code(cash_expense, "expense_code", "EXP")
        receipt.status = "paid"
        receipt.payment_method = payload.payment_method or "cash"
        receipt.paid_at = paid_at
        receipt.expense_id = cash_expense.id
        cashbook_entry = _create_cashbook_entry(
            db, direction="expense", source_type="expense", source_id=cash_expense.id,
            category=cash_expense.category, description=cash_expense.description,
            amount=total_cost, method=cash_expense.payment_method,
            reference=payload.reference, occurred_at=cash_expense.occurred_at, created_by=user.id,
        )
    log_event(
        db, request, user, "INVENTORY_RECEIPT_CREATE", "inventory_receipt", receipt.id,
        new_value={
            "receipt_code": receipt.receipt_code, "supplier": receipt.supplier,
            "status": receipt.status, "total_cost": str(total_cost),
            "batch_ids": [row["batch_id"] for row in created_batches],
            "cashbook_entry_code": cashbook_entry.entry_code if cashbook_entry else None,
            "expense_code": cash_expense.expense_code if cash_expense else None,
        },
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Stock receipt conflicts with an existing batch or financial entry") from exc
    response = {
        "id": receipt.id, "receipt_code": receipt.receipt_code, "supplier": receipt.supplier,
        "status": receipt.status, "batches": created_batches,
    }
    if _can_view_finance(db, user):
        response.update({
            "total_cost": str(total_cost), "currency": CURRENCY,
            "cashbook_entry_code": cashbook_entry.entry_code if cashbook_entry else None,
            "expense_code": cash_expense.expense_code if cash_expense else None,
        })
    return response


@app.post("/api/inventory/receipts/{receipt_id}/pay")
def pay_inventory_receipt(
    receipt_id: int,
    payload: InventoryReceiptPay,
    request: Request,
    user: User = Depends(require_permission("finance.create")),
    db: Session = Depends(get_db),
):
    receipt = db.scalar(select(InventoryReceipt).where(InventoryReceipt.id == receipt_id).with_for_update())
    if not receipt:
        raise HTTPException(404, "Inventory receipt not found")
    if receipt.status == "paid":
        raise HTTPException(409, "Inventory receipt has already been paid")
    if Decimal(receipt.total_cost) <= 0:
        raise HTTPException(409, "A zero-value stock receipt cannot create a cashbook payment")
    paid_at = utcnow()
    cash_expense = Expense(
        expense_code=next_code(db, Expense, "expense_code", "EXP"),
        category="medicines",
        description=f"Stock purchase from {receipt.supplier}",
        amount=Decimal(receipt.total_cost), currency=CURRENCY,
        payment_method=payload.payment_method,
        reference=payload.reference or receipt.reference, vendor=receipt.supplier,
        occurred_at=paid_at, notes=f"Inventory receipt {receipt.receipt_code}",
        created_by=user.id,
    )
    db.add(cash_expense)
    db.flush()
    finalize_code(cash_expense, "expense_code", "EXP")
    receipt.status = "paid"
    receipt.payment_method = payload.payment_method
    receipt.paid_at = paid_at
    receipt.expense_id = cash_expense.id
    entry = _create_cashbook_entry(
        db, direction="expense", source_type="expense", source_id=cash_expense.id,
        category=cash_expense.category, description=cash_expense.description,
        amount=Decimal(receipt.total_cost), method=cash_expense.payment_method,
        reference=cash_expense.reference, occurred_at=cash_expense.occurred_at, created_by=user.id,
    )
    log_event(
        db, request, user, "INVENTORY_RECEIPT_PAID", "inventory_receipt", receipt.id,
        old_value={"status": "unpaid"}, new_value={
            "status": "paid", "payment_method": payload.payment_method,
            "expense_code": cash_expense.expense_code,
            "cashbook_entry_code": entry.entry_code, "amount": str(receipt.total_cost),
        },
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Inventory receipt payment was already recorded") from exc
    return {"ok": True, "receipt_id": receipt.id, "status": receipt.status, "expense_code": cash_expense.expense_code, "cashbook_entry_code": entry.entry_code}


@app.get("/api/inventory/batches")
def list_inventory_batches(
    request: Request,
    item_id: int | None = None,
    expiring_within_days: int | None = None,
    include_depleted: bool = False,
    limit: int = 300,
    user: User = Depends(require_permission("inventory.view")),
    db: Session = Depends(get_db),
):
    if not 1 <= limit <= 500:
        raise HTTPException(422, "limit must be between 1 and 500")
    if expiring_within_days is not None and not 0 <= expiring_within_days <= 365:
        raise HTTPException(422, "expiring_within_days must be between 0 and 365")
    today = clinic_today()
    filters = []
    if item_id is not None:
        filters.append(InventoryBatch.item_id == item_id)
    if not include_depleted:
        filters.append(InventoryBatch.remaining_quantity > 0)
    if expiring_within_days is not None:
        filters.extend([
            InventoryBatch.expiry_date.is_not(None),
            InventoryBatch.expiry_date >= today,
            InventoryBatch.expiry_date <= today + timedelta(days=expiring_within_days),
        ])
    rows = db.execute(
        select(InventoryBatch, InventoryItem, InventoryReceipt)
        .join(InventoryItem, InventoryItem.id == InventoryBatch.item_id)
        .join(InventoryReceipt, InventoryReceipt.id == InventoryBatch.receipt_id)
        .where(*filters)
        .order_by(
            case((InventoryBatch.expiry_date.is_(None), 1), else_=0),
            InventoryBatch.expiry_date.asc(),
            InventoryBatch.received_at.asc(),
            InventoryBatch.id.asc(),
        ).limit(limit)
    ).all()
    can_view_finance = _can_view_finance(db, user)
    log_event(db, request, user, "VIEW_INVENTORY_BATCHES", "inventory_batch")
    db.commit()
    result = []
    for batch, item, receipt in rows:
        batch_payload = {
            "id": batch.id, "item_id": item.id, "sku": item.sku, "item_name": item.name,
            "category": item.category, "stock_unit": item.stock_unit,
            "expiry_missing": bool(item.category in {"medication", "vaccine"} and batch.expiry_date is None),
            "receipt_id": receipt.id, "receipt_code": receipt.receipt_code,
            "supplier": receipt.supplier, "batch_number": batch.batch_number,
            "expiry_date": batch.expiry_date.isoformat() if batch.expiry_date else None,
            "received_quantity": str(batch.received_quantity), "remaining_quantity": str(batch.remaining_quantity),
            "receipt_unit_label": batch.receipt_unit_label,
            "receipt_quantity": str(batch.receipt_quantity),
            "base_units_per_receipt_unit": str(batch.base_units_per_receipt_unit),
            "received_at": batch.received_at,
            "expired": bool(batch.expiry_date and batch.expiry_date < today),
        }
        if can_view_finance:
            batch_payload["unit_cost"] = str(batch.unit_cost)
        result.append(batch_payload)
    return result


@app.get("/api/inventory/movements")
def list_stock_movements(
    request: Request,
    item_id: int | None = None,
    limit: int = 200,
    user: User = Depends(require_permission("inventory.view")),
    db: Session = Depends(get_db),
):
    if not 1 <= limit <= 500:
        raise HTTPException(422, "limit must be between 1 and 500")
    filters = [StockMovement.item_id == item_id] if item_id is not None else []
    rows = db.execute(
        select(StockMovement, InventoryItem, InventoryBatch, User.full_name)
        .join(InventoryItem, InventoryItem.id == StockMovement.item_id)
        .join(InventoryBatch, InventoryBatch.id == StockMovement.batch_id)
        .join(User, User.id == StockMovement.created_by)
        .where(*filters)
        .order_by(StockMovement.occurred_at.desc(), StockMovement.id.desc())
        .limit(limit)
    ).all()
    can_view_finance = _can_view_finance(db, user)
    log_event(db, request, user, "VIEW_STOCK_MOVEMENTS", "stock_movement")
    db.commit()
    result = []
    for movement, item, batch, actor_name in rows:
        movement_payload = {
            "id": movement.id, "movement_code": movement.movement_code,
            "item_id": item.id, "item_name": item.name, "sku": item.sku,
            "batch_id": batch.id, "batch_number": batch.batch_number,
            "source_type": movement.source_type, "source_id": movement.source_id,
            "direction": movement.direction, "quantity": str(movement.quantity),
            "reason": movement.reason, "occurred_at": movement.occurred_at,
            "created_by_name": actor_name,
        }
        if can_view_finance:
            movement_payload["unit_cost"] = str(movement.unit_cost)
        result.append(movement_payload)
    return result


@app.post("/api/inventory/batches/{batch_id}/adjustments")
def adjust_inventory_batch(
    batch_id: int,
    payload: InventoryAdjustmentCreate,
    request: Request,
    user: User = Depends(require_permission("inventory.manage")),
    db: Session = Depends(get_db),
):
    batch = db.scalar(select(InventoryBatch).where(InventoryBatch.id == batch_id).with_for_update())
    if not batch:
        raise HTTPException(404, "Inventory batch not found")
    quantity = stock_quantity(payload.quantity)
    remaining = stock_quantity(Decimal(batch.remaining_quantity))
    received = stock_quantity(Decimal(batch.received_quantity))
    if payload.direction == "out" and quantity > remaining:
        raise HTTPException(409, f"Adjustment exceeds remaining batch stock ({remaining})")
    if payload.direction == "in" and batch.expiry_date and batch.expiry_date < clinic_today():
        raise HTTPException(409, "Expired stock cannot be added back; receive a new valid batch instead")
    if payload.direction == "in" and received + quantity > Decimal("9999999999.999"):
        raise HTTPException(422, "Adjusted batch quantity exceeds the supported precision")

    adjustment = InventoryAdjustment(
        batch_id=batch.id, direction=payload.direction, quantity=quantity,
        reason=payload.reason, created_by=user.id,
    )
    db.add(adjustment)
    db.flush()
    if payload.direction == "in":
        # Preserve the supplier's original received quantity; adjustments only change the on-hand projection.
        batch.remaining_quantity = stock_quantity(remaining + quantity)
    else:
        batch.remaining_quantity = stock_quantity(remaining - quantity)

    movement = _create_stock_movement(
        db, item_id=batch.item_id, batch_id=batch.id, source_type="adjustment",
        source_id=adjustment.id, direction=payload.direction, quantity=quantity,
        unit_cost=Decimal(batch.unit_cost), reason=payload.reason, created_by=user.id,
        occurred_at=adjustment.occurred_at,
    )
    log_event(
        db, request, user, "INVENTORY_ADJUSTMENT", "inventory_adjustment", adjustment.id,
        new_value={
            "batch_id": batch.id, "direction": payload.direction, "quantity": str(quantity),
            "reason": payload.reason, "movement_code": movement.movement_code,
        },
    )
    db.commit()
    return {
        "id": adjustment.id, "batch_id": batch.id, "direction": payload.direction,
        "quantity": str(quantity), "remaining_quantity": str(batch.remaining_quantity),
        "movement_code": movement.movement_code,
    }


@app.post("/api/inventory/batches/{batch_id}/stocktake")
def stocktake_inventory_batch(
    batch_id: int,
    payload: InventoryStocktake,
    request: Request,
    user: User = Depends(require_permission("inventory.manage")),
    db: Session = Depends(get_db),
):
    batch = db.scalar(
        select(InventoryBatch).where(InventoryBatch.id == batch_id).with_for_update()
    )
    if not batch:
        raise HTTPException(404, "Inventory batch not found")

    expected = stock_quantity(payload.expected_quantity)
    counted = stock_quantity(payload.counted_quantity)
    current = stock_quantity(Decimal(batch.remaining_quantity))

    # Fail closed if another user has received, dispensed or adjusted this batch
    # after the operator opened the stocktake form.
    if current != expected:
        raise HTTPException(
            409,
            f"Stock changed while the count was being prepared. Current system quantity is {current}; refresh and recount.",
        )

    delta = stock_quantity(counted - current)
    old_value = {
        "batch_id": batch.id,
        "batch_number": batch.batch_number,
        "expected_quantity": str(expected),
        "counted_quantity": str(current),
    }

    if delta == 0:
        log_event(
            db, request, user, "INVENTORY_STOCKTAKE_NO_CHANGE",
            "inventory_batch", batch.id,
            old_value=old_value,
            new_value={**old_value, "difference": "0.000", "reason": payload.reason},
        )
        db.commit()
        return {
            "batch_id": batch.id,
            "expected_quantity": str(expected),
            "counted_quantity": str(counted),
            "difference": "0.000",
            "remaining_quantity": str(current),
            "changed": False,
            "expired": bool(batch.expiry_date and batch.expiry_date < clinic_today()),
            "movement_code": None,
        }

    direction = "in" if delta > 0 else "out"
    quantity = stock_quantity(abs(delta))
    adjustment = InventoryAdjustment(
        batch_id=batch.id,
        direction=direction,
        quantity=quantity,
        reason=f"Stocktake: {payload.reason}",
        created_by=user.id,
    )
    db.add(adjustment)
    db.flush()

    # Stocktake records what is physically present. An expired batch may be
    # counted accurately, but the existing FEFO logic still excludes it.
    batch.remaining_quantity = counted
    movement = _create_stock_movement(
        db,
        item_id=batch.item_id,
        batch_id=batch.id,
        source_type="adjustment",
        source_id=adjustment.id,
        direction=direction,
        quantity=quantity,
        unit_cost=Decimal(batch.unit_cost),
        reason=f"Stocktake: {payload.reason}",
        created_by=user.id,
        occurred_at=adjustment.occurred_at,
    )
    log_event(
        db, request, user, "INVENTORY_STOCKTAKE",
        "inventory_batch", batch.id,
        old_value=old_value,
        new_value={
            "batch_id": batch.id,
            "batch_number": batch.batch_number,
            "expected_quantity": str(expected),
            "counted_quantity": str(counted),
            "difference": str(delta),
            "direction": direction,
            "reason": payload.reason,
            "adjustment_id": adjustment.id,
            "movement_code": movement.movement_code,
            "expired": bool(batch.expiry_date and batch.expiry_date < clinic_today()),
        },
    )
    db.commit()
    return {
        "batch_id": batch.id,
        "expected_quantity": str(expected),
        "counted_quantity": str(counted),
        "difference": str(delta),
        "remaining_quantity": str(batch.remaining_quantity),
        "changed": True,
        "expired": bool(batch.expiry_date and batch.expiry_date < clinic_today()),
        "movement_code": movement.movement_code,
    }


@app.get("/api/inventory/supplier-returns")
def list_supplier_returns(
    request: Request,
    limit: int = 200,
    user: User = Depends(require_permission("inventory.view")),
    db: Session = Depends(get_db),
):
    if not 1 <= limit <= 500:
        raise HTTPException(422, "limit must be between 1 and 500")
    rows = db.execute(
        select(SupplierReturn, User.full_name)
        .join(User, User.id == SupplierReturn.created_by)
        .order_by(SupplierReturn.created_at.desc(), SupplierReturn.id.desc())
        .limit(limit)
    ).all()
    can_view_finance = _can_view_finance(db, user)
    settled_by_return = {}
    if can_view_finance:
        settled_rows = db.execute(
            select(
                SupplierCreditSettlement.supplier_return_id,
                func.coalesce(func.sum(SupplierCreditSettlement.amount), 0),
            )
            .group_by(SupplierCreditSettlement.supplier_return_id)
        ).all()
        settled_by_return = {
            return_id: money(Decimal(amount or 0)) for return_id, amount in settled_rows
        }
    log_event(db, request, user, "VIEW_SUPPLIER_RETURNS", "supplier_return")
    db.commit()
    result = []
    for document, actor_name in rows:
        return_payload = {
            "id": document.id,
            "return_code": document.return_code,
            "supplier": document.supplier,
            "credit_note_number": document.credit_note_number,
            "reason": document.reason,
            "status": document.status,
            "created_at": document.created_at,
            "created_by_name": actor_name,
        }
        if can_view_finance:
            settled = settled_by_return.get(document.id, Decimal("0.00"))
            outstanding = money(Decimal(document.total_credit) - settled)
            return_payload.update({
                "total_credit": str(document.total_credit),
                "settled_amount": str(settled),
                "outstanding_credit": str(outstanding),
            })
        result.append(return_payload)
    return result


@app.post("/api/inventory/supplier-returns")
def create_supplier_return(
    payload: SupplierReturnCreate,
    request: Request,
    user: User = Depends(require_permission("inventory.manage")),
    db: Session = Depends(get_db),
):
    batch_ids = sorted(line.batch_id for line in payload.lines)
    locked_batches = db.scalars(
        select(InventoryBatch)
        .where(InventoryBatch.id.in_(batch_ids))
        .order_by(InventoryBatch.id)
        .with_for_update()
    ).all()
    batches_by_id = {batch.id: batch for batch in locked_batches}
    if len(batches_by_id) != len(batch_ids):
        raise HTTPException(404, "One or more selected inventory batches were not found")

    prepared_lines = []
    total_credit = Decimal("0.00")
    for line in payload.lines:
        batch = batches_by_id[line.batch_id]
        quantity = stock_quantity(line.quantity)
        remaining = stock_quantity(Decimal(batch.remaining_quantity))
        if quantity > remaining:
            raise HTTPException(
                409,
                f"Cannot return {quantity} units from batch {batch.batch_number}; only {remaining} remain.",
            )
        receipt = db.get(InventoryReceipt, batch.receipt_id)
        if not receipt or receipt.supplier.strip().casefold() != payload.supplier.strip().casefold():
            raise HTTPException(
                422,
                f"Batch {batch.batch_number} was not received from the selected supplier.",
            )
        item = db.get(InventoryItem, batch.item_id)
        if not item:
            raise HTTPException(409, f"Inventory item for batch {batch.batch_number} is unavailable.")
        unit_cost = stock_unit_cost(Decimal(batch.unit_cost))
        package_factor = Decimal(batch.base_units_per_receipt_unit)
        if package_factor <= 0:
            raise HTTPException(409, f"Batch {batch.batch_number} has an invalid historical package conversion snapshot.")
        # Derive the credit from the immutable package price. Use cumulative
        # returned quantity/value for this batch so repeated partial returns
        # cannot accumulate a one-cent rounding loss or gain.
        previous_returned_quantity, previous_credit_total = db.execute(
            select(
                func.coalesce(func.sum(SupplierReturnLine.quantity), 0),
                func.coalesce(func.sum(SupplierReturnLine.credit_total), 0),
            ).where(SupplierReturnLine.batch_id == batch.id)
        ).one()
        cumulative_returned_quantity = Decimal(previous_returned_quantity or 0) + quantity
        cumulative_credit_target = money(
            (cumulative_returned_quantity / package_factor) * Decimal(batch.receipt_unit_cost)
        )
        line_credit = money(cumulative_credit_target - Decimal(previous_credit_total or 0))
        if line_credit < 0:
            raise HTTPException(409, f"Batch {batch.batch_number} has inconsistent supplier-return credit history.")
        prepared_lines.append((line, batch, item, quantity, unit_cost, line_credit))
        total_credit += line_credit

    total_credit = money(total_credit)
    if total_credit > Decimal("9999999999.99"):
        raise HTTPException(422, "Supplier credit note exceeds supported EGP precision.")

    document = SupplierReturn(
        return_code=next_code(db, SupplierReturn, "return_code", "SRT"),
        supplier=payload.supplier,
        credit_note_number=payload.credit_note_number,
        reason=payload.reason,
        total_credit=total_credit,
        status="issued",
        created_by=user.id,
    )
    db.add(document)
    db.flush()
    finalize_code(document, "return_code", "SRT")

    result_lines = []
    for _line, batch, item, quantity, unit_cost, line_credit in prepared_lines:
        adjustment = InventoryAdjustment(
            batch_id=batch.id,
            direction="out",
            quantity=quantity,
            reason=f"Supplier return {document.return_code}: {payload.reason}",
            created_by=user.id,
        )
        db.add(adjustment)
        db.flush()
        batch.remaining_quantity = stock_quantity(Decimal(batch.remaining_quantity) - quantity)
        movement = _create_stock_movement(
            db,
            item_id=item.id,
            batch_id=batch.id,
            source_type="adjustment",
            source_id=adjustment.id,
            direction="out",
            quantity=quantity,
            unit_cost=unit_cost,
            reason=f"Supplier return {document.return_code} to {payload.supplier}",
            created_by=user.id,
            occurred_at=adjustment.occurred_at,
        )
        detail = SupplierReturnLine(
            supplier_return_id=document.id,
            batch_id=batch.id,
            adjustment_id=adjustment.id,
            sku=item.sku,
            item_name=item.name,
            batch_number=batch.batch_number,
            quantity=quantity,
            unit_cost=unit_cost,
            credit_total=line_credit,
        )
        db.add(detail)
        line_payload = {
            "batch_id": batch.id,
            "sku": item.sku,
            "item_name": item.name,
            "batch_number": batch.batch_number,
            "quantity": str(quantity),
            "remaining_quantity": str(batch.remaining_quantity),
            "movement_code": movement.movement_code,
        }
        if _can_view_finance(db, user):
            line_payload.update({
                "unit_cost": str(unit_cost),
                "credit_total": str(line_credit),
            })
        result_lines.append(line_payload)

    log_event(
        db, request, user, "INVENTORY_SUPPLIER_RETURN_CREATE",
        "supplier_return", document.id,
        new_value={
            "return_code": document.return_code,
            "supplier": document.supplier,
            "credit_note_number": document.credit_note_number,
            "reason": document.reason,
            "total_credit": str(total_credit),
            "lines": result_lines,
        },
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Supplier return conflicts with an existing stock or credit-note record") from exc

    response = {
        "id": document.id,
        "return_code": document.return_code,
        "supplier": document.supplier,
        "credit_note_number": document.credit_note_number,
        "reason": document.reason,
        "status": document.status,
        "lines": result_lines,
    }
    if _can_view_finance(db, user):
        response.update({
            "total_credit": str(total_credit),
            "settled_amount": "0.00",
            "outstanding_credit": str(total_credit),
            "currency": CURRENCY,
        })
    return response


@app.post("/api/inventory/supplier-returns/{return_id}/settlements")
def settle_supplier_credit_note(
    return_id: int,
    payload: SupplierCreditSettlementCreate,
    request: Request,
    user: User = Depends(require_permission("finance.create")),
    db: Session = Depends(get_db),
):
    document = db.scalar(
        select(SupplierReturn).where(SupplierReturn.id == return_id).with_for_update()
    )
    if not document:
        raise HTTPException(404, "Supplier credit note not found")

    settled_before = money(
        Decimal(db.scalar(
            select(func.coalesce(func.sum(SupplierCreditSettlement.amount), 0))
            .where(SupplierCreditSettlement.supplier_return_id == document.id)
        ) or 0)
    )
    total_credit = money(Decimal(document.total_credit))
    outstanding_before = money(total_credit - settled_before)
    amount = money(payload.amount)
    if amount <= 0:
        raise HTTPException(422, "Settlement amount must be at least 0.01 EGP")
    if outstanding_before <= 0:
        raise HTTPException(409, "Supplier credit note has already been fully settled")
    if amount > outstanding_before:
        detail = (
            f"Settlement exceeds the remaining supplier credit of {outstanding_before} EGP."
            if _can_view_finance(db, user)
            else "Settlement exceeds the outstanding supplier credit."
        )
        raise HTTPException(409, detail)

    received_at = payload.received_at or utcnow()
    settlement = SupplierCreditSettlement(
        supplier_return_id=document.id,
        amount=amount,
        method=payload.method,
        reference=payload.reference,
        received_at=received_at,
        created_by=user.id,
    )
    db.add(settlement)
    db.flush()

    settled_after = money(settled_before + amount)
    outstanding_after = money(total_credit - settled_after)
    previous_status = document.status
    document.status = "settled" if outstanding_after == 0 else "partially_settled"

    cashbook_entry = _create_cashbook_entry(
        db,
        direction="income",
        source_type="supplier_credit_settlement",
        source_id=settlement.id,
        category="supplier_refund",
        description=f"Supplier refund {document.return_code} from {document.supplier}",
        amount=amount,
        method=payload.method,
        reference=payload.reference or document.credit_note_number,
        occurred_at=received_at,
        created_by=user.id,
    )
    log_event(
        db, request, user, "SUPPLIER_CREDIT_SETTLEMENT", "cashbook", cashbook_entry.id,
        old_value={
            "status": previous_status,
            "settled_amount": str(settled_before),
            "outstanding_credit": str(outstanding_before),
        },
        new_value={
            "status": document.status,
            "settlement_id": settlement.id,
            "cashbook_entry_code": cashbook_entry.entry_code,
            "amount_received": str(amount),
            "settled_amount": str(settled_after),
            "outstanding_credit": str(outstanding_after),
            "method": payload.method,
            "reference": payload.reference,
        },
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Supplier credit settlement conflicted with another financial entry") from exc

    response = {
        "id": settlement.id,
        "supplier_return_id": document.id,
        "return_code": document.return_code,
        "status": document.status,
        "received_at": settlement.received_at,
    }
    if _can_view_finance(db, user):
        response.update({
            "amount_received": str(amount),
            "settled_amount": str(settled_after),
            "outstanding_credit": str(outstanding_after),
            "currency": CURRENCY,
            "method": settlement.method,
            "reference": settlement.reference,
            "cashbook_entry_code": cashbook_entry.entry_code,
        })
    return response


@app.get("/api/inventory/supplier-returns/{return_id}/settlements")
def list_supplier_credit_settlements(
    return_id: int,
    request: Request,
    user: User = Depends(require_permission("finance.view")),
    db: Session = Depends(get_db),
):
    document = db.get(SupplierReturn, return_id)
    if not document:
        raise HTTPException(404, "Supplier credit note not found")
    rows = db.execute(
        select(SupplierCreditSettlement, User.full_name)
        .join(User, User.id == SupplierCreditSettlement.created_by)
        .where(SupplierCreditSettlement.supplier_return_id == return_id)
        .order_by(SupplierCreditSettlement.received_at.desc(), SupplierCreditSettlement.id.desc())
    ).all()
    log_event(db, request, user, "VIEW_SUPPLIER_CREDIT_SETTLEMENTS", "supplier_return", return_id)
    db.commit()
    return [
        {
            "id": row.id,
            "amount": str(row.amount),
            "method": row.method,
            "reference": row.reference,
            "received_at": row.received_at,
            "created_by_name": actor_name,
        }
        for row, actor_name in rows
    ]


@app.put("/api/owners/{owner_id}")
def update_owner(owner_id: int, payload: OwnerCreate, request: Request, user: User = Depends(require_permission("owners.edit")), db: Session = Depends(get_db)):
    owner = db.get(Owner, owner_id)
    if not owner or owner.archived:
        raise HTTPException(404, "Owner not found")
    if not user.is_admin and not _has_permission(db, user.id, "owners.view"):
        raise HTTPException(403, "Owner record view permission is required")
    for key, value in payload.model_dump().items():
        old_value = getattr(owner, key)
        if old_value != value:
            setattr(owner, key, value)
            log_event(db, request, user, "UPDATE", "owner", owner.id,
                      field_name=key, old_value=old_value, new_value=value)
    db.commit()
    return OwnerOut.model_validate(owner)


@app.post("/api/owners/{owner_id}/archive")
def archive_owner(owner_id: int, request: Request, user: User = Depends(require_permission("owners.delete")), db: Session = Depends(get_db)):
    owner = db.get(Owner, owner_id)
    if not owner:
        raise HTTPException(404, "Owner not found")
    if not user.is_admin and not _has_permission(db, user.id, "owners.view"):
        raise HTTPException(403, "Owner record view permission is required")
    owner.archived = True
    for pet in owner.pets:
        pet.archived = True
    log_event(db, request, user, "ARCHIVE", "owner", owner.id, old_value=False, new_value=True)
    db.commit()
    return {"ok": True}


@app.put("/api/pets/{pet_id}")
def update_pet(pet_id: int, payload: PetCreate, request: Request, user: User = Depends(require_permission("pets.edit")), db: Session = Depends(get_db)):
    pet = ensure_parent_pet_view(db, user, pet_id)
    for key, value in payload.model_dump().items():
        old_value = getattr(pet, key)
        if old_value != value:
            setattr(pet, key, value)
            log_event(db, request, user, "UPDATE", "pet", pet.id,
                      field_name=key, old_value=old_value, new_value=value)
    db.commit()
    # pets.edit does not imply permission to read the private medical history.
    return PetOut.model_validate(pet).model_dump(exclude={"medical_history"})


@app.post("/api/pets/{pet_id}/archive")
def archive_pet(pet_id: int, request: Request, user: User = Depends(require_permission("pets.delete")), db: Session = Depends(get_db)):
    pet = ensure_parent_pet_view(db, user, pet_id)
    pet.archived = True
    log_event(db, request, user, "ARCHIVE", "pet", pet.id, old_value=False, new_value=True)
    db.commit()
    return {"ok": True}


@app.post("/api/visits/{visit_id}/diagnostic-tests")
def add_diagnostic_test(visit_id: int, payload: DiagnosticTestIn, request: Request, user: User = Depends(require_permission("diagnostics.create")), db: Session = Depends(get_db)):
    ensure_visit_scope(db, user, visit_id)
    data = payload.model_dump(exclude_none=True)
    row = DiagnosticTest(visit_id=visit_id, **data)
    db.add(row)
    db.flush()
    log_event(db, request, user, "CREATE", "diagnostic_test", row.id, new_value=data)
    db.commit()
    return {"id": row.id, **data}


@app.post("/api/visits/{visit_id}/procedures")
def add_procedure(visit_id: int, payload: ProcedureIn, request: Request, user: User = Depends(require_permission("procedures.create")), db: Session = Depends(get_db)):
    ensure_visit_scope(db, user, visit_id)
    data = payload.model_dump(exclude_none=True)
    row = ProcedureRecord(visit_id=visit_id, **data)
    db.add(row)
    db.flush()
    log_event(db, request, user, "CREATE", "procedure", row.id, new_value=data)
    db.commit()
    return {"id": row.id, **data}


@app.get("/api/visits/{visit_id}/anesthesia", response_model=list[AnesthesiaRecordOut])
def list_anesthesia_records(visit_id: int, request: Request, user: User = Depends(require_permission("anesthesia.view")), db: Session = Depends(get_db)):
    visit = ensure_visit_scope(db, user, visit_id)
    records = db.scalars(select(AnesthesiaRecord).where(AnesthesiaRecord.visit_id == visit.id).order_by(AnesthesiaRecord.created_at.desc())).all()
    output = []
    for record in records:
        payload = AnesthesiaRecordOut.model_validate(record)
        payload.observations = db.scalars(select(AnesthesiaObservation).where(AnesthesiaObservation.anesthesia_record_id == record.id).order_by(AnesthesiaObservation.recorded_at.asc())).all()
        output.append(payload)
    log_event(db, request, user, "VIEW_ANESTHESIA", "visit", visit.id)
    db.commit()
    return output


@app.post("/api/visits/{visit_id}/anesthesia", response_model=AnesthesiaRecordOut)
def create_anesthesia_record(visit_id: int, payload: AnesthesiaRecordCreateIn, request: Request, user: User = Depends(require_permission("anesthesia.create")), db: Session = Depends(get_db)):
    visit = ensure_visit_scope(db, user, visit_id)
    if payload.procedure_id is not None:
        procedure = db.get(ProcedureRecord, payload.procedure_id)
        if not procedure or procedure.visit_id != visit.id:
            raise HTTPException(422, "The selected procedure does not belong to this visit")
    record_data = payload.model_dump(exclude={"initial_observation"})
    row = AnesthesiaRecord(visit_id=visit.id, created_by=user.id, **record_data)
    db.add(row)
    try:
        db.flush()
        log_event(db, request, user, "CREATE", "anesthesia_record", row.id, new_value=payload.model_dump(mode="json", exclude={"initial_observation"}))
        if payload.initial_observation is not None:
            observation_data = payload.initial_observation.model_dump(exclude_unset=True)
            observation = AnesthesiaObservation(anesthesia_record_id=row.id, recorded_by=user.id, **observation_data)
            db.add(observation)
            db.flush()
            log_event(db, request, user, "CREATE", "anesthesia_observation", observation.id,
                      new_value=payload.initial_observation.model_dump(mode="json", exclude_unset=True))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An anesthesia record may already exist for this procedure")
    db.refresh(row)
    result = AnesthesiaRecordOut.model_validate(row)
    result.observations = db.scalars(select(AnesthesiaObservation).where(AnesthesiaObservation.anesthesia_record_id == row.id).order_by(AnesthesiaObservation.recorded_at.asc())).all()
    return result


@app.post("/api/anesthesia/{record_id}/observations")
def add_anesthesia_observation(record_id: int, payload: AnesthesiaObservationIn, request: Request, user: User = Depends(require_permission("anesthesia.create")), db: Session = Depends(get_db)):
    record = db.get(AnesthesiaRecord, record_id)
    if not record:
        raise HTTPException(404, "Anesthesia record not found")
    ensure_visit_scope(db, user, record.visit_id)
    row = AnesthesiaObservation(anesthesia_record_id=record.id, recorded_by=user.id, **payload.model_dump())
    db.add(row)
    db.flush()
    log_event(db, request, user, "CREATE", "anesthesia_observation", row.id, new_value=payload.model_dump(mode="json"))
    db.commit()
    db.refresh(row)
    return {"id": row.id, "anesthesia_record_id": row.anesthesia_record_id, "recorded_at": row.recorded_at}


@app.put("/api/anesthesia/{record_id}")
def update_anesthesia_record(record_id: int, payload: AnesthesiaRecordIn, request: Request, user: User = Depends(require_permission("anesthesia.edit")), db: Session = Depends(get_db)):
    row = db.get(AnesthesiaRecord, record_id)
    if not row:
        raise HTTPException(404, "Anesthesia record not found")
    ensure_visit_scope(db, user, row.visit_id)
    if payload.procedure_id is not None:
        procedure = db.get(ProcedureRecord, payload.procedure_id)
        if not procedure or procedure.visit_id != row.visit_id:
            raise HTTPException(422, "The selected procedure does not belong to this visit")
    _update_record_fields(db, request, user, row, "anesthesia_record", payload.model_dump(exclude_unset=True))
    return {"ok": True, "anesthesia_record_id": row.id}


@app.delete("/api/anesthesia/{record_id}")
def delete_anesthesia_record(record_id: int, request: Request, user: User = Depends(require_permission("anesthesia.delete")), db: Session = Depends(get_db)):
    row = db.get(AnesthesiaRecord, record_id)
    if not row:
        raise HTTPException(404, "Anesthesia record not found")
    ensure_visit_scope(db, user, row.visit_id)
    observations = db.scalars(select(AnesthesiaObservation).where(AnesthesiaObservation.anesthesia_record_id == row.id)).all()
    snapshot = {column.name: getattr(row, column.name) for column in row.__table__.columns if column.name != "id"}
    log_event(db, request, user, "DELETE", "anesthesia_record", row.id, old_value=snapshot)
    for observation in observations:
        db.delete(observation)
    db.delete(row)
    db.commit()
    return {"ok": True}


@app.put("/api/anesthesia-observations/{observation_id}")
def update_anesthesia_observation(observation_id: int, payload: AnesthesiaObservationIn, request: Request, user: User = Depends(require_permission("anesthesia.edit")), db: Session = Depends(get_db)):
    row = db.get(AnesthesiaObservation, observation_id)
    if not row:
        raise HTTPException(404, "Anesthesia observation not found")
    record = db.get(AnesthesiaRecord, row.anesthesia_record_id)
    if not record:
        raise HTTPException(404, "Parent anesthesia record not found")
    ensure_visit_scope(db, user, record.visit_id)
    _update_record_fields(db, request, user, row, "anesthesia_observation", payload.model_dump(exclude_unset=True))
    return {"ok": True, "observation_id": row.id}


@app.delete("/api/anesthesia-observations/{observation_id}")
def delete_anesthesia_observation(observation_id: int, request: Request, user: User = Depends(require_permission("anesthesia.delete")), db: Session = Depends(get_db)):
    row = db.get(AnesthesiaObservation, observation_id)
    if not row:
        raise HTTPException(404, "Anesthesia observation not found")
    record = db.get(AnesthesiaRecord, row.anesthesia_record_id)
    if not record:
        raise HTTPException(404, "Parent anesthesia record not found")
    ensure_visit_scope(db, user, record.visit_id)
    _delete_record(db, request, user, row, "anesthesia_observation")
    return {"ok": True}


@app.post("/api/pets/{pet_id}/hospitalizations")
def admit_pet(pet_id: int, payload: HospitalizationIn, request: Request, user: User = Depends(require_permission("hospitalization.create")), db: Session = Depends(get_db)):
    pet = ensure_parent_pet_view(db, user, pet_id)
    data = payload.model_dump(exclude_none=True)
    row = Hospitalization(pet_id=pet.id, created_by=user.id, **data)
    db.add(row)
    db.flush()
    log_event(db, request, user, "ADMIT", "hospitalization", row.id, new_value=data)
    db.commit()
    return {"id": row.id, "pet_id": pet.id, "status": row.status}


@app.post("/api/hospitalizations/{hospitalization_id}/discharge")
def discharge_pet(hospitalization_id: int, payload: DischargeIn, request: Request, user: User = Depends(require_permission("hospitalization.edit")), db: Session = Depends(get_db)):
    row = db.get(Hospitalization, hospitalization_id)
    if not row or row.status != "admitted":
        raise HTTPException(404, "Active hospitalization not found")
    ensure_parent_pet_view(db, user, row.pet_id)
    row.status = "discharged"
    row.discharged_at = utcnow()
    row.discharge_notes = (payload.discharge_notes or "")[:10000]
    log_event(db, request, user, "DISCHARGE", "hospitalization", row.id, old_value="admitted", new_value="discharged")
    db.commit()
    return {"ok": True, "status": row.status, "discharged_at": row.discharged_at}


def _lock_file_storage_for_backup(db: Session) -> None:
    """Coordinate DB row changes with the exclusive PostgreSQL backup lock."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(sql_text("SELECT pg_advisory_xact_lock_shared(812734893)"))


def _coordinate_file_mutation(function):
    """Keep a session-level shared advisory lock for the entire file lifecycle."""
    if asyncio.iscoroutinefunction(function):
        @wraps(function)
        async def async_wrapper(*args, **kwargs):
            if DATABASE_URL.startswith("sqlite"):
                # Acquire the process-wide lock off the event loop, then hold it
                # across awaits so concurrent uploads cannot race a SQLite backup.
                await asyncio.to_thread(acquire_sqlite_write_lock)
                try:
                    return await function(*args, **kwargs)
                finally:
                    release_sqlite_write_lock()
            with coordinated_file_mutation_lock(DATABASE_URL):
                return await function(*args, **kwargs)
        return async_wrapper

    @wraps(function)
    def sync_wrapper(*args, **kwargs):
        with coordinated_file_mutation_lock(DATABASE_URL):
            return function(*args, **kwargs)
    return sync_wrapper


PROFILE_IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
MAX_PROFILE_IMAGE_SIZE = 5 * 1024 * 1024


def _validate_profile_image(file: UploadFile, content: bytes) -> tuple[str, str, bytes]:
    suffix = Path(file.filename or "").suffix.lower()
    expected_type = PROFILE_IMAGE_TYPES.get(suffix)
    if expected_type is None:
        raise HTTPException(415, "Profile image must be JPG, PNG or WebP")
    if not content or len(content) > MAX_PROFILE_IMAGE_SIZE:
        raise HTTPException(413, "Profile image is empty or exceeds 5 MB")
    if file.content_type and file.content_type not in {expected_type, "application/octet-stream"}:
        raise HTTPException(415, "Image content type does not match extension")
    try:
        from PIL import Image, ImageOps
        with Image.open(BytesIO(content)) as probe:
            detected = probe.format
            width, height = probe.size
            if width < 1 or height < 1 or width * height > 30_000_000:
                raise HTTPException(413, "Image dimensions are too large")
            probe.verify()
        expected_format = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}[suffix]
        if detected != expected_format:
            raise HTTPException(415, "Image bytes do not match the selected format")
        with Image.open(BytesIO(content)) as source:
            image = ImageOps.exif_transpose(source)
            if expected_format == "JPEG":
                image = image.convert("RGB")
            elif expected_format == "PNG" and image.mode not in {"RGB", "RGBA", "L", "LA"}:
                image = image.convert("RGBA")
            output = BytesIO()
            if expected_format == "JPEG":
                image.save(output, format="JPEG", quality=88, optimize=True)
            elif expected_format == "WEBP":
                image.save(output, format="WEBP", quality=88, method=4)
            else:
                image.save(output, format="PNG", optimize=True)
            clean = output.getvalue()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(415, "Image could not be decoded safely") from exc
    if not clean or len(clean) > MAX_PROFILE_IMAGE_SIZE:
        raise HTTPException(413, "Processed image exceeds 5 MB")
    return suffix, expected_type, clean

@_coordinate_file_mutation
async def _store_profile_photo(
    *, file: UploadFile, owner_id: int | None, pet_id: int | None,
    request: Request, user: User, db: Session,
) -> dict:
    content = await file.read(MAX_PROFILE_IMAGE_SIZE + 1)
    suffix, content_type, content = _validate_profile_image(file, content)
    _lock_file_storage_for_backup(db)
    upload_dir = DATA_DIR / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored = f"profile-{uuid.uuid4().hex}{suffix}"
    destination = upload_dir / stored
    destination.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    query = select(ProfilePhoto).where(ProfilePhoto.owner_id == owner_id) if owner_id is not None else select(ProfilePhoto).where(ProfilePhoto.pet_id == pet_id)
    existing = db.scalar(query.with_for_update())
    old_stored = existing.stored_name if existing else None
    try:
        if existing:
            old_value = {"sha256": existing.sha256, "size_bytes": existing.size_bytes}
            existing.stored_name = stored
            existing.content_type = content_type
            existing.size_bytes = len(content)
            existing.sha256 = digest
            existing.uploaded_by = user.id
            existing.uploaded_at = utcnow()
            photo = existing
            action = "UPDATE_PROFILE_PHOTO"
        else:
            photo = ProfilePhoto(owner_id=owner_id, pet_id=pet_id, stored_name=stored, content_type=content_type, size_bytes=len(content), sha256=digest, uploaded_by=user.id)
            db.add(photo)
            db.flush()
            old_value = None
            action = "UPLOAD_PROFILE_PHOTO"
        log_event(db, request, user, action, "profile_photo", photo.id, old_value=old_value, new_value={"sha256": digest, "size_bytes": len(content), "content_type": content_type})
        db.commit()
    except Exception:
        db.rollback()
        destination.unlink(missing_ok=True)
        raise
    if old_stored and old_stored != stored:
        old_path = upload_dir / old_stored
        if old_path.parent.resolve() == upload_dir.resolve():
            old_path.unlink(missing_ok=True)
    return {"id": photo.id, "sha256": digest, "size_bytes": len(content), "content_type": content_type}


@_coordinate_file_mutation
async def _store_user_profile_photo(*, user_id: int, file: UploadFile, request: Request, actor: User, db: Session) -> dict:
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if not actor.is_admin:
        request.state.denied_permission = "users.manage"
        raise HTTPException(403, "Only an administrator can manage staff profile photos")
    content = await file.read(MAX_PROFILE_IMAGE_SIZE + 1)
    suffix, content_type, clean = _validate_profile_image(file, content)
    _lock_file_storage_for_backup(db)
    upload_dir = DATA_DIR / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored = f"user-profile-{uuid.uuid4().hex}{suffix}"
    destination = upload_dir / stored
    destination.write_bytes(clean)
    digest = hashlib.sha256(clean).hexdigest()
    existing = db.scalar(select(UserProfilePhoto).where(UserProfilePhoto.user_id == target.id).with_for_update())
    old_stored = existing.stored_name if existing else None
    try:
        if existing:
            old_value = {"sha256": existing.sha256, "size_bytes": existing.size_bytes}
            existing.stored_name = stored
            existing.content_type = content_type
            existing.size_bytes = len(clean)
            existing.sha256 = digest
            existing.uploaded_at = utcnow()
            existing.uploaded_by = actor.id
            photo = existing
            action = "UPDATE_USER_PROFILE_PHOTO"
        else:
            old_value = None
            photo = UserProfilePhoto(user_id=target.id, stored_name=stored, content_type=content_type,
                                     size_bytes=len(clean), sha256=digest, uploaded_by=actor.id)
            db.add(photo)
            db.flush()
            action = "UPLOAD_USER_PROFILE_PHOTO"
        log_event(db, request, actor, action, "user_profile_photo", target.id, old_value=old_value,
                  new_value={"sha256": digest, "size_bytes": len(clean), "content_type": content_type})
        db.commit()
    except Exception:
        db.rollback()
        destination.unlink(missing_ok=True)
        raise
    if old_stored and old_stored != stored:
        old_path = upload_dir / old_stored
        if old_path.parent.resolve() == upload_dir.resolve():
            old_path.unlink(missing_ok=True)
    return {"id": photo.id, "user_id": target.id, "sha256": digest, "size_bytes": len(clean), "content_type": content_type}


@app.post("/api/users/{user_id}/photo")
async def upload_user_photo(user_id: int, request: Request, file: UploadFile = File(...),
    user: User = Depends(require_permission("users.manage")), db: Session = Depends(get_db)):
    return await _store_user_profile_photo(user_id=user_id, file=file, request=request, actor=user, db=db)


@app.get("/api/users/{user_id}/photo")
def download_user_photo(user_id: int, request: Request, user: User = Depends(require_permission("users.view")), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    photo = db.scalar(select(UserProfilePhoto).where(UserProfilePhoto.user_id == target.id))
    if not photo:
        raise HTTPException(404, "User photo not found")
    path = DATA_DIR / "uploads" / photo.stored_name
    if not path.is_file() or path.parent.resolve() != (DATA_DIR / "uploads").resolve():
        raise HTTPException(404, "User profile image file missing")
    log_event(db, request, user, "VIEW_USER_PROFILE_PHOTO", "user", target.id)
    db.commit()
    return FileResponse(path, media_type=photo.content_type, filename=f"user-{target.id}-photo{path.suffix}")


@app.delete("/api/users/{user_id}/photo")
@_coordinate_file_mutation
def delete_user_photo(user_id: int, request: Request, user: User = Depends(require_permission("users.manage")), db: Session = Depends(get_db)):
    if not user.is_admin:
        request.state.denied_permission = "users.manage"
        raise HTTPException(403, "Only an administrator can manage staff profile photos")
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    photo = db.scalar(select(UserProfilePhoto).where(UserProfilePhoto.user_id == target.id).with_for_update())
    if not photo:
        raise HTTPException(404, "User photo not found")
    stored = photo.stored_name
    _lock_file_storage_for_backup(db)
    log_event(db, request, user, "DELETE_USER_PROFILE_PHOTO", "user", target.id,
              old_value={"sha256": photo.sha256, "size_bytes": photo.size_bytes})
    db.delete(photo)
    db.commit()
    photo_path = DATA_DIR / "uploads" / stored
    if photo_path.parent.resolve() == (DATA_DIR / "uploads").resolve():
        photo_path.unlink(missing_ok=True)
    return {"ok": True}


@app.post("/api/owners/{owner_id}/photo")
async def upload_owner_photo(owner_id: int, request: Request, file: UploadFile = File(...),
    user: User = Depends(require_permission("attachments.create")), db: Session = Depends(get_db)):
    owner = db.get(Owner, owner_id)
    if not owner or owner.archived:
        raise HTTPException(404, "Owner not found")
    if not user.is_admin and not _has_permission(db, user.id, "owners.edit"):
        request.state.denied_permission = "owners.edit"
        raise HTTPException(403, "Owner edit permission is required")
    return await _store_profile_photo(file=file, owner_id=owner.id, pet_id=None, request=request, user=user, db=db)


@app.get("/api/owners/{owner_id}/photo")
def download_owner_photo(owner_id: int, request: Request, user: User = Depends(require_permission("owners.view")), db: Session = Depends(get_db)):
    owner = db.get(Owner, owner_id)
    if not owner or owner.archived:
        raise HTTPException(404, "Owner not found")
    if not user.is_admin and not _has_permission(db, user.id, "attachments.view"):
        request.state.denied_permission = "attachments.view"
        raise HTTPException(403, "Attachment view permission is required")
    photo = db.scalar(select(ProfilePhoto).where(ProfilePhoto.owner_id == owner.id))
    if not photo:
        raise HTTPException(404, "Owner photo not found")
    path = DATA_DIR / "uploads" / photo.stored_name
    if not path.is_file() or path.parent.resolve() != (DATA_DIR / "uploads").resolve():
        raise HTTPException(404, "Profile image file missing")
    log_event(db, request, user, "VIEW_PROFILE_PHOTO", "owner", owner.id)
    db.commit()
    return FileResponse(path, media_type=photo.content_type, filename=f"owner-{owner.id}-photo{path.suffix}")


@app.post("/api/pets/{pet_id}/photo")
async def upload_pet_photo(pet_id: int, request: Request, file: UploadFile = File(...),
    user: User = Depends(require_permission("attachments.create")), db: Session = Depends(get_db)):
    pet = ensure_parent_pet_view(db, user, pet_id)
    if not user.is_admin and not _has_permission(db, user.id, "pets.edit"):
        request.state.denied_permission = "pets.edit"
        raise HTTPException(403, "Pet edit permission is required")
    return await _store_profile_photo(file=file, owner_id=None, pet_id=pet.id, request=request, user=user, db=db)


@app.get("/api/pets/{pet_id}/photo")
def download_pet_photo(pet_id: int, request: Request, user: User = Depends(require_permission("pets.view")), db: Session = Depends(get_db)):
    pet = ensure_parent_pet_view(db, user, pet_id)
    if not user.is_admin and not _has_permission(db, user.id, "attachments.view"):
        request.state.denied_permission = "attachments.view"
        raise HTTPException(403, "Attachment view permission is required")
    photo = db.scalar(select(ProfilePhoto).where(ProfilePhoto.pet_id == pet.id))
    if not photo:
        raise HTTPException(404, "Pet photo not found")
    path = DATA_DIR / "uploads" / photo.stored_name
    if not path.is_file() or path.parent.resolve() != (DATA_DIR / "uploads").resolve():
        raise HTTPException(404, "Profile image file missing")
    log_event(db, request, user, "VIEW_PROFILE_PHOTO", "pet", pet.id)
    db.commit()
    return FileResponse(path, media_type=photo.content_type, filename=f"pet-{pet.id}-photo{path.suffix}")


ALLOWED_ATTACHMENT_TYPES = {
    ".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".png": "image/png", ".webp": "image/webp", ".txt": "text/plain", ".csv": "text/csv",
}
MAX_ATTACHMENT_SIZE = 25 * 1024 * 1024


@_coordinate_file_mutation
def _delete_entity_profile_photo(*, photo: ProfilePhoto, entity_type: str, entity_id: int,
                                  request: Request, user: User, db: Session) -> dict:
    stored = photo.stored_name
    _lock_file_storage_for_backup(db)
    log_event(db, request, user, "DELETE_PROFILE_PHOTO", entity_type, entity_id,
              old_value={"sha256": photo.sha256, "size_bytes": photo.size_bytes})
    db.delete(photo)
    db.commit()
    path = DATA_DIR / "uploads" / stored
    if path.parent.resolve() == (DATA_DIR / "uploads").resolve():
        path.unlink(missing_ok=True)
    return {"ok": True}


@app.delete("/api/owners/{owner_id}/photo")
def delete_owner_photo(owner_id: int, request: Request,
    user: User = Depends(require_permission("attachments.delete")), db: Session = Depends(get_db)):
    owner = db.get(Owner, owner_id)
    if not owner or owner.archived:
        raise HTTPException(404, "Owner not found")
    if not user.is_admin and not _has_permission(db, user.id, "owners.edit"):
        request.state.denied_permission = "owners.edit"
        raise HTTPException(403, "Owner edit permission is required")
    photo = db.scalar(select(ProfilePhoto).where(ProfilePhoto.owner_id == owner.id).with_for_update())
    if not photo:
        raise HTTPException(404, "Owner photo not found")
    return _delete_entity_profile_photo(photo=photo, entity_type="owner", entity_id=owner.id,
                                        request=request, user=user, db=db)


@app.delete("/api/pets/{pet_id}/photo")
def delete_pet_photo(pet_id: int, request: Request,
    user: User = Depends(require_permission("attachments.delete")), db: Session = Depends(get_db)):
    pet = ensure_parent_pet_view(db, user, pet_id)
    if not user.is_admin and not _has_permission(db, user.id, "pets.edit"):
        request.state.denied_permission = "pets.edit"
        raise HTTPException(403, "Pet edit permission is required")
    photo = db.scalar(select(ProfilePhoto).where(ProfilePhoto.pet_id == pet.id).with_for_update())
    if not photo:
        raise HTTPException(404, "Pet photo not found")
    return _delete_entity_profile_photo(photo=photo, entity_type="pet", entity_id=pet.id,
                                        request=request, user=user, db=db)


@app.post("/api/pets/{pet_id}/attachments")
@_coordinate_file_mutation
async def upload_attachment(
    pet_id: int, request: Request, file: UploadFile = File(...), visit_id: int | None = None,
    user: User = Depends(require_permission("attachments.create")), db: Session = Depends(get_db),
):
    pet = ensure_parent_pet_view(db, user, pet_id)
    if visit_id is not None:
        visit = db.get(Visit, visit_id)
        if not visit or visit.pet_id != pet.id:
            raise HTTPException(422, "Attachment visit does not belong to this pet")
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_ATTACHMENT_TYPES:
        raise HTTPException(415, "File type not allowed")
    _lock_file_storage_for_backup(db)
    content = await file.read(MAX_ATTACHMENT_SIZE + 1)
    if not content or len(content) > MAX_ATTACHMENT_SIZE:
        raise HTTPException(413, "File is empty or exceeds 25 MB")
    expected_type = ALLOWED_ATTACHMENT_TYPES[suffix]
    if file.content_type and file.content_type not in {expected_type, "application/octet-stream"}:
        raise HTTPException(415, "File content type does not match extension")
    # Minimal signature checks for formats with stable magic bytes.
    signatures = {".pdf": b"%PDF-", ".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff", ".webp": b"RIFF"}
    if suffix in signatures and not content.startswith(signatures[suffix]):
        raise HTTPException(415, "File signature is invalid")
    upload_dir = DATA_DIR / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored = f"{uuid.uuid4().hex}{suffix}"
    destination = upload_dir / stored
    destination.write_bytes(content)
    try:
        row = Attachment(
            pet_id=pet.id, visit_id=visit_id, original_name=Path(file.filename or "attachment").name[:255],
            stored_name=stored, content_type=expected_type, size_bytes=len(content),
            sha256=hashlib.sha256(content).hexdigest(), uploaded_by=user.id,
        )
        db.add(row)
        db.flush()
        log_event(db, request, user, "ATTACH", "attachment", row.id,
                  new_value={"name": row.original_name, "size": row.size_bytes, "sha256": row.sha256})
        db.commit()
    except Exception:
        db.rollback()
        destination.unlink(missing_ok=True)
        raise
    return {"id": row.id, "original_name": row.original_name, "size_bytes": row.size_bytes, "sha256": row.sha256}


@app.delete("/api/attachments/{attachment_id}")
@_coordinate_file_mutation
def delete_attachment(attachment_id: int, request: Request, user: User = Depends(require_permission("attachments.delete")), db: Session = Depends(get_db)):
    row = db.get(Attachment, attachment_id)
    if not row:
        raise HTTPException(404, "Attachment not found")
    ensure_parent_pet_view(db, user, row.pet_id)
    stored = row.stored_name
    _lock_file_storage_for_backup(db)
    old_value = {"original_name": row.original_name, "content_type": row.content_type,
                 "size_bytes": row.size_bytes, "sha256": row.sha256}
    log_event(db, request, user, "DELETE_ATTACHMENT", "attachment", row.id, old_value=old_value)
    db.delete(row)
    db.commit()
    file_path = DATA_DIR / "uploads" / stored
    if file_path.parent.resolve() == (DATA_DIR / "uploads").resolve():
        file_path.unlink(missing_ok=True)
    return {"ok": True}


@app.get("/api/attachments/{attachment_id}/download")
def download_attachment(attachment_id: int, request: Request, user: User = Depends(require_permission("attachments.view")), db: Session = Depends(get_db)):
    row = db.get(Attachment, attachment_id)
    if not row:
        raise HTTPException(404, "Attachment not found")
    pet = ensure_parent_pet_view(db, user, row.pet_id)
    path = DATA_DIR / "uploads" / row.stored_name
    if not path.is_file() or path.parent.resolve() != (DATA_DIR / "uploads").resolve():
        raise HTTPException(404, "Attachment file missing")
    log_event(db, request, user, "DOWNLOAD", "attachment", row.id)
    db.commit()
    return FileResponse(path, media_type=row.content_type, filename=row.original_name)



def _update_record_fields(db: Session, request: Request, user: User, row, entity_type: str, changes: dict) -> None:
    for field_name, new_value in changes.items():
        old_value = getattr(row, field_name)
        if old_value != new_value:
            log_event(db, request, user, "UPDATE", entity_type, row.id, field_name, old_value, new_value)
            setattr(row, field_name, new_value)
    db.commit()


def _delete_record(db: Session, request: Request, user: User, row, entity_type: str) -> None:
    snapshot = {column.name: getattr(row, column.name) for column in row.__table__.columns if column.name != "id"}
    log_event(db, request, user, "DELETE", entity_type, row.id, old_value=snapshot)
    db.delete(row)
    db.commit()


@app.put("/api/visits/{visit_id}")
def update_visit(visit_id: int, payload: VisitCreate, request: Request, user: User = Depends(require_permission("visits.edit")), db: Session = Depends(get_db)):
    row = ensure_visit_scope(db, user, visit_id)
    _update_record_fields(db, request, user, row, "visit", payload.model_dump(exclude_unset=True))
    return {"ok": True, "visit_id": row.id}


@app.delete("/api/visits/{visit_id}")
def delete_visit(visit_id: int, request: Request, user: User = Depends(require_permission("visits.delete")), db: Session = Depends(get_db)):
    row = ensure_visit_scope(db, user, visit_id)
    # Lock the parent before checking child rows. PostgreSQL FK checks for
    # concurrent child inserts take a conflicting key-share lock.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(select(Visit.id).where(Visit.id == row.id).with_for_update()).scalar_one()
    linked = sum([
        db.scalar(select(func.count()).select_from(VitalSign).where(VitalSign.visit_id == row.id)) or 0,
        db.scalar(select(func.count()).select_from(Diagnosis).where(Diagnosis.visit_id == row.id)) or 0,
        db.scalar(select(func.count()).select_from(Prescription).where(Prescription.visit_id == row.id)) or 0,
        db.scalar(select(func.count()).select_from(DiagnosticTest).where(DiagnosticTest.visit_id == row.id)) or 0,
        db.scalar(select(func.count()).select_from(ProcedureRecord).where(ProcedureRecord.visit_id == row.id)) or 0,
        db.scalar(select(func.count()).select_from(Vaccination).where(Vaccination.visit_id == row.id)) or 0,
        db.scalar(select(func.count()).select_from(FollowUp).where(FollowUp.visit_id == row.id)) or 0,
        db.scalar(select(func.count()).select_from(Attachment).where(Attachment.visit_id == row.id)) or 0,
    ])
    if linked:
        raise HTTPException(409, "This visit has linked clinical records or attachments. Remove them through their own workflows first; the visit has been preserved.")
    invoice_count = db.scalar(
        select(func.count()).select_from(Invoice).where(Invoice.visit_id == row.id)
    ) or 0
    if invoice_count:
        raise HTTPException(409, "This visit has linked financial invoices and cannot be deleted. Archive the patient record instead.")
    anesthesia_count = db.scalar(
        select(func.count()).select_from(AnesthesiaRecord).where(AnesthesiaRecord.visit_id == row.id)
    ) or 0
    if anesthesia_count:
        raise HTTPException(409, "This visit has anesthesia records. Delete them only through the anesthesia workflow with its required permission; the visit has been preserved.")
    try:
        _delete_record(db, request, user, row, "visit")
    except IntegrityError as exc:
        # Database constraints / the SQLite trigger are the final guard if a
        # linked row appears after the pre-check. Roll back the audit write too.
        db.rollback()
        request.state.audit_event_written = False
        if db.scalar(select(func.count()).select_from(Invoice).where(Invoice.visit_id == visit_id)):
            raise HTTPException(409, "This visit has a linked invoice and cannot be deleted.") from exc
        if db.scalar(select(func.count()).select_from(AnesthesiaRecord).where(AnesthesiaRecord.visit_id == visit_id)):
            raise HTTPException(409, "This visit has anesthesia records and cannot be deleted.") from exc
        raise
    return {"ok": True}

@app.put("/api/vitals/{vital_id}")
def update_vital(vital_id: int, payload: VitalIn, request: Request, user: User = Depends(require_permission("vitals.edit")), db: Session = Depends(get_db)):
    row = db.get(VitalSign, vital_id)
    if not row: raise HTTPException(404, "Vital record not found")
    ensure_visit_scope(db, user, row.visit_id)
    _update_record_fields(db, request, user, row, "vital_sign", payload.model_dump(exclude_unset=True))
    return {"ok": True, "vital_id": row.id}


@app.delete("/api/vitals/{vital_id}")
def delete_vital(vital_id: int, request: Request, user: User = Depends(require_permission("vitals.delete")), db: Session = Depends(get_db)):
    row = db.get(VitalSign, vital_id)
    if not row: raise HTTPException(404, "Vital record not found")
    ensure_visit_scope(db, user, row.visit_id)
    _delete_record(db, request, user, row, "vital_sign")
    return {"ok": True}


@app.put("/api/diagnoses/{diagnosis_id}")
def update_diagnosis(diagnosis_id: int, payload: DiagnosisIn, request: Request, user: User = Depends(require_permission("diagnoses.edit")), db: Session = Depends(get_db)):
    row = db.get(Diagnosis, diagnosis_id)
    if not row: raise HTTPException(404, "Diagnosis not found")
    ensure_visit_scope(db, user, row.visit_id)
    _update_record_fields(db, request, user, row, "diagnosis", payload.model_dump(exclude_unset=True))
    return {"ok": True, "diagnosis_id": row.id}


@app.delete("/api/diagnoses/{diagnosis_id}")
def delete_diagnosis(diagnosis_id: int, request: Request, user: User = Depends(require_permission("diagnoses.delete")), db: Session = Depends(get_db)):
    row = db.get(Diagnosis, diagnosis_id)
    if not row: raise HTTPException(404, "Diagnosis not found")
    ensure_visit_scope(db, user, row.visit_id)
    _delete_record(db, request, user, row, "diagnosis")
    return {"ok": True}


@app.put("/api/prescriptions/{prescription_id}")
def update_prescription(prescription_id: int, payload: PrescriptionIn, request: Request, user: User = Depends(require_permission("prescriptions.edit")), db: Session = Depends(get_db)):
    row = db.get(Prescription, prescription_id)
    if not row: raise HTTPException(404, "Prescription not found")
    ensure_visit_scope(db, user, row.visit_id)
    dispense_record = db.scalar(
        select(InventoryDispense).where(InventoryDispense.prescription_id == row.id)
    )
    changes = payload.model_dump(exclude_unset=True)
    if dispense_record and (
        ("inventory_item_id" in changes and changes["inventory_item_id"] != dispense_record.inventory_item_id)
        or ("dispense_quantity" in changes and changes["dispense_quantity"] != dispense_record.dispensed_quantity)
    ):
        raise HTTPException(409, "A dispensed prescription's stock allocation is immutable; record a documented stock adjustment instead")
    changes.pop("inventory_item_id", None)
    changes.pop("dispense_quantity", None)
    _update_record_fields(db, request, user, row, "prescription", changes)
    return {"ok": True, "prescription_id": row.id}


@app.delete("/api/prescriptions/{prescription_id}")
def delete_prescription(prescription_id: int, request: Request, user: User = Depends(require_permission("prescriptions.delete")), db: Session = Depends(get_db)):
    row = db.get(Prescription, prescription_id)
    if not row: raise HTTPException(404, "Prescription not found")
    ensure_visit_scope(db, user, row.visit_id)
    if db.scalar(select(InventoryDispense.id).where(InventoryDispense.prescription_id == row.id)):
        raise HTTPException(409, "A prescription that dispensed stock cannot be deleted; use a documented inventory adjustment to return stock if appropriate")
    _delete_record(db, request, user, row, "prescription")
    return {"ok": True}


@app.put("/api/diagnostic-tests/{test_id}")
def update_diagnostic_test(test_id: int, payload: DiagnosticTestIn, request: Request, user: User = Depends(require_permission("diagnostics.edit")), db: Session = Depends(get_db)):
    row = db.get(DiagnosticTest, test_id)
    if not row: raise HTTPException(404, "Diagnostic test not found")
    ensure_visit_scope(db, user, row.visit_id)
    _update_record_fields(db, request, user, row, "diagnostic_test", payload.model_dump(exclude_unset=True))
    return {"ok": True, "test_id": row.id}


@app.delete("/api/diagnostic-tests/{test_id}")
def delete_diagnostic_test(test_id: int, request: Request, user: User = Depends(require_permission("diagnostics.delete")), db: Session = Depends(get_db)):
    row = db.get(DiagnosticTest, test_id)
    if not row: raise HTTPException(404, "Diagnostic test not found")
    ensure_visit_scope(db, user, row.visit_id)
    _delete_record(db, request, user, row, "diagnostic_test")
    return {"ok": True}


@app.put("/api/procedures/{procedure_id}")
def update_procedure(procedure_id: int, payload: ProcedureIn, request: Request, user: User = Depends(require_permission("procedures.edit")), db: Session = Depends(get_db)):
    row = db.get(ProcedureRecord, procedure_id)
    if not row: raise HTTPException(404, "Procedure not found")
    ensure_visit_scope(db, user, row.visit_id)
    _update_record_fields(db, request, user, row, "procedure", payload.model_dump(exclude_unset=True))
    return {"ok": True, "procedure_id": row.id}


@app.delete("/api/procedures/{procedure_id}")
def delete_procedure(procedure_id: int, request: Request, user: User = Depends(require_permission("procedures.delete")), db: Session = Depends(get_db)):
    row = db.get(ProcedureRecord, procedure_id)
    if not row: raise HTTPException(404, "Procedure not found")
    ensure_visit_scope(db, user, row.visit_id)
    _delete_record(db, request, user, row, "procedure")
    return {"ok": True}


@app.put("/api/vaccinations/{vaccination_id}")
def update_vaccination(vaccination_id: int, payload: VaccinationIn, request: Request, user: User = Depends(require_permission("vaccinations.edit")), db: Session = Depends(get_db)):
    row = db.get(Vaccination, vaccination_id)
    if not row: raise HTTPException(404, "Vaccination not found")
    ensure_parent_pet_view(db, user, row.pet_id)
    dispense_record = db.scalar(
        select(InventoryDispense).where(InventoryDispense.vaccination_id == row.id)
    )
    changes = payload.model_dump(exclude_unset=True)
    if dispense_record and (
        ("inventory_item_id" in changes and changes["inventory_item_id"] != dispense_record.inventory_item_id)
        or ("dispense_quantity" in changes and changes["dispense_quantity"] != dispense_record.dispensed_quantity)
    ):
        raise HTTPException(409, "A vaccination linked to issued stock cannot change its stock allocation")
    changes.pop("inventory_item_id", None)
    changes.pop("dispense_quantity", None)
    _update_record_fields(db, request, user, row, "vaccination", changes)
    return {"ok": True, "vaccination_id": row.id}


@app.delete("/api/vaccinations/{vaccination_id}")
def delete_vaccination(vaccination_id: int, request: Request, user: User = Depends(require_permission("vaccinations.delete")), db: Session = Depends(get_db)):
    row = db.get(Vaccination, vaccination_id)
    if not row: raise HTTPException(404, "Vaccination not found")
    ensure_parent_pet_view(db, user, row.pet_id)
    if db.scalar(select(InventoryDispense.id).where(InventoryDispense.vaccination_id == row.id)):
        raise HTTPException(409, "A vaccination that dispensed stock cannot be deleted; use a documented inventory adjustment if correction is required")
    _delete_record(db, request, user, row, "vaccination")
    return {"ok": True}


@app.put("/api/followups/{followup_id}")
def update_followup(followup_id: int, payload: FollowUpIn, request: Request, user: User = Depends(require_permission("followups.edit")), db: Session = Depends(get_db)):
    row = db.get(FollowUp, followup_id)
    if not row: raise HTTPException(404, "Follow-up not found")
    ensure_parent_pet_view(db, user, row.pet_id)
    if payload.visit_id:
        visit = db.get(Visit, payload.visit_id)
        if not visit or visit.pet_id != row.pet_id: raise HTTPException(422, "Follow-up visit does not belong to this pet")
    _update_record_fields(db, request, user, row, "followup", payload.model_dump(exclude_unset=True))
    return {"ok": True, "followup_id": row.id}


@app.delete("/api/followups/{followup_id}")
def delete_followup(followup_id: int, request: Request, user: User = Depends(require_permission("followups.delete")), db: Session = Depends(get_db)):
    row = db.get(FollowUp, followup_id)
    if not row: raise HTTPException(404, "Follow-up not found")
    ensure_parent_pet_view(db, user, row.pet_id)
    _delete_record(db, request, user, row, "followup")
    return {"ok": True}


@app.get("/api/pets/{pet_id}/timeline")
def pet_timeline(pet_id: int, request: Request, user: User = Depends(require_permission("pets.view")), db: Session = Depends(get_db)):
    """Return only timeline event families the caller may view.

    A broad pets.view permission must never act as a substitute for the
    independent visits/vaccinations/followups permissions. This is enforced
    in the API because hiding cards in the desktop client is not security.
    """
    pet = ensure_pet_access(db, pet_id)
    can_view = lambda key: user.is_admin or _has_permission(db, user.id, key)
    events = []
    if can_view("visits.view"):
        visits = db.scalars(
            select(Visit).where(Visit.pet_id == pet.id)
            .order_by(Visit.visited_at.desc()).limit(100)
        ).all()
        for visit in visits:
            events.append({"type": "visit", "at": visit.visited_at, "id": visit.id,
                           "title": visit.chief_complaint, "code": visit.visit_code})
    if can_view("vaccinations.view"):
        vaccines = db.scalars(
            select(Vaccination).where(Vaccination.pet_id == pet.id)
            .order_by(Vaccination.administered_at.desc()).limit(100)
        ).all()
        for vaccine in vaccines:
            events.append({"type": "vaccination", "at": vaccine.administered_at,
                           "id": vaccine.id, "title": vaccine.vaccine_name})
    if can_view("followups.view"):
        followups = db.scalars(
            select(FollowUp).where(FollowUp.pet_id == pet.id)
            .order_by(FollowUp.due_at.desc()).limit(100)
        ).all()
        for followup in followups:
            events.append({"type": "followup", "at": followup.due_at,
                           "id": followup.id, "title": followup.description,
                           "status": followup.status})
    events.sort(key=lambda event: event["at"], reverse=True)
    log_event(db, request, user, "VIEW_TIMELINE", "pet", pet.id,
              new_value={"visible_event_types": sorted({event["type"] for event in events})})
    db.commit()
    return events


@app.get("/api/pets/{pet_id}/medical-report")
def pet_medical_report(pet_id: int, request: Request, user: User = Depends(require_permission("reports.view")), db: Session = Depends(get_db)):
    pet = ensure_parent_pet_view(db, user, pet_id)
    owner = pet.owner if (user.is_admin or _has_permission(db, user.id, "owners.view")) else None
    pet_data = PetOut.model_validate(pet).model_dump(exclude={"medical_history"})
    data = {
        "pet": pet_data,
        "owner": OwnerOut.model_validate(owner) if owner else None,
    }
    if user.is_admin or _has_permission(db, user.id, "medical_history.view"):
        data["medical_history"] = pet.medical_history or {}
    if user.is_admin or _has_permission(db, user.id, "visits.view"):
        visits = db.scalars(select(Visit).where(Visit.pet_id == pet.id).order_by(Visit.visited_at.desc())).all()
        visit_records = []
        for visit in visits:
            item = {
                "id": visit.id, "visit_code": visit.visit_code, "visited_at": visit.visited_at,
                "chief_complaint": visit.chief_complaint, "history": visit.history,
                "subjective": visit.subjective, "objective": visit.objective,
                "assessment": visit.assessment, "plan": visit.plan,
                "follow_up_at": visit.follow_up_at,
            }
            if user.is_admin or _has_permission(db, user.id, "vitals.view"):
                item["vitals"] = db.scalars(select(VitalSign).where(VitalSign.visit_id == visit.id)).all()
            if user.is_admin or _has_permission(db, user.id, "diagnoses.view"):
                item["diagnoses"] = db.scalars(select(Diagnosis).where(Diagnosis.visit_id == visit.id)).all()
            if user.is_admin or _has_permission(db, user.id, "prescriptions.view"):
                item["prescriptions"] = db.scalars(select(Prescription).where(Prescription.visit_id == visit.id)).all()
            if user.is_admin or _has_permission(db, user.id, "diagnostics.view"):
                item["diagnostic_tests"] = db.scalars(select(DiagnosticTest).where(DiagnosticTest.visit_id == visit.id)).all()
            if user.is_admin or _has_permission(db, user.id, "procedures.view"):
                item["procedures"] = db.scalars(select(ProcedureRecord).where(ProcedureRecord.visit_id == visit.id)).all()
            if user.is_admin or _has_permission(db, user.id, "anesthesia.view"):
                anesthesia_records = db.scalars(select(AnesthesiaRecord).where(AnesthesiaRecord.visit_id == visit.id)).all()
                item["anesthesia_records"] = []
                for anesthesia_record in anesthesia_records:
                    item["anesthesia_records"].append({
                        "record": AnesthesiaRecordOut.model_validate(anesthesia_record).model_dump(mode="json", exclude={"observations"}),
                        "observations": db.scalars(select(AnesthesiaObservation).where(AnesthesiaObservation.anesthesia_record_id == anesthesia_record.id).order_by(AnesthesiaObservation.recorded_at.asc())).all(),
                    })
            visit_records.append(item)
        data["visits"] = visit_records
    if user.is_admin or _has_permission(db, user.id, "vaccinations.view"):
        data["vaccinations"] = db.scalars(select(Vaccination).where(Vaccination.pet_id == pet.id).order_by(Vaccination.administered_at.desc())).all()
    if user.is_admin or _has_permission(db, user.id, "hospitalization.view"):
        data["hospitalizations"] = db.scalars(select(Hospitalization).where(Hospitalization.pet_id == pet.id).order_by(Hospitalization.admitted_at.desc())).all()
    if user.is_admin or _has_permission(db, user.id, "followups.view"):
        data["followups"] = db.scalars(select(FollowUp).where(FollowUp.pet_id == pet.id).order_by(FollowUp.due_at.desc())).all()
    if user.is_admin or _has_permission(db, user.id, "attachments.view"):
        rows = db.scalars(select(Attachment).where(Attachment.pet_id == pet.id).order_by(Attachment.uploaded_at.desc())).all()
        data["attachments"] = [
            {"id": row.id, "visit_id": row.visit_id, "original_name": row.original_name,
             "content_type": row.content_type, "size_bytes": row.size_bytes,
             "sha256": row.sha256, "uploaded_at": row.uploaded_at}
            for row in rows
        ]
    log_event(db, request, user, "VIEW_MEDICAL_REPORT", "pet", pet.id)
    db.commit()
    return data


@app.post("/api/pets/{pet_id}/print")
def log_pet_print(pet_id: int, request: Request, user: User = Depends(require_permission("reports.print")), db: Session = Depends(get_db)):
    pet = ensure_parent_pet_view(db, user, pet_id)
    log_event(db, request, user, "PRINT", "pet_medical_record", pet.id)
    db.commit()
    return {"ok": True}


@app.get("/api/audit/verify")
def audit_verify(user: User = Depends(require_permission("audit.view")), db: Session = Depends(get_db)):
    ok, first_bad_id = verify_audit_chain(db)
    return {"valid": ok, "first_invalid_event_id": first_bad_id}


_AUDIT_FINANCIAL_KEYS = frozenset({
    "amount", "credit_total", "default_sale_price", "expense_code",
    "expense_id", "cashbook_entry_code", "paid_at", "payment_method",
    "settled_amount", "total_cost", "total_credit", "unit_cost",
    "outstanding_credit",
})
_AUDIT_INVENTORY_ENTITIES = frozenset({
    "inventory_item", "inventory_receipt", "inventory_batch",
    "inventory_adjustment", "stock_movement", "inventory_dispense",
    "supplier_return",
})


def _redact_inventory_audit_value(value):
    # AuditEvent stores stable JSON snapshots as strings so the hash chain is
    # deterministic. Decode those snapshots before filtering sensitive keys.
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return value
        if isinstance(decoded, (dict, list)):
            return json.dumps(
                _redact_inventory_audit_value(decoded),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
        return value
    if isinstance(value, dict):
        return {
            key: _redact_inventory_audit_value(nested)
            for key, nested in value.items()
            if str(key).casefold() not in _AUDIT_FINANCIAL_KEYS
        }
    if isinstance(value, list):
        return [_redact_inventory_audit_value(nested) for nested in value]
    return value


_AUDIT_PATIENT_ENTITY_PERMISSIONS = {
    "visit": "visits.view",
    "vital_sign": "vitals.view",
    "diagnosis": "diagnoses.view",
    "prescription": "prescriptions.view",
    "vaccination": "vaccinations.view",
    "followup": "followups.view",
    "diagnostic_test": "diagnostics.view",
    "procedure": "procedures.view",
    "anesthesia_record": "anesthesia.view",
    "anesthesia_observation": "anesthesia.view",
    "hospitalization": "hospitalization.view",
    "attachment": "attachments.view",
    "pet_medical_record": "reports.view",
}


def _audit_event_visible_to(row: AuditEvent, permissions: set[str]) -> bool:
    """Apply the source module and parent patient permissions to audit diffs.

    Audit access is not a back door around clinical/financial permissions: old/new
    values can contain the exact private field that a caller is otherwise unable
    to read through the normal API.
    """
    patient_permission = _AUDIT_PATIENT_ENTITY_PERMISSIONS.get(row.entity_type)
    if patient_permission is not None:
        # The audit row can outlive the source record.
        return "pets.view" in permissions and patient_permission in permissions
    entity_permission = {
        "owner": "owners.view",
        "pet": "pets.view",
        "profile_photo": "attachments.view",
        "invoice": "finance.view",
        "expense": "expenses.view",
        "inventory_item": "inventory.view",
        "inventory_receipt": "inventory.view",
        "inventory_batch": "inventory.view",
        "inventory_adjustment": "inventory.view",
        "stock_movement": "inventory.view",
        "inventory_dispense": "inventory.view",
        "supplier_return": "inventory.view",
        "backup": "backups.view",
        "cashbook": "finance.view",
        "clinic": "clinic.view",
        "user": "users.view",
        "session": "users.view",
        "user_profile_photo": "users.view",
    }
    if row.entity_type == "clinic":
        return bool({"clinic.view", "clinic.manage"} & permissions)
    needed = entity_permission.get(row.entity_type)
    if needed is None or needed not in permissions:
        return False
    # Clinical module permissions never bypass the parent patient-access gate
    # used by the corresponding APIs (ensure_parent_pet_view/ensure_visit_scope).
    patient_scoped_entities = {
        "pet", "visit", "vital_sign", "diagnosis", "prescription", "vaccination",
        "followup", "diagnostic_test", "procedure", "anesthesia_record",
        "anesthesia_observation", "hospitalization", "attachment", "pet_medical_record",
    }
    if row.entity_type in patient_scoped_entities and "pets.view" not in permissions:
        return False
    if row.entity_type == "visit" and row.action == "VIEW_ANESTHESIA" and "anesthesia.view" not in permissions:
        return False
    if row.entity_type == "pet" and (row.field_name == "medical_history" or row.action == "VIEW_HISTORY"):
        return "medical_history.view" in permissions
    if row.entity_type in {"pet", "owner"} and row.action in {
        "VIEW_PROFILE_PHOTO", "DELETE_PROFILE_PHOTO", "UPLOAD_PROFILE_PHOTO", "UPDATE_PROFILE_PHOTO"
    }:
        return "attachments.view" in permissions
    if row.entity_type == "user" and row.action == "PERMISSIONS_UPDATED":
        return "permissions.view" in permissions
    return True


@app.get("/api/audit/events")
def audit_events(
    limit: int = 100,
    after_id: int | None = None,
    user: User = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    requested = min(max(limit, 1), 500)
    statement = (
        select(AuditEvent, User.username, User.full_name)
        .outerjoin(User, AuditEvent.actor_user_id == User.id)
    )
    if after_id is None:
        statement = statement.order_by(AuditEvent.id.desc()).limit(
            min(max(requested * 10, 500), 5000)
        )
    else:
        statement = statement.where(AuditEvent.id > max(after_id, 0))
        statement = statement.order_by(AuditEvent.id.asc()).limit(
            requested if user.is_admin else min(max(requested * 10, 500), 5000)
        )
    rows = db.execute(statement).all()
    permissions = set()
    if not user.is_admin:
        permissions = set(db.scalars(
            select(UserPermission.permission_key).where(
                UserPermission.user_id == user.id, UserPermission.allowed.is_(True)
            )
        ).all())
        rows = [entry for entry in rows if _audit_event_visible_to(entry[0], permissions)]
    can_view_finance = user.is_admin or "finance.view" in permissions
    rows = rows[:requested]
    result = []
    for entry in rows:
        row, actor_username, actor_full_name = entry
        field_name = row.field_name
        old_value = row.old_value
        new_value = row.new_value
        if not can_view_finance and row.entity_type in _AUDIT_INVENTORY_ENTITIES:
            if field_name and field_name.casefold() in _AUDIT_FINANCIAL_KEYS:
                field_name = None
                old_value = None
                new_value = None
            else:
                old_value = _redact_inventory_audit_value(old_value)
                new_value = _redact_inventory_audit_value(new_value)
        result.append({
            "id": row.id, "actor_user_id": row.actor_user_id,
            "actor_username": actor_username, "actor_name": actor_full_name,
            "action": row.action, "entity_type": row.entity_type,
            "entity_id": row.entity_id, "field_name": field_name,
            "old_value": old_value, "new_value": new_value,
            "device_id": row.device_id, "ip_address": row.ip_address,
            "occurred_at": row.occurred_at, "previous_hash": row.previous_hash if user.is_admin else None,
            "event_hash": row.event_hash if user.is_admin else None,
        })
    return result


@app.get("/api/audit/stream")
async def audit_event_stream(
    request: Request,
    after_id: int = 0,
    user: User = Depends(require_permission("audit.view")),
):
    """Push administrator activity as SSE; the cursor allows safe reconnects."""
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Administrator access required")

    session_factory = getattr(request.app.state, "test_session_factory", SessionLocal)
    stream_session_id = getattr(getattr(request.state, "session", None), "id", None)
    stream_user_id = user.id
    if stream_session_id is None:
        raise HTTPException(status_code=401, detail="Authenticated session is unavailable")

    async def generate_events():
        cursor = max(after_id, 0)
        while not await request.is_disconnected():
            with session_factory() as stream_db:
                stream_session = stream_db.get(AuthSession, stream_session_id)
                stream_user = stream_db.get(User, stream_user_id)
                now = utcnow()
                if (
                    stream_session is None
                    or stream_session.revoked_at is not None
                    or _utc_datetime(stream_session.expires_at) <= _utc_datetime(now)
                    or stream_user is None
                    or not stream_user.is_active
                    or not stream_user.is_admin
                ):
                    return
                entries = stream_db.execute(
                    select(AuditEvent, User.username, User.full_name)
                    .outerjoin(User, AuditEvent.actor_user_id == User.id)
                    .where(AuditEvent.id > cursor)
                    .order_by(AuditEvent.id.asc())
                    .limit(1)
                ).all()

            if entries:
                for row, actor_username, actor_full_name in entries:
                    if await request.is_disconnected():
                        return
                    cursor = row.id
                    payload = {
                        "id": row.id,
                        "actor_user_id": row.actor_user_id,
                        "actor_username": actor_username,
                        "actor_name": actor_full_name,
                        "action": row.action,
                        "entity_type": row.entity_type,
                        "entity_id": row.entity_id,
                        "field_name": row.field_name,
                        "old_value": row.old_value,
                        "new_value": row.new_value,
                        "device_id": row.device_id,
                        "ip_address": row.ip_address,
                        "occurred_at": row.occurred_at.isoformat() if row.occurred_at else None,
                    }
                    data = json.dumps(payload, ensure_ascii=False)
                    yield f"id: {row.id}\nevent: staff-activity\ndata: {data}\n\n"
            else:
                yield ": keep-alive\n\n"

            await asyncio.sleep(0.75)

    return StreamingResponse(
        generate_events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
