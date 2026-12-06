"""Add authenticated sync peers and staged inbound payloads.

Revision ID: 0016_sync_peer_transport
Revises: 0015_sync_foundation
"""
from alembic import op
import sqlalchemy as sa


revision = "0016_sync_peer_transport"
down_revision = "0015_sync_foundation"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("sync_peers"):
        op.create_table(
            "sync_peers",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("peer_node_uid", sa.String(36), nullable=False),
            sa.Column("display_name", sa.String(120), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column("allow_push", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("allow_pull", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("peer_node_uid", name="uq_sync_peer_node_uid"),
            sa.UniqueConstraint("token_hash", name="uq_sync_peer_token_hash"),
            sa.CheckConstraint("allow_push OR allow_pull", name="ck_sync_peer_has_scope"),
        )

    inspector = sa.inspect(bind)
    inbox_columns = {column["name"] for column in inspector.get_columns("sync_inbox")}
    if "source_event_id" not in inbox_columns:
        op.add_column("sync_inbox", sa.Column("source_event_id", sa.Integer(), nullable=True))
    if "payload" not in inbox_columns:
        op.add_column("sync_inbox", sa.Column("payload", sa.JSON(), nullable=True))

    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("sync_inbox")}
    if "uq_sync_inbox_source_event_id" not in indexes:
        op.create_index(
            "uq_sync_inbox_source_event_id",
            "sync_inbox",
            ["source_node_uid", "source_event_id"],
            unique=True,
        )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("sync_inbox"):
        indexes = {item["name"] for item in inspector.get_indexes("sync_inbox")}
        if "uq_sync_inbox_source_event_id" in indexes:
            op.drop_index("uq_sync_inbox_source_event_id", table_name="sync_inbox")
        columns = {column["name"] for column in sa.inspect(bind).get_columns("sync_inbox")}
        if "payload" in columns:
            op.drop_column("sync_inbox", "payload")
        if "source_event_id" in columns:
            op.drop_column("sync_inbox", "source_event_id")
    if sa.inspect(bind).has_table("sync_peers"):
        op.drop_table("sync_peers")
