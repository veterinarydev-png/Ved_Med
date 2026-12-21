from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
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

def assert_runtime_role_is_restricted(connection: Connection) -> None:
    """Fail closed if a production API connection has database-owner privileges."""
    row = connection.execute(
        text(
            """
            SELECT current_user,
                   r.rolsuper,
                   r.rolcreatedb,
                   r.rolcreaterole,
                   r.rolinherit,
                   r.rolbypassrls,
                   EXISTS (
                       SELECT 1 FROM pg_namespace AS n
                       WHERE n.nspname <> 'information_schema'
                         AND n.nspname NOT LIKE 'pg_%'
                         AND has_schema_privilege(current_user, n.oid, 'CREATE')
                   ) AS has_schema_create_privileges,
                   pg_get_userbyid(d.datdba) AS database_owner,
                   EXISTS (
                       SELECT 1 FROM pg_auth_members AS m
                       WHERE m.member = r.oid
                   ) AS has_role_membership
            FROM pg_roles AS r
            JOIN pg_database AS d ON d.datname = current_database()
            WHERE r.rolname = current_user
            """
        )
    ).mappings().one()
    failures = []
    if row["rolsuper"]:
        failures.append("SUPERUSER")
    if row["rolcreatedb"] or row["rolcreaterole"]:
        failures.append("CREATEDB/CREATEROLE")
    if row["rolinherit"] or row["has_role_membership"]:
        failures.append("role inheritance/membership")
    if not row["rolbypassrls"]:
        failures.append("BYPASSRLS is disabled")
    if row["has_schema_create_privileges"]:
        failures.append("CREATE on a user schema")
    if row["database_owner"] == row["current_user"]:
        failures.append("database ownership")
    table_ownership = connection.execute(
        text(
            """
            SELECT count(*)
            FROM pg_class AS c
            JOIN pg_namespace AS n ON n.oid = c.relnamespace
            WHERE n.nspname <> 'information_schema'
              AND n.nspname NOT LIKE 'pg_%'
              AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
              AND pg_get_userbyid(c.relowner) = current_user
            """
        )
    ).scalar_one()
    if table_ownership:
        failures.append("user relation ownership")
    if failures:
        raise RuntimeError(
            "Production Vet med API must use a restricted runtime database role; "
            f"connected role {row['current_user']!r} has: {', '.join(failures)}"
        )

