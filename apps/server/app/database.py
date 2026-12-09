from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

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
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
