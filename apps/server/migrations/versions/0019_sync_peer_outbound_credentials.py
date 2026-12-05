"""Store encrypted outbound peer connection credentials.

Revision ID: 0019_sync_peer_creds
Revises: 0018_cloud_sync_table_security
"""
from alembic import op
import sqlalchemy as sa


revision = "0019_sync_peer_creds"
down_revision = "0018_cloud_sync_table_security"
branch_labels = None
depends_on = None


def upgrade():
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("sync_peers")}
    if "remote_base_url" not in columns:
        op.add_column("sync_peers", sa.Column("remote_base_url", sa.String(length=512), nullable=True))
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("sync_peers")}
    if "outbound_token_ciphertext" not in columns:
        op.add_column("sync_peers", sa.Column("outbound_token_ciphertext", sa.Text(), nullable=True))


def downgrade():
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("sync_peers")}
    if "outbound_token_ciphertext" in columns:
        op.drop_column("sync_peers", "outbound_token_ciphertext")
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("sync_peers")}
    if "remote_base_url" in columns:
        op.drop_column("sync_peers", "remote_base_url")
