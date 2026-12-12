from __future__ import annotations

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from threading import Lock

from fastapi import Request

from .config import DATABASE_URL

SQLITE_VISIT_ANESTHESIA_GUARD = """
CREATE TRIGGER IF NOT EXISTS visit_anesthesia_no_delete
BEFORE DELETE ON visits
WHEN EXISTS (SELECT 1 FROM anesthesia_records WHERE visit_id = OLD.id)
BEGIN
    SELECT RAISE(ABORT, 'visit_has_anesthesia_records');
END
"""

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    future=True,
    connect_args=connect_args,
)

if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _configure_sqlite_connection(connection, _record) -> None:
        # Enforce declared FK actions on every connection and wait for active writers.
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=15000")
        finally:
            cursor.close()

# SQLite is deliberately single-process for local development. Serialize API
# requests against the same in-process database so check-then-write operations,
# audit-chain appends, balances and stock updates cannot race. Production uses
# PostgreSQL row/advisory locks instead.
_SQLITE_WRITE_LOCK = Lock()


def acquire_sqlite_write_lock() -> None:
    _SQLITE_WRITE_LOCK.acquire()


def release_sqlite_write_lock() -> None:
    _SQLITE_WRITE_LOCK.release()


def sqlite_request_needs_write_lock(request: Request, bind) -> bool:
    if bind.dialect.name != "sqlite":
        return False
    # The SSE endpoint holds its dependency for the lifetime of the stream and
    # performs read-only polling with short-lived sessions of its own.
    if request.url.path == "/api/audit/stream":
        return False
    # Backup verification takes the shared backup coordinator lock itself.
    # Exempt only the exact POST /api/backups/{filename}/verify route here;
    # otherwise its audit commit would try to reacquire this non-reentrant lock.
    path_parts = request.url.path.strip("/").split("/")
    if (
        request.method == "POST"
        and len(path_parts) == 4
        and path_parts[:2] == ["api", "backups"]
        and bool(path_parts[2])
        and path_parts[3] == "verify"
    ):
        return False
    # These endpoints acquire the same lock around the complete file lifecycle
    # or backup snapshot in their dedicated coordinator/decorator.
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and (
        request.url.path == "/api/backups"
        or "/photo" in request.url.path
        or "/attachments" in request.url.path
    ):
        return False
    return True


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db(request: Request):
    db = SessionLocal()
    locked = sqlite_request_needs_write_lock(request, db.get_bind())
    if locked:
        acquire_sqlite_write_lock()
    try:
        yield db
    finally:
        db.close()
        if locked:
            release_sqlite_write_lock()
