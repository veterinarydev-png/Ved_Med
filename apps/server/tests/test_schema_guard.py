from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from app.schema_guard import assert_database_schema_current, get_expected_migration_heads


SERVER_ROOT = Path(__file__).resolve().parents[1]


def _sqlite_with_versions(heads: list[str]):
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(
            text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        )
        for head in heads:
            connection.execute(
                text("INSERT INTO alembic_version (version_num) VALUES (:head)"),
                {"head": head},
            )
    return engine


def test_schema_guard_accepts_database_at_all_expected_heads():
    heads = sorted(get_expected_migration_heads(SERVER_ROOT))
    assert heads
    engine = _sqlite_with_versions(heads)
    try:
        with engine.connect() as connection:
            assert_database_schema_current(connection, SERVER_ROOT)
    finally:
        engine.dispose()


def test_schema_guard_rejects_database_with_an_old_or_unknown_head():
    engine = _sqlite_with_versions(["old-or-unknown-revision"])
    try:
        with engine.connect() as connection:
            with pytest.raises(RuntimeError, match="Database schema is not current"):
                assert_database_schema_current(connection, SERVER_ROOT)
    finally:
        engine.dispose()
