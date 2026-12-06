"""Track offered events and verify staged inbox payload identity.

Revision ID: 0017_sync_transport_integrity
Revises: 0016_sync_peer_transport
"""
from alembic import op
import sqlalchemy as sa


revision = "0017_sync_transport_integrity"
down_revision = "0016_sync_peer_transport"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("sync_cursors")}
    if "last_offered_event_id" not in columns:
        op.add_column(
            "sync_cursors",
            sa.Column("last_offered_event_id", sa.Integer(), nullable=False, server_default="0"),
        )

    inbox_columns = {item["name"] for item in sa.inspect(bind).get_columns("sync_inbox")}
    if "payload_sha256" not in inbox_columns:
        op.add_column("sync_inbox", sa.Column("payload_sha256", sa.String(64), nullable=True))


def downgrade():
    bind = op.get_bind()
    inbox_columns = {item["name"] for item in sa.inspect(bind).get_columns("sync_inbox")}
    if "payload_sha256" in inbox_columns:
        op.drop_column("sync_inbox", "payload_sha256")
    cursor_columns = {item["name"] for item in sa.inspect(bind).get_columns("sync_cursors")}
    if "last_offered_event_id" in cursor_columns:
        op.drop_column("sync_cursors", "last_offered_event_id")
