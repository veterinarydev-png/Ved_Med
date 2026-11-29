from __future__ import annotations

import argparse
import sys
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

SERVER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER_ROOT))

from app.config import DATABASE_URL  # noqa: E402
from app.database import Base, engine  # noqa: E402
from app import models  # noqa: F401,E402

CURRENT_REVISION = "0013_primary_admin_password_policy"

_APPEND_ONLY_TRIGGER_ACTION = "EXECUTE FUNCTION vetmed_reject_append_only_mutation()"
REQUIRED_TRIGGER_EVENTS = {
    ("audit_events", "vetmed_audit_events_append_only", "UPDATE", _APPEND_ONLY_TRIGGER_ACTION),
    ("audit_events", "vetmed_audit_events_append_only", "DELETE", _APPEND_ONLY_TRIGGER_ACTION),
    ("cashbook_entries", "vetmed_cashbook_entries_append_only", "UPDATE", _APPEND_ONLY_TRIGGER_ACTION),
    ("cashbook_entries", "vetmed_cashbook_entries_append_only", "DELETE", _APPEND_ONLY_TRIGGER_ACTION),
    ("inventory_dispenses", "vetmed_inventory_dispenses_append_only", "UPDATE", _APPEND_ONLY_TRIGGER_ACTION),
    ("inventory_dispenses", "vetmed_inventory_dispenses_append_only", "DELETE", _APPEND_ONLY_TRIGGER_ACTION),
    ("inventory_unit_conversions", "vetmed_inventory_unit_conversions_immutable", "UPDATE",
     "EXECUTE FUNCTION vetmed_guard_inventory_unit_conversion()"),
    ("inventory_unit_conversions", "vetmed_inventory_unit_conversions_immutable", "DELETE",
     "EXECUTE FUNCTION vetmed_guard_inventory_unit_conversion()"),
    ("stock_movements", "vetmed_stock_movements_append_only", "UPDATE", _APPEND_ONLY_TRIGGER_ACTION),
    ("stock_movements", "vetmed_stock_movements_append_only", "DELETE", _APPEND_ONLY_TRIGGER_ACTION),
    ("supplier_credit_settlements", "vetmed_supplier_credit_settlements_append_only", "UPDATE", _APPEND_ONLY_TRIGGER_ACTION),
    ("supplier_credit_settlements", "vetmed_supplier_credit_settlements_append_only", "DELETE", _APPEND_ONLY_TRIGGER_ACTION),
    ("supplier_return_lines", "vetmed_supplier_return_lines_append_only", "UPDATE", _APPEND_ONLY_TRIGGER_ACTION),
    ("supplier_return_lines", "vetmed_supplier_return_lines_append_only", "DELETE", _APPEND_ONLY_TRIGGER_ACTION),
    ("supplier_returns", "vetmed_supplier_returns_immutable", "UPDATE",
     "EXECUTE FUNCTION vetmed_guard_supplier_returns()"),
    ("supplier_returns", "vetmed_supplier_returns_immutable", "DELETE",
     "EXECUTE FUNCTION vetmed_guard_supplier_returns()"),
}


def blocking_schema_diffs(diffs) -> list:
    """Permit additional indexes, but never ignore missing or changed schema objects."""
    return [
        diff for diff in diffs
        if not (isinstance(diff, tuple) and diff and diff[0] == "remove_index")
    ]


def _validate_rls(connection, expected_tables: set[str]) -> list[str]:
    enabled = set(connection.execute(text(
        "SELECT relname FROM pg_class "
        "WHERE relnamespace = 'public'::regnamespace "
        "AND relkind IN ('r', 'p') AND relrowsecurity"
    )).scalars())
    missing_rls = sorted(expected_tables - enabled)

    policies = connection.execute(text(
        "SELECT tablename FROM pg_policies "
        "WHERE schemaname = 'public' "
        "AND policyname = 'deny_direct_api_access' "
        "AND roles @> ARRAY['anon', 'authenticated']::name[] "
        "AND cmd = 'ALL' AND COALESCE(qual, '') = 'false' "
        "AND COALESCE(with_check, '') = 'false'"
    )).scalars()
    deny_policy_tables = set(policies)
    missing_policies = sorted(expected_tables - deny_policy_tables)

    errors = []
    if missing_rls:
        errors.append("RLS is not enabled on: " + ", ".join(missing_rls))
    if missing_policies:
        errors.append("Direct-API deny policy is missing on: " + ", ".join(missing_policies))
    return errors


