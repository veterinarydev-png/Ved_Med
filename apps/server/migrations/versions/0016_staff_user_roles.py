"""Persist least-privilege staff role templates.

Revision ID: 0016_staff_user_roles
Revises: 0015_restrict_anesthesia_visit
"""
from alembic import op
import sqlalchemy as sa

revision = "0016_staff_user_roles"
down_revision = "0015_restrict_anesthesia_visit"
branch_labels = None
depends_on = None

CONSTRAINT_NAME = "ck_users_staff_role"
VALID_ROLES = "staff_role IN ('admin', 'doctor', 'reception', 'custom')"


def upgrade():
    bind = op.get_bind()
    dialect = bind.dialect.name
    inspector = sa.inspect(bind)

    # A fresh database builds selected tables from the current ORM metadata in
    # revision 0001. In that case the new field and check constraint may already
    # exist. Older installations reaching 0015 do not have the role column.
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    added_column = "staff_role" not in user_columns
    if added_column:
        op.add_column(
            "users",
            sa.Column(
                "staff_role",
                sa.String(length=20),
                nullable=False,
                server_default=sa.text("'custom'"),
            ),
        )

    # Do not silently rewrite existing employee permissions. Existing non-admin
    # accounts retain their explicit permissions and are marked "custom".
    op.execute(
        "UPDATE users SET staff_role = CASE "
        "WHEN is_admin = true THEN 'admin' ELSE 'custom' END "
        "WHERE staff_role IS NULL OR staff_role = 'custom'"
    )

    check_names = {
        constraint.get("name")
        for constraint in sa.inspect(bind).get_check_constraints("users")
    }
    if dialect == "sqlite":
        # The ORM metadata check is present on newly created databases. For an
        # existing SQLite database receiving an ALTER TABLE column, use triggers
        # because SQLite cannot add a CHECK constraint to an existing table.
        if CONSTRAINT_NAME not in check_names:
            op.execute(
                "CREATE TRIGGER IF NOT EXISTS users_staff_role_insert_check "
                "BEFORE INSERT ON users WHEN NEW.staff_role NOT IN "
                "('admin', 'doctor', 'reception', 'custom') "
                "BEGIN SELECT RAISE(ABORT, 'invalid users.staff_role'); END"
            )
            op.execute(
                "CREATE TRIGGER IF NOT EXISTS users_staff_role_update_check "
                "BEFORE UPDATE OF staff_role ON users WHEN NEW.staff_role NOT IN "
                "('admin', 'doctor', 'reception', 'custom') "
                "BEGIN SELECT RAISE(ABORT, 'invalid users.staff_role'); END"
            )
    elif CONSTRAINT_NAME not in check_names:
        op.create_check_constraint(CONSTRAINT_NAME, "users", VALID_ROLES)


def downgrade():
    bind = op.get_bind()
    dialect = bind.dialect.name
    user_columns = {column["name"] for column in sa.inspect(bind).get_columns("users")}
    if "staff_role" not in user_columns:
        return

    check_names = {
        constraint.get("name")
        for constraint in sa.inspect(bind).get_check_constraints("users")
    }
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS users_staff_role_insert_check")
        op.execute("DROP TRIGGER IF EXISTS users_staff_role_update_check")
        # SQLite cannot DROP a column that is still referenced by a CHECK
        # constraint. Rebuild the table while removing both schema objects.
        with op.batch_alter_table("users", recreate="always") as batch:
            if CONSTRAINT_NAME in check_names:
                batch.drop_constraint(CONSTRAINT_NAME, type_="check")
            batch.drop_column("staff_role")
    else:
        if CONSTRAINT_NAME in check_names:
            op.drop_constraint(CONSTRAINT_NAME, "users", type_="check")
        op.drop_column("users", "staff_role")
