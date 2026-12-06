from __future__ import annotations

import argparse
import sys
from pathlib import Path
import time

from sqlalchemy import create_engine, text

from app.config import DATABASE_URL
from app.schema_guard import assert_database_schema_current


def wait_for_database(interval_seconds: float) -> int:
    """Keep the scheduled task alive until PostgreSQL accepts a real connection."""
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    attempt = 0
    try:
        while True:
            attempt += 1
            try:
                with engine.connect() as connection:
                    connection.execute(text("SELECT 1"))
                print("PostgreSQL is ready.", flush=True)
                return 0
            except Exception as exc:
                if attempt == 1 or attempt % 12 == 0:
                    print(
                        f"Waiting for PostgreSQL (attempt {attempt}): {exc}",
                        file=sys.stderr,
                        flush=True,
                    )
                time.sleep(interval_seconds)
    finally:
        engine.dispose()


def verify_schema() -> int:
    """Verify migrations are current without granting the API permission to migrate."""
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            assert_database_schema_current(connection, Path.cwd())
    finally:
        engine.dispose()
    print("Database schema is current.", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Vet med Windows API startup checks")
    commands = parser.add_subparsers(dest="command", required=True)
    wait_command = commands.add_parser("wait-for-db", help="wait for PostgreSQL connectivity")
    wait_command.add_argument("--interval-seconds", type=float, default=5.0)
    commands.add_parser("verify-schema", help="verify Alembic schema heads")
    args = parser.parse_args()

    if args.command == "wait-for-db":
        if args.interval_seconds <= 0:
            parser.error("--interval-seconds must be greater than zero")
        return wait_for_database(args.interval_seconds)
    if args.command == "verify-schema":
        return verify_schema()
    parser.error(f"unsupported command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
