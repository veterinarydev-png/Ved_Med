"""Restrict cloud sync journal tables to the trusted application server.

Revision ID: 0018_cloud_sync_table_security
Revises: 0017_sync_transport_integrity
"""
from alembic import op
import sqlalchemy as sa


revision = "0018_cloud_sync_table_security"
down_revision = "0017_sync_transport_integrity"
branch_labels = None
depends_on = None


SYNC_TABLES = (
    "sync_nodes",
    "sync_identities",
    "sync_outbox",
    "sync_inbox",
    "sync_cursors",
    "sync_conflicts",
    "sync_tombstones",
    "sync_peers",
)


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    inspector = sa.inspect(bind)
    missing = [name for name in SYNC_TABLES if not inspector.has_table(name, schema="public")]
    if missing:
        raise RuntimeError(
            "Cloud sync security migration cannot continue; missing tables: "
            + ", ".join(missing)
        )

    # Supabase defines anon/authenticated, but vanilla PostgreSQL used by CI
    # and local clinics does not. Always revoke PUBLIC; apply explicit role
    # revokes and a deny policy only for API roles that actually exist.
    existing_api_roles = {
        row[0]
        for row in bind.execute(
            sa.text(
                "SELECT rolname FROM pg_roles "
                "WHERE rolname IN ('anon', 'authenticated')"
            )
        )
    }
    role_sql = ", ".join(
        role for role in ("anon", "authenticated") if role in existing_api_roles
    )

    for table_name in SYNC_TABLES:
        table = f'public."{table_name}"'
        op.execute(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM PUBLIC")
        if role_sql:
            op.execute(
                f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM {role_sql}"
            )
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS deny_direct_api_access ON {table}")
        if role_sql:
            op.execute(
                f"CREATE POLICY deny_direct_api_access ON {table} "
                f"FOR ALL TO {role_sql} USING (false) WITH CHECK (false)"
            )


def downgrade():
    # Keep direct Data API access revoked on downgrade. Removing RLS or granting
    # access would weaken security; a downgrade must never make sync internals public.
    return
