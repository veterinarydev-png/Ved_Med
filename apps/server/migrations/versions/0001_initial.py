"""Initial Vet med schema and append-only audit protection.

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-21
"""
from alembic import op
from app.database import Base
from app import models  # register the revision's ORM metadata

# Freeze the initial table set. Later tables have their own revisions and must not
# appear implicitly just because current models.py has grown since this migration.
INITIAL_TABLE_NAMES = {
    "users", "user_permissions", "auth_sessions", "login_attempts",
    "owners", "pets", "visits", "vital_signs", "diagnoses", "prescriptions",
    "vaccinations", "diagnostic_tests", "procedures", "anesthesia_records",
    "anesthesia_observations", "hospitalizations", "followups", "attachments",
    "invoices", "invoice_items", "payments", "audit_events",
}

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    initial_tables = [Base.metadata.tables[name] for name in sorted(INITIAL_TABLE_NAMES)]
    Base.metadata.create_all(bind=bind, tables=initial_tables)
    if bind.dialect.name == "postgresql":
        op.execute("""
        CREATE OR REPLACE FUNCTION vetmed_audit_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events are append-only';
        END;
        $$ LANGUAGE plpgsql;
        """)
        op.execute("DROP TRIGGER IF EXISTS trg_audit_no_update ON audit_events")
        op.execute("DROP TRIGGER IF EXISTS trg_audit_no_delete ON audit_events")
        op.execute("CREATE TRIGGER trg_audit_no_update BEFORE UPDATE ON audit_events FOR EACH ROW EXECUTE FUNCTION vetmed_audit_append_only()")
        op.execute("CREATE TRIGGER trg_audit_no_delete BEFORE DELETE ON audit_events FOR EACH ROW EXECUTE FUNCTION vetmed_audit_append_only()")
    elif bind.dialect.name == "sqlite":
        op.execute("CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_events BEGIN SELECT RAISE(ABORT, 'audit_events are append-only'); END")
        op.execute("CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_events BEGIN SELECT RAISE(ABORT, 'audit_events are append-only'); END")


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_audit_no_update ON audit_events")
        op.execute("DROP TRIGGER IF EXISTS trg_audit_no_delete ON audit_events")
        op.execute("DROP FUNCTION IF EXISTS vetmed_audit_append_only()")
    elif bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS audit_no_update")
        op.execute("DROP TRIGGER IF EXISTS audit_no_delete")
    Base.metadata.drop_all(bind=bind)
