"""Index login-attempt IPs for bounded throttling queries.

Revision ID: 0016_login_attempt_ip_index
Revises: 0015_restrict_anesthesia_visit
"""
from alembic import op
from sqlalchemy import inspect

revision = "0016_login_attempt_ip_index"
down_revision = "0015_restrict_anesthesia_visit"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if not inspect(bind).has_index("login_attempts", "ix_login_attempts_ip_address"):
        op.create_index("ix_login_attempts_ip_address", "login_attempts", ["ip_address"], unique=False)


def downgrade():
    bind = op.get_bind()
    if inspect(bind).has_index("login_attempts", "ix_login_attempts_ip_address"):
        op.drop_index("ix_login_attempts_ip_address", table_name="login_attempts")
