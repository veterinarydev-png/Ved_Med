#!/usr/bin/env python3
"""Verify the Vet med PostgreSQL runtime role is DML-only on an isolated CI database.

This script is destructive to PUBLIC schema CREATE privileges in the selected
database. Run it only against the disposable PostgreSQL service in CI.
"""
from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import tempfile
import uuid
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'apps' / 'server'))

import psycopg
from psycopg import errors, sql
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from app.config import DATABASE_URL
from app.schema_guard import assert_runtime_role_is_restricted


def main() -> None:
    if os.getenv("CI", "").lower() != "true":
        raise SystemExit("Refusing to change schema privileges outside CI.")
    parsed = make_url(DATABASE_URL)
    if parsed.get_backend_name() != "postgresql" or not parsed.host or not parsed.database:
        raise SystemExit("A PostgreSQL DATABASE_URL with host/database is required.")

    owner = parsed.username
    if not owner or not owner.replace("_", "").isalnum():
        raise SystemExit("Database owner name is not a safe PostgreSQL identifier.")

    suffix = uuid.uuid4().hex[:12]
    role = f"vetmed_runtime_probe_{suffix}"
    table = f"runtime_probe_{suffix}"
    forbidden_table = f"runtime_forbidden_{suffix}"
    password = secrets.token_urlsafe(36)
    admin_url = parsed.set(drivername="postgresql").render_as_string(hide_password=False)
    runtime_url = parsed.set(
        drivername="postgresql", username=role, password=password
    ).render_as_string(hide_password=False)

    pg_dump = shutil.which("pg_dump")
    if not pg_dump:
        raise SystemExit("pg_dump is required for runtime-role backup acceptance.")

    with psycopg.connect(admin_url) as admin:
        try:
            admin.execute(
                sql.SQL(
                    "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                    "NOINHERIT BYPASSRLS PASSWORD {}"
                ).format(sql.Identifier(role), sql.Literal(password))
            )
            admin.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            admin.execute(sql.SQL("GRANT USAGE, CREATE ON SCHEMA public TO {}").format(sql.Identifier(owner)))
            admin.execute(sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(sql.Identifier(role)))
            admin.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {}").format(sql.Identifier(role)))
            admin.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM {}").format(sql.Identifier(role)))
            admin.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA public FROM {}").format(sql.Identifier(role)))
            admin.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(parsed.database), sql.Identifier(role)
            ))
            admin.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(role)))
            admin.execute(sql.SQL(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}"
            ).format(sql.Identifier(role)))
            admin.execute(sql.SQL(
                "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}"
            ).format(sql.Identifier(role)))
            admin.execute(sql.SQL(
                "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
                "REVOKE ALL ON TABLES FROM {}"
            ).format(sql.Identifier(owner), sql.Identifier(role)))
            admin.execute(sql.SQL(
                "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
                "REVOKE ALL ON SEQUENCES FROM {}"
            ).format(sql.Identifier(owner), sql.Identifier(role)))
            admin.execute(sql.SQL(
                "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
                "REVOKE ALL ON FUNCTIONS FROM {}"
            ).format(sql.Identifier(owner), sql.Identifier(role)))
            admin.execute(sql.SQL(
                "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
                "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}"
            ).format(sql.Identifier(owner), sql.Identifier(role)))
            admin.execute(sql.SQL(
                "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
                "GRANT USAGE, SELECT ON SEQUENCES TO {}"
            ).format(sql.Identifier(owner), sql.Identifier(role)))

            # A table created after default privileges are applied must be
            # writable by the API role, including its generated sequence.
            admin.execute(sql.SQL(
                "CREATE TABLE public.{} (id BIGSERIAL PRIMARY KEY, value TEXT NOT NULL)"
            ).format(sql.Identifier(table)))
            admin.execute(sql.SQL("ALTER TABLE public.{} ENABLE ROW LEVEL SECURITY").format(sql.Identifier(table)))
            admin.execute(sql.SQL("INSERT INTO public.{} (value) VALUES ('seed')").format(sql.Identifier(table)))
            admin.commit()

            with psycopg.connect(runtime_url) as runtime:
                actual_role = runtime.execute("SELECT current_user").fetchone()[0]
                if actual_role != role:
                    raise AssertionError(f"Connected as {actual_role}, expected {role}")

                runtime_engine = create_engine(runtime_url, pool_pre_ping=True)
                try:
                    with runtime_engine.connect() as runtime_connection:
                        assert_runtime_role_is_restricted(runtime_connection)
                finally:
                    runtime_engine.dispose()
                attributes = admin.execute(
                    "SELECT rolsuper, rolcreatedb, rolcreaterole, rolinherit, rolbypassrls "
                    "FROM pg_roles WHERE rolname = %s",
                    (role,),
                ).fetchone()
                if attributes != (False, False, False, False, True):
                    raise AssertionError(f"Unexpected runtime role attributes: {attributes}")

                rows = runtime.execute(
                    sql.SQL("SELECT value FROM public.{} ORDER BY id").format(sql.Identifier(table))
                ).fetchall()
                if rows != [("seed",)]:
                    raise AssertionError(f"Runtime role could not read RLS-protected data: {rows}")

                inserted = runtime.execute(
                    sql.SQL("INSERT INTO public.{} (value) VALUES ('inserted') RETURNING id").format(sql.Identifier(table))
                ).fetchone()[0]
                runtime.execute(
                    sql.SQL("UPDATE public.{} SET value = 'updated' WHERE id = %s").format(sql.Identifier(table)),
                    (inserted,),
                )
                updated = runtime.execute(
                    sql.SQL("SELECT value FROM public.{} WHERE id = %s").format(sql.Identifier(table)),
                    (inserted,),
                ).fetchone()[0]
                if updated != "updated":
                    raise AssertionError("Runtime role UPDATE did not persist.")
                runtime.execute(
                    sql.SQL("DELETE FROM public.{} WHERE id = %s").format(sql.Identifier(table)),
                    (inserted,),
                )

            create_denied = False
            try:
                with psycopg.connect(runtime_url) as runtime:
                    runtime.execute(
                        sql.SQL("CREATE TABLE public.{} (id INTEGER)").format(sql.Identifier(forbidden_table))
                    )
            except errors.InsufficientPrivilege:
                create_denied = True
            if not create_denied:
                raise AssertionError("Runtime role unexpectedly created a table.")

            alter_denied = False
            try:
                with psycopg.connect(runtime_url) as runtime:
                    runtime.execute(
                        sql.SQL("ALTER TABLE public.{} ADD COLUMN forbidden INTEGER").format(sql.Identifier(table))
                    )
            except errors.InsufficientPrivilege:
                alter_denied = True
            if not alter_denied:
                raise AssertionError("Runtime role unexpectedly altered a table.")

            # Match the backup utility's use of pg_dump with the runtime URL.
            with tempfile.TemporaryDirectory(prefix="vetmed-runtime-pg-dump-") as temp:
                dump_path = Path(temp) / "runtime-role.dump"
                env = os.environ.copy()
                env["PGPASSWORD"] = password
                args = [pg_dump]
                if parsed.host:
                    args += ["--host", parsed.host]
                if parsed.port:
                    args += ["--port", str(parsed.port)]
                args += [
                    "--username", role,
                    "--dbname", parsed.database,
                    "--format=custom",
                    "--no-owner",
                    "--file", str(dump_path),
                ]
                query = dict(parsed.query)
                if query.get("sslmode"):
                    env["PGSSLMODE"] = str(query["sslmode"])
                result = subprocess.run(args, env=env, capture_output=True, text=True, timeout=180)
                if result.returncode != 0 or not dump_path.is_file() or dump_path.stat().st_size == 0:
                    raise AssertionError(
                        "pg_dump failed with the restricted runtime role: "
                        + (result.stderr[-2000:] or f"exit {result.returncode}")
                    )

        finally:
            # This role and table exist only in the disposable CI database.
            admin.execute(sql.SQL("DROP TABLE IF EXISTS public.{}").format(sql.Identifier(table)))
            admin.execute(sql.SQL("DROP TABLE IF EXISTS public.{}").format(sql.Identifier(forbidden_table)))
            admin.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
            admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))

    print("PostgreSQL 17 runtime role: PASS (SELECT/INSERT/UPDATE/DELETE allowed)")
    print("PostgreSQL 17 runtime role: PASS (CREATE TABLE and ALTER TABLE denied)")
    print("PostgreSQL 17 RLS bypass: PASS (backend can read policy-protected application rows)")
    print("PostgreSQL 17 encrypted-backup prerequisite: PASS (pg_dump succeeds with runtime role)")


if __name__ == "__main__":
    main()
