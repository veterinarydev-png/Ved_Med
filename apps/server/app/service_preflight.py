from __future__ import annotations

import argparse
import asyncio
import ssl
import sys
import traceback
from pathlib import Path
import time
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtensionOID
from uvicorn.importer import import_from_string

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



def validate_tls_certificate(certificate_path: Path) -> timedelta:
    """Validate the server leaf certificate validity and required clinic DNS SAN."""
    certificate = x509.load_pem_x509_certificate(certificate_path.read_bytes())
    now = datetime.now(timezone.utc)
    if certificate.not_valid_before_utc > now:
        raise ValueError("The Vet med TLS server certificate is not valid yet")
    if certificate.not_valid_after_utc <= now:
        raise ValueError("The Vet med TLS server certificate has expired; renew it with scripts/renew-lan-server-certificate.ps1")

    root_path = certificate_path.parent / "vetmed-root-ca.crt.pem"
    if not root_path.is_file():
        raise FileNotFoundError(f"The Vet med clinic root CA certificate is missing: {root_path}")
    root_certificate = x509.load_pem_x509_certificate(root_path.read_bytes())
    if root_certificate.not_valid_before_utc > now or root_certificate.not_valid_after_utc <= now:
        raise ValueError("The Vet med clinic root CA certificate is outside its validity period; deliberate CA rotation and client re-join are required")
    if certificate.issuer != root_certificate.subject:
        raise ValueError("The Vet med TLS server certificate was not issued by the configured clinic root CA")
    try:
        root_certificate.public_key().verify(
            certificate.signature,
            certificate.tbs_certificate_bytes,
            ec.ECDSA(certificate.signature_hash_algorithm),
        )
    except (InvalidSignature, TypeError, ValueError) as exc:
        raise ValueError("The Vet med TLS server certificate signature does not match the configured clinic root CA") from exc

    try:
        root_subject_key_identifier = root_certificate.extensions.get_extension_for_oid(
            ExtensionOID.SUBJECT_KEY_IDENTIFIER
        ).value
    except x509.ExtensionNotFound as exc:
        raise ValueError(
            "The Vet med clinic root CA is missing a Subject Key Identifier. "
            "This legacy CA requires deliberate rotation and client re-join before HTTPS can be used."
        ) from exc
    try:
        leaf_subject_key_identifier = certificate.extensions.get_extension_for_oid(
            ExtensionOID.SUBJECT_KEY_IDENTIFIER
        ).value
    except x509.ExtensionNotFound as exc:
        raise ValueError(
            "The Vet med TLS server certificate is missing a Subject Key Identifier; renew the server certificate."
        ) from exc
    try:
        authority_key_identifier = certificate.extensions.get_extension_for_oid(
            ExtensionOID.AUTHORITY_KEY_IDENTIFIER
        ).value
    except x509.ExtensionNotFound as exc:
        raise ValueError(
            "The Vet med TLS server certificate is missing an Authority Key Identifier; renew the server certificate."
        ) from exc
    if authority_key_identifier.key_identifier != root_subject_key_identifier.digest:
        raise ValueError(
            "The Vet med TLS server certificate Authority Key Identifier does not match the configured clinic root CA."
        )
    if not leaf_subject_key_identifier.digest:
        raise ValueError("The Vet med TLS server certificate has an empty Subject Key Identifier.")

    san = certificate.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME).value
    if "vetmed.local" not in san.get_values_for_type(x509.DNSName):
        raise ValueError("The Vet med TLS server certificate is missing the required vetmed.local DNS SAN")

    remaining = certificate.not_valid_after_utc - now
    if remaining <= timedelta(days=30):
        print(
            f"WARNING: Vet med TLS server certificate expires in {remaining.days} days. "
            "Renew it with scripts/renew-lan-server-certificate.ps1.",
            file=sys.stderr,
            flush=True,
        )
    return remaining


def validate_runtime(tls_cert: Path | None, tls_key: Path | None) -> int:
    """Fail before launching Uvicorn if the ASGI app or its TLS pair cannot load."""
    try:
        application = import_from_string("app.main:app")
        if not callable(application):
            raise TypeError("app.main:app did not resolve to a callable ASGI application")
        print("ASGI application import succeeded.", flush=True)

        async def exercise_startup_lifespan() -> None:
            async with application.router.lifespan_context(application):
                pass

        asyncio.run(exercise_startup_lifespan())
        print("ASGI startup lifespan succeeded.", flush=True)

        if (tls_cert is None) != (tls_key is None):
            raise ValueError("TLS certificate and private key must be supplied together")
        if tls_cert is not None and tls_key is not None:
            validate_tls_certificate(tls_cert)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(certfile=str(tls_cert), keyfile=str(tls_key))
            print("TLS certificate and private key loaded successfully.", flush=True)
        else:
            print("No TLS pair supplied; runtime validation is loopback-only.", flush=True)
        return 0
    except Exception:
        traceback.print_exc()
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Vet med Windows API startup checks")
    commands = parser.add_subparsers(dest="command", required=True)
    wait_command = commands.add_parser("wait-for-db", help="wait for PostgreSQL connectivity")
    wait_command.add_argument("--interval-seconds", type=float, default=5.0)
    commands.add_parser("verify-schema", help="verify Alembic schema heads")
    runtime_command = commands.add_parser(
        "validate-runtime",
        help="import the production ASGI application and validate its TLS certificate/key pair",
    )
    runtime_command.add_argument("--tls-cert", type=Path)
    runtime_command.add_argument("--tls-key", type=Path)
    args = parser.parse_args()

    if args.command == "wait-for-db":
        if args.interval_seconds <= 0:
            parser.error("--interval-seconds must be greater than zero")
        return wait_for_database(args.interval_seconds)
    if args.command == "verify-schema":
        return verify_schema()
    if args.command == "validate-runtime":
        return validate_runtime(args.tls_cert, args.tls_key)
    parser.error(f"unsupported command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