def _validate_triggers(connection) -> list[str]:
    rows = connection.execute(text(
        "SELECT event_object_table, trigger_name, event_manipulation, action_statement "
        "FROM information_schema.triggers "
        "WHERE event_object_schema = 'public' AND action_timing = 'BEFORE'"
    )).all()
    actual = {(row[0], row[1], row[2], row[3]) for row in rows}
    missing = sorted(REQUIRED_TRIGGER_EVENTS - actual)
    return [
        f"Required trigger is missing or points to the wrong function: "
        f"{table}.{trigger} ({event}; expected {action})"
        for table, trigger, event, action in missing
    ]


def _validate_direct_grants(connection) -> list[str]:
    rows = connection.execute(text(
        "SELECT c.relname, "
        "CASE WHEN x.grantee = 0 THEN 'PUBLIC' ELSE r.rolname END AS grantee, "
        "x.privilege_type "
        "FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "CROSS JOIN LATERAL aclexplode("
        "COALESCE(c.relacl, acldefault('r', c.relowner))"
        ") AS x "
        "LEFT JOIN pg_roles r ON r.oid = x.grantee "
        "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') "
        "AND (x.grantee = 0 OR r.rolname IN ('anon', 'authenticated'))"
    )).all()
    return [
        f"Direct table grant found: {table} grants {privilege} to {grantee}"
        for table, grantee, privilege in rows
    ]


def validate_existing_cloud_schema(connection) -> list[str]:
    inspector = inspect(connection)
    expected_tables = set(Base.metadata.tables)
    actual_tables = set(inspector.get_table_names(schema="public"))
    errors = []

    missing_tables = sorted(expected_tables - actual_tables)
    extra_tables = sorted(actual_tables - expected_tables - {"alembic_version"})
    if missing_tables:
        errors.append("Missing ORM tables: " + ", ".join(missing_tables))
    if extra_tables:
        errors.append("Unexpected public tables: " + ", ".join(extra_tables))
    if errors:
        return errors

    # The application metadata is the source of truth for every column, key,
    # constraint, and model index. Extra hardening indexes are allowed because
    # they improve FK lookup performance and do not alter application behavior.
    context = MigrationContext.configure(
        connection,
        opts={"compare_type": True, "compare_server_default": True},
    )
    diffs = compare_metadata(context, Base.metadata)
    for diff in blocking_schema_diffs(diffs):
        errors.append("Alembic schema mismatch: " + repr(diff)[:700])

    errors.extend(_validate_rls(connection, expected_tables))
    errors.extend(_validate_triggers(connection))
    errors.extend(_validate_direct_grants(connection))
    return errors


def _current_revision(connection) -> str | None:
    if not inspect(connection).has_table("alembic_version", schema="public"):
        return None
    rows = list(connection.execute(text("SELECT version_num FROM public.alembic_version")).scalars())
    if len(rows) > 1:
        raise RuntimeError("Alembic has multiple current heads; stop for manual migration reconciliation")
    return rows[0] if rows else None


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate the existing VetMed Supabase schema before adopting its Alembic baseline."
    )
    parser.add_argument(
        "--stamp-current",
        action="store_true",
        help="After every validation passes, record revision 0013 without replaying old migrations.",
    )
    args = parser.parse_args()

    if engine.dialect.name != "postgresql":
        raise SystemExit("This adoption check is only for the existing PostgreSQL cloud database.")

    errors = []
    with engine.connect() as connection:
        connection.execute(text("SET search_path TO public"))
        current = _current_revision(connection)
        errors.extend(validate_existing_cloud_schema(connection))

    if errors:
        print("Cloud schema adoption FAILED; no Alembic version was changed.", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1

    print("Cloud schema validation passed.")
    if current == CURRENT_REVISION:
        print(f"Alembic is already at {CURRENT_REVISION}; no change needed.")
        return 0
    if current is not None:
        print(
            f"Alembic currently reports {current!r}, not the expected baseline "
            f"{CURRENT_REVISION!r}; refusing to stamp.",
            file=sys.stderr,
        )
        return 1
    if not args.stamp_current:
        print(
            "No alembic_version table exists. Read-only check complete; "
            "rerun with --stamp-current only after reviewing this result."
        )
        return 0

    config = Config(str(SERVER_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(SERVER_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", DATABASE_URL.replace("%", "%%"))
    command.stamp(config, CURRENT_REVISION)
    print(f"Recorded existing schema as {CURRENT_REVISION}; no historical migration was replayed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
