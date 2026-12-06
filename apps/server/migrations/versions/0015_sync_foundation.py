"""Add stable record identities and the transactional sync journal.

Revision ID: 0015_sync_foundation
Revises: 0014_invoice_inventory_posting
"""
from datetime import datetime, timezone
import uuid

from alembic import op
import sqlalchemy as sa


revision = "0015_sync_foundation"
down_revision = "0014_invoice_inventory_posting"
branch_labels = None
depends_on = None

SYNC_ENTITY_TABLES = (
    "owners", "pets", "visits", "vital_signs", "diagnoses", "prescriptions",
    "vaccinations", "invoices", "invoice_items", "payments", "expenses",
    "cashbook_entries", "inventory_items", "inventory_unit_conversions",
    "inventory_receipts", "inventory_batches", "inventory_adjustments",
    "supplier_returns", "supplier_return_lines", "supplier_credit_settlements",
    "stock_movements", "inventory_dispenses", "followups", "diagnostic_tests",
    "procedures", "anesthesia_records", "anesthesia_observations",
    "hospitalizations", "attachments", "profile_photos",
)


def _create_missing_tables(bind):
    inspector = sa.inspect(bind)
    if not inspector.has_table("sync_nodes"):
        op.create_table(
            "sync_nodes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("node_uid", sa.String(36), nullable=False),
            sa.Column("node_name", sa.String(120), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("node_uid", name="uq_sync_node_uid"),
        )
    inspector = sa.inspect(bind)
    if not inspector.has_table("sync_identities"):
        op.create_table(
            "sync_identities",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("entity_type", sa.String(80), nullable=False),
            sa.Column("local_id", sa.Integer(), nullable=False),
            sa.Column("sync_uid", sa.String(36), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("entity_type", "local_id", name="uq_sync_identity_local"),
            sa.UniqueConstraint("sync_uid", name="uq_sync_identity_uid"),
        )
    inspector = sa.inspect(bind)
    if not inspector.has_table("sync_outbox"):
        op.create_table(
            "sync_outbox",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("event_uid", sa.String(36), nullable=False),
            sa.Column("source_node_uid", sa.String(36), nullable=False),
            sa.Column("entity_type", sa.String(80), nullable=False),
            sa.Column("sync_uid", sa.String(36), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("operation", sa.String(12), nullable=False),
            sa.Column("payload", sa.JSON(), nullable=False),
            sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.UniqueConstraint("event_uid", name="uq_sync_outbox_event_uid"),
            sa.UniqueConstraint("entity_type", "sync_uid", "revision", name="uq_sync_outbox_entity_revision"),
            sa.CheckConstraint("operation IN ('upsert', 'delete')", name="ck_sync_outbox_operation"),
        )
    inspector = sa.inspect(bind)
    if not inspector.has_table("sync_inbox"):
        op.create_table(
            "sync_inbox",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("source_node_uid", sa.String(36), nullable=False),
            sa.Column("event_uid", sa.String(36), nullable=False),
            sa.Column("entity_type", sa.String(80), nullable=False),
            sa.Column("sync_uid", sa.String(36), nullable=False),
            sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("status", sa.String(16), nullable=False, server_default="received"),
            sa.Column("error", sa.Text(), nullable=True),
            sa.UniqueConstraint("source_node_uid", "event_uid", name="uq_sync_inbox_source_event"),
            sa.CheckConstraint("status IN ('received', 'applied', 'conflict', 'rejected')", name="ck_sync_inbox_status"),
        )
    inspector = sa.inspect(bind)
    if not inspector.has_table("sync_cursors"):
        op.create_table(
            "sync_cursors",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("peer_node_uid", sa.String(36), nullable=False),
            sa.Column("direction", sa.String(8), nullable=False),
            sa.Column("last_event_id", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("peer_node_uid", "direction", name="uq_sync_cursor_peer_direction"),
            sa.CheckConstraint("direction IN ('push', 'pull')", name="ck_sync_cursor_direction"),
        )
    inspector = sa.inspect(bind)
    if not inspector.has_table("sync_conflicts"):
        op.create_table(
            "sync_conflicts",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("conflict_uid", sa.String(36), nullable=False),
            sa.Column("entity_type", sa.String(80), nullable=False),
            sa.Column("sync_uid", sa.String(36), nullable=False),
            sa.Column("local_revision", sa.Integer(), nullable=False),
            sa.Column("remote_revision", sa.Integer(), nullable=False),
            sa.Column("local_payload", sa.JSON(), nullable=False),
            sa.Column("remote_payload", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(12), nullable=False, server_default="open"),
            sa.Column("resolution", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("conflict_uid", name="uq_sync_conflict_uid"),
            sa.CheckConstraint("status IN ('open', 'resolved', 'rejected')", name="ck_sync_conflict_status"),
        )
    inspector = sa.inspect(bind)
    if not inspector.has_table("sync_tombstones"):
        op.create_table(
            "sync_tombstones",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("entity_type", sa.String(80), nullable=False),
            sa.Column("sync_uid", sa.String(36), nullable=False),
            sa.Column("source_node_uid", sa.String(36), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("entity_type", "sync_uid", "revision", name="uq_sync_tombstone_revision"),
        )

    inspector = sa.inspect(bind)
    indexes = {item["name"] for item in inspector.get_indexes("sync_outbox")}
    if "ix_sync_outbox_pending" not in indexes:
        op.create_index("ix_sync_outbox_pending", "sync_outbox", ["published_at", "id"])


def _backfill_stable_identities(bind):
    now = datetime.now(timezone.utc)
    for table_name in SYNC_ENTITY_TABLES:
        if not sa.inspect(bind).has_table(table_name):
            continue
        local_ids = bind.execute(
            sa.text(f'SELECT id FROM "{table_name}" ORDER BY id')
        ).scalars().all()
        for local_id in local_ids:
            existing = bind.execute(
                sa.text(
                    "SELECT id FROM sync_identities WHERE entity_type = :entity_type AND local_id = :local_id"
                ),
                {"entity_type": table_name, "local_id": int(local_id)},
            ).scalar_one_or_none()
            if existing is None:
                bind.execute(
                    sa.text(
                        """
                        INSERT INTO sync_identities
                            (entity_type, local_id, sync_uid, revision, deleted_at, created_at, updated_at)
                        VALUES
                            (:entity_type, :local_id, :sync_uid, 0, NULL, :created_at, :updated_at)
                        """
                    ),
                    {
                        "entity_type": table_name,
                        "local_id": int(local_id),
                        "sync_uid": str(uuid.uuid4()),
                        "created_at": now,
                        "updated_at": now,
                    },
                )


def _ensure_local_node_identity(bind):
    existing = bind.execute(
        sa.text("SELECT id FROM sync_nodes WHERE id = 1")
    ).scalar_one_or_none()
    if existing is not None:
        return
    now = datetime.now(timezone.utc)
    bind.execute(
        sa.text(
            """
            INSERT INTO sync_nodes (id, node_uid, node_name, created_at, last_seen_at)
            VALUES (1, :node_uid, 'Vet med node', :created_at, :last_seen_at)
            """
        ),
        {
            "node_uid": str(uuid.uuid4()),
            "created_at": now,
            "last_seen_at": now,
        },
    )


def upgrade():
    bind = op.get_bind()
    _create_missing_tables(bind)
    _ensure_local_node_identity(bind)
    _backfill_stable_identities(bind)


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("sync_outbox"):
        indexes = {item["name"] for item in inspector.get_indexes("sync_outbox")}
        if "ix_sync_outbox_pending" in indexes:
            op.drop_index("ix_sync_outbox_pending", table_name="sync_outbox")
    for table_name in (
        "sync_tombstones", "sync_conflicts", "sync_cursors", "sync_inbox",
        "sync_outbox", "sync_identities", "sync_nodes",
    ):
        if sa.inspect(bind).has_table(table_name):
            op.drop_table(table_name)
