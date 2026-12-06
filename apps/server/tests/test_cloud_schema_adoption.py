from __future__ import annotations

from scripts.adopt_supabase_schema import blocking_schema_diffs


def test_cloud_schema_adoption_allows_only_extra_indexes():
    diffs = [
        ("remove_index", "existing_extra_index"),
        ("add_index", "required_application_index"),
        ("modify_nullable", "public", "users", "is_admin", True, False),
    ]
    assert blocking_schema_diffs(diffs) == diffs[1:]



def test_cloud_schema_adoption_excludes_only_0014_objects_for_0013_baseline():
    from sqlalchemy import Column, Integer, MetaData, String, Table, Index, ForeignKeyConstraint
    from scripts.adopt_supabase_schema import include_baseline_0013_object

    invoices = Table(
        "invoices", MetaData(),
        Column("id", Integer, primary_key=True),
        Column("idempotency_key", String(64), unique=True),
        Column("request_fingerprint", String(64)),
    )
    assert include_baseline_0013_object(
        invoices.c.idempotency_key, "idempotency_key", "column", False, None
    ) is False
    assert include_baseline_0013_object(
        invoices.c.request_fingerprint, "request_fingerprint", "column", False, None
    ) is False
    assert include_baseline_0013_object(
        invoices.c.id, "id", "column", False, None
    ) is True

    invoice_items = Table(
        "invoice_items", MetaData(),
        Column("inventory_item_id", Integer),
        Column("unit_conversion_id", Integer),
    )
    invoice_index = Index("ix_invoice_items_inventory_item_id", invoice_items.c.inventory_item_id)
    assert include_baseline_0013_object(
        invoice_index, invoice_index.name, "index", False, None
    ) is False
    inventory_fk = ForeignKeyConstraint(
        [invoice_items.c.inventory_item_id], ["inventory_items.id"]
    )
    assert include_baseline_0013_object(
        inventory_fk, inventory_fk.name, "foreign_key_constraint", True, None
    ) is False


def test_current_cloud_schema_filter_ignores_only_migration_managed_invoice_fks():
    from sqlalchemy import Column, ForeignKeyConstraint, Integer, MetaData, Table
    from scripts.adopt_supabase_schema import include_current_0014_object

    table = Table(
        "invoice_items", MetaData(),
        Column("inventory_item_id", Integer),
        Column("unit_conversion_id", Integer),
    )
    inventory_fk = ForeignKeyConstraint([table.c.inventory_item_id], ["inventory_items.id"])
    assert include_current_0014_object(
        inventory_fk, inventory_fk.name, "foreign_key_constraint", True, None
    ) is False
    unrelated_table = Table("invoice_items", MetaData(), Column("owner_id", Integer))
    unrelated_fk = ForeignKeyConstraint([unrelated_table.c.owner_id], ["owners.id"])
    assert include_current_0014_object(
        unrelated_fk, unrelated_fk.name, "foreign_key_constraint", True, None
    ) is True



def test_cloud_baseline_skips_future_sync_tables_but_latest_checks_them():
    from sqlalchemy import Column, Integer, MetaData, Table
    from scripts.adopt_supabase_schema import (
        LATEST_REVISION,
        _POST_0014_TABLES,
        include_current_0014_object,
        include_pre_sync_object,
    )

    assert LATEST_REVISION == "0018_cloud_sync_table_security"
    assert _POST_0014_TABLES == {
        "sync_nodes", "sync_identities", "sync_outbox", "sync_inbox",
        "sync_cursors", "sync_conflicts", "sync_tombstones", "sync_peers",
    }

    table = Table("sync_nodes", MetaData(), Column("id", Integer, primary_key=True))
    assert include_pre_sync_object(table, "sync_nodes", "table", False, None) is False
    assert include_current_0014_object(table, "sync_nodes", "table", False, None) is True
