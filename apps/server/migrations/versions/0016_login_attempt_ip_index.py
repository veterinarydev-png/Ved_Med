"""Index login-attempt IPs for bounded throttling queries.

Revision ID: 0016_login_attempt_ip_index
Revises: 0015_restrict_anesthesia_visit
"""
from alembic import op

revision = "0016_login_attempt_ip_index"
down_revision = "0015_restrict_anesthesia_visit"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_login_attempts_ip_address", "login_attempts", ["ip_address"], unique=False)


def downgrade():
    op.drop_index("ix_login_attempts_ip_address", table_name="login_attempts")
