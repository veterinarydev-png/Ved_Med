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

CURRENT_REVISION = "0013_primary_admin_policy"
LATEST_REVISION = "0018_cloud_sync_table_security"
_PRE_SYNC_REVISIONS = {
    None,
    CURRENT_REVISION,
    "0014_invoice_inventory_posting",
    "0015_sync_foundation",
    "0016_sync_peer_transport",
    "0017_sync_transport_integrity",
}
_POST_0014_TABLES = {
    "sync_nodes", "sync_identities", "sync_outbox", "sync_inbox",
    "sync_cursors", "sync_conflicts", "sync_tombstones", "sync_peers",
}
_SUPPORTED_REVISIONS = _PRE_SYNC_REVISIONS | {LATEST_REVISION}

# Fields and their dependent indexes/constraints introduced only in migration
# 0014 are omitted while validating the pre-0014 cloud baseline. The sync
# journal tables are likewise ignored until migration 0018 has secured them;
# every subsequent startup validates the full ORM schema and RLS policy set.
_BASELINE_0014_COLUMNS = {
    ("invoices", "idempotency_key"),
    ("invoices", "request_fingerprint"),
    ("invoice_items", "inventory_item_id"),
    ("invoice_items", "unit_conversion_id"),
    ("invoice_items", "inventory_sku_snapshot"),
    ("invoice_items", "inventory_name_snapshot"),
    ("invoice_items", "inventory_unit_label"),
    ("invoice_items", "base_units_per_sale_unit"),
    ("inventory_dispenses", "invoice_item_id"),
}
_BASELINE_0014_INDEXES = {
    "ix_invoice_items_inventory_item_id",
    "ix_invoice_items_unit_conversion_id",
    "ix_inventory_dispenses_invoice_item_id",
}


def include_current_0014_object(obj, name, type_, reflected, compare_to) -> bool:
    if type_ == "foreign_key_constraint":
        table_name = getattr(getattr(obj, "table", None), "name", None)
        columns = set(getattr(getattr(obj, "columns", None), "keys", lambda: [])())
        if table_name == "invoice_items" and columns in (
            {"inventory_item_id"}, {"unit_conversion_id"}
        ):
            # These two foreign keys are enforced by migration 0014 but omitted
            # from ORM metadata to avoid a forward reference in the frozen 0001 schema.
            return False
    return True


def include_pre_sync_object(obj, name, type_, reflected, compare_to) -> bool:
    if type_ == "table" and name in _POST_0014_TABLES:
        # These tables are introduced only by migrations 0015-0018. Validate the
        # existing schema first; Alembic adds the sync tables afterward.
        return False
    return include_current_0014_object(obj, name, type_, reflected, compare_to)


def include_baseline_0013_object(obj, name, type_, reflected, compare_to) -> bool:
    if type_ == "table" and name in _POST_0014_TABLES:
        return False
    if type_ == "column":
        return (obj.table.name, name) not in _BASELINE_0014_COLUMNS
    if type_ == "index" and name in _BASELINE_0014_INDEXES:
        return False
    if type_ in {"unique_constraint", "foreign_key_constraint"}:
        table_name = getattr(getattr(obj, "table", None), "name", None)
        columns = set(getattr(getattr(obj, "columns", None), "keys", lambda: [])())
        if table_name == "invoices" and "idempotency_key" in columns:
            return False
        if table_name == "inventory_dispenses" and "invoice_item_id" in columns:
            return False
        # InvoiceItem's forward-reference FKs are installed by migration 0014
        # rather than ORM metadata because 0001 creates invoice_items before the
        # inventory tables. Keep those database-enforced constraints exempt from
        # autogenerate drift checks at both the 0013 baseline and 0014 head.
        if type_ == "foreign_key_constraint" and table_name == "invoice_items" and columns in (
            {"inventory_item_id"}, {"unit_conversion_id"}
        ):
            return False
        if table_name == "invoices" and "idempotency_key" in columns:
            return False
    return True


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


def _validate_direct_grants(connection, ignored_tables: set[str] | None = None) -> list[str]:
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
    ignored_tables = ignored_tables or set()
    return [
        f"Direct table grant found: {table} grants {privilege} to {grantee}"
        for table, grantee, privilege in rows
        if table not in ignored_tables
    ]


def validate_existing_cloud_schema(connection, current_revision: str | None = None) -> list[str]:
    inspector = inspect(connection)
    all_expected_tables = set(Base.metadata.tables)
    pre_sync = current_revision in _PRE_SYNC_REVISIONS
    ignored_sync_tables = _POST_0014_TABLES if pre_sync else set()
    expected_tables = all_expected_tables - ignored_sync_tables
    actual_tables = set(inspector.get_table_names(schema="public"))
    errors = []

    missing_tables = sorted(expected_tables - actual_tables)
    extra_tables = sorted(
        actual_tables - all_expected_tables - {"alembic_version"}
    )
    if missing_tables:
        errors.append("Missing ORM tables: " + ", ".join(missing_tables))
    if extra_tables:
        errors.append("Unexpected public tables: " + ", ".join(extra_tables))
    if errors:
        return errors

    # The application metadata is the source of truth for every column, key,
    # constraint, and model index. Extra hardening indexes are allowed because
    # they improve FK lookup performance and do not alter application behavior.
    baseline_0013 = current_revision in (None, CURRENT_REVISION)
    context_options = {
        "compare_type": True,
        "compare_server_default": True,
    }
    if baseline_0013:
        context_options["include_object"] = include_baseline_0013_object
    elif pre_sync:
        context_options["include_object"] = include_pre_sync_object
    else:
        context_options["include_object"] = include_current_0014_object
    context = MigrationContext.configure(connection, opts=context_options)
    diffs = compare_metadata(context, Base.metadata)
    for diff in blocking_schema_diffs(diffs):
        errors.append("Alembic schema mismatch: " + repr(diff)[:700])

    errors.extend(_validate_rls(connection, expected_tables))
    errors.extend(_validate_triggers(connection))
    errors.extend(_validate_direct_grants(connection, ignored_sync_tables))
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
        if current not in _SUPPORTED_REVISIONS:
            print(
                f"Alembic currently reports unsupported revision {current!r}; "
                f"expected one of {sorted(str(item) for item in _SUPPORTED_REVISIONS)}.",
                file=sys.stderr,
            )
            return 1
        errors.extend(validate_existing_cloud_schema(connection, current))

    if errors:
        print("Cloud schema adoption FAILED; no Alembic version was changed.", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1

    print("Cloud schema validation passed.")
    if current == LATEST_REVISION:
        print(f"Alembic is already at the current head {LATEST_REVISION}; no change needed.")
        return 0
    if current is not None:
        print(
            f"Alembic is at validated revision {current}; "
            f"pending migrations will run toward {LATEST_REVISION}."
        )
        return 0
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
