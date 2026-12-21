#!/usr/bin/env python3
"""Provision and verify the least-privilege PostgreSQL role used by Vet med.

The migration URL must identify the database owner/migration account.
The runtime URL must identify a separate API login. This command changes only
role attributes and privileges in the configured Vet med database; it never
creates, drops, or changes clinic tables or data.
"""
from __future__ import annotations

import os
import sys

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def main() -> None:
    migration_value = os.getenv("VETMED_MIGRATION_DATABASE_URL", "").strip()
    runtime_value = os.getenv("VETMED_DATABASE_URL", "").strip()
    require(migration_value, "VETMED_MIGRATION_DATABASE_URL must be configured.")
    require(runtime_value, "VETMED_DATABASE_URL must be configured.")

    migration_url = make_url(migration_value)
    runtime_url = make_url(runtime_value)
    require(
        migration_url.get_backend_name() == "postgresql"
        and runtime_url.get_backend_name() == "postgresql",
        "Both migration and runtime URLs must use PostgreSQL.",
    )
    require(
        migration_url.username and migration_url.password
        and runtime_url.username and runtime_url.password,
        "Both PostgreSQL URLs must include distinct usernames and passwords.",
    )
    require(
        migration_url.username != runtime_url.username,
        "The API runtime role must be different from the migration/database-owner role.",
    )
    require(
        migration_url.password != runtime_url.password,
        "The API runtime password must be different from the migration password.",
    )
    require(
        migration_url.host == runtime_url.host
        and migration_url.port == runtime_url.port
        and migration_url.database == runtime_url.database,
        "Migration and runtime URLs must point to the same PostgreSQL host, port, and database.",
    )
    require(
        migration_url.database == "vetmed",
        "This helper is restricted to the Vet med database named 'vetmed'.",
    )

    migration_connect_url = migration_url.set(drivername="postgresql").render_as_string(hide_password=False)
    runtime_connect_url = runtime_url.set(drivername="postgresql").render_as_string(hide_password=False)
    migration_user = migration_url.username
    runtime_user = runtime_url.username
    runtime_password = runtime_url.password

    with psycopg.connect(migration_connect_url, autocommit=True) as admin:
        identity = admin.execute(
            """
            SELECT current_user,
                   r.rolsuper,
                   r.rolcreaterole,
                   pg_get_userbyid(d.datdba) AS database_owner,
                   current_database()
            FROM pg_roles AS r
            JOIN pg_database AS d ON d.datname = current_database()
            WHERE r.rolname = current_user
            """
        ).fetchone()
        require(identity is not None, "Could not verify the migration database identity.")
        current_user, is_superuser, can_create_roles, database_owner, database_name = identity
        require(
            current_user == migration_user,
            "The migration URL did not connect as its declared migration role.",
        )
        require(
            is_superuser,
            "The migration role must be a PostgreSQL superuser to provision the runtime BYPASSRLS login. "
            "PostgreSQL does not allow CREATEROLE alone to grant BYPASSRLS.",
        )
        require(
            database_owner == migration_user,
            "The migration role must own the Vet med database before it can provision and migrate it safely.",
        )
        require(database_name == "vetmed", "Connected to an unexpected database.")

        existing = admin.execute(
            "SELECT oid FROM pg_roles WHERE rolname = %s",
            (runtime_user,),
        ).fetchone()
        if existing:
            membership = admin.execute(
                "SELECT 1 FROM pg_auth_members WHERE member = %s LIMIT 1",
                (existing[0],),
            ).fetchone()
            require(
                membership is None,
                "The existing runtime role belongs to another PostgreSQL role. Remove that membership manually before continuing.",
            )
            admin.execute(
                sql.SQL(
                    "ALTER ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                    "NOINHERIT BYPASSRLS PASSWORD {}"
                ).format(sql.Identifier(runtime_user), sql.Literal(runtime_password))
            )
        else:
            admin.execute(
                sql.SQL(
                    "CREATE ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                    "NOINHERIT BYPASSRLS PASSWORD {}"
                ).format(sql.Identifier(runtime_user), sql.Literal(runtime_password))
            )

        table_owners = admin.execute(
            """
            SELECT count(*)
            FROM pg_class AS c
            JOIN pg_namespace AS n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
              AND pg_get_userbyid(c.relowner) <> current_user
            """
        ).fetchone()[0]
        require(
            table_owners == 0,
            "Existing public tables are not all owned by the migration role. No table ownership was changed.",
        )

        admin.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        admin.execute(
            sql.SQL("GRANT USAGE, CREATE ON SCHEMA public TO {}").format(
                sql.Identifier(migration_user)
            )
        )
        admin.execute(
            sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(
                sql.Identifier(runtime_user)
            )
        )
        admin.execute(
            sql.SQL("REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {}").format(
                sql.Identifier(runtime_user)
            )
        )
        admin.execute(
            sql.SQL("REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM {}").format(
                sql.Identifier(runtime_user)
            )
        )
        admin.execute(
            sql.SQL("REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA public FROM {}").format(
                sql.Identifier(runtime_user)
            )
        )
        admin.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(database_name), sql.Identifier(runtime_user)
            )
        )
        admin.execute(
            sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(
                sql.Identifier(runtime_user)
            )
        )
        admin.execute(
            sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}").format(
                sql.Identifier(runtime_user)
            )
        )
        admin.execute(
            sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(
                sql.Identifier(runtime_user)
            )
        )
        admin.execute(
            sql.SQL("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public REVOKE ALL ON TABLES FROM {}").format(
                sql.Identifier(migration_user), sql.Identifier(runtime_user)
            )
        )
        admin.execute(
            sql.SQL("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public REVOKE ALL ON SEQUENCES FROM {}").format(
                sql.Identifier(migration_user), sql.Identifier(runtime_user)
            )
        )
        admin.execute(
            sql.SQL("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM {}").format(
                sql.Identifier(migration_user), sql.Identifier(runtime_user)
            )
        )
        admin.execute(
            sql.SQL("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}").format(
                sql.Identifier(migration_user), sql.Identifier(runtime_user)
            )
        )
        admin.execute(
            sql.SQL("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {}").format(
                sql.Identifier(migration_user), sql.Identifier(runtime_user)
            )
        )

    with psycopg.connect(runtime_connect_url) as runtime:
        checks = runtime.execute(
            """
            SELECT current_user,
                   r.rolsuper,
                   r.rolcreatedb,
                   r.rolcreaterole,
                   r.rolinherit,
                   r.rolbypassrls,
                   EXISTS (
                       SELECT 1 FROM pg_namespace AS n
                       WHERE n.nspname <> 'information_schema'
                         AND n.nspname NOT LIKE 'pg_%'
                         AND has_schema_privilege(current_user, n.oid, 'CREATE')
                   ),
                   pg_get_userbyid(d.datdba) AS database_owner,
                   EXISTS (
                       SELECT 1 FROM pg_auth_members AS m
                       WHERE m.member = r.oid
                   ) AS has_role_membership
            FROM pg_roles AS r
            JOIN pg_database AS d ON d.datname = current_database()
            WHERE r.rolname = current_user
            """
        ).fetchone()
        require(checks is not None, "Could not verify the API runtime role.")
        (
            connected_user, is_superuser, can_create_database, can_create_roles,
            inherits_roles, bypass_rls, can_create_schema, database_owner, has_membership,
        ) = checks
        require(connected_user == runtime_user, "The runtime URL connected as an unexpected role.")
        require(not is_superuser, "The runtime API role must not be a PostgreSQL superuser.")
        require(not can_create_database and not can_create_roles, "The runtime API role must not create databases or roles.")
        require(not inherits_roles and not has_membership, "The runtime API role must not inherit or belong to other roles.")
        require(bypass_rls, "The runtime API role must have BYPASSRLS for application-owned row visibility.")
        require(not can_create_schema, "The runtime API role must not have CREATE on the public schema.")
        require(database_owner != runtime_user, "The runtime API role must not own the Vet med database.")

        owned_tables = runtime.execute(
            """
            SELECT count(*)
            FROM pg_class AS c
            JOIN pg_namespace AS n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
              AND pg_get_userbyid(c.relowner) = current_user
            """
        ).fetchone()[0]
        require(owned_tables == 0, "The runtime API role must not own public tables.")

        missing_table_grants = runtime.execute(
            """
            SELECT count(*)
            FROM pg_class AS c
            JOIN pg_namespace AS n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relkind IN ('r', 'p')
              AND NOT has_table_privilege(current_user, c.oid, 'SELECT,INSERT,UPDATE,DELETE')
            """
        ).fetchone()[0]
        require(missing_table_grants == 0, "The runtime API role is missing required DML privileges on existing tables.")

    print("PostgreSQL runtime role: PASS (separate from migration owner)")
    print("PostgreSQL runtime role: PASS (NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOINHERIT, BYPASSRLS)")
    print("PostgreSQL runtime role: PASS (DML-only, no schema CREATE, no table ownership)")
    print("PostgreSQL runtime role: PASS (existing and future migration tables are covered)")


if __name__ == "__main__":
    main()
