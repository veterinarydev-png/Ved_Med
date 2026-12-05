from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Connection


def get_expected_migration_heads(server_root: Path) -> set[str]:
    """Read Alembic heads from the installed server package."""
    root = Path(server_root).resolve()
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    return set(ScriptDirectory.from_config(config).get_heads())


def get_database_migration_heads(connection: Connection) -> set[str]:
    """Read the current database heads without changing schema state."""
    return set(MigrationContext.configure(connection).get_current_heads())


def assert_database_schema_current(connection: Connection, server_root: Path) -> None:
    """Fail closed when the database schema is behind or ahead of this release."""
    expected = get_expected_migration_heads(server_root)
    current = get_database_migration_heads(connection)
    if current != expected:
        raise RuntimeError(
            f"Database schema is not current (current={sorted(current)}, expected={sorted(expected)})"
        )
