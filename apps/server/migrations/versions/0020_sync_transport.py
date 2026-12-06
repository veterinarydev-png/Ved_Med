"""Add explicit opt-in and retry status for outbound peer transport."""
from alembic import op
import sqlalchemy as sa


revision = "0020_sync_transport"
down_revision = "0019_sync_peer_creds"
branch_labels = None
depends_on = None


def upgrade():
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("sync_peers")}
    additions = [
        sa.Column("transport_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("transport_failure_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("transport_last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("transport_last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("transport_last_error", sa.Text(), nullable=True),
    ]
    for column in additions:
        if column.name not in columns:
            op.add_column("sync_peers", column)


def downgrade():
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("sync_peers")}
    for name in (
        "transport_last_error",
        "transport_last_success_at",
        "transport_last_attempt_at",
        "transport_failure_count",
        "transport_enabled",
    ):
        if name in columns:
            op.drop_column("sync_peers", name)
