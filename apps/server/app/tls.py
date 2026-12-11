from __future__ import annotations

import argparse
import ipaddress
import os
import ssl
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def create_certificates(output: Path, dns_name: str, server_ip: str) -> None:
    output.mkdir(parents=True, exist_ok=True)
    ca_key = ec.generate_private_key(ec.SECP384R1())
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Vet med Clinic Root CA")])
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, dns_name)])
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name).issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, key_encipherment=False,
                                     content_commitment=False, data_encipherment=False, key_agreement=False,
                                     crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA384())
    )
    san_items = [x509.DNSName(dns_name), x509.IPAddress(ipaddress.ip_address(server_ip))]
    leaf_cert = (
        x509.CertificateBuilder()
        .subject_name(leaf_name).issuer_name(ca_name)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName(san_items), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=True, key_cert_sign=False,
                                     content_commitment=False, data_encipherment=False, key_agreement=False,
                                     crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(leaf_key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    (output / "vetmed-root-ca.key.pem").write_bytes(ca_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (output / "vetmed-root-ca.crt.pem").write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    (output / "vetmed-server.key.pem").write_bytes(leaf_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (output / "vetmed-server.crt.pem").write_bytes(leaf_cert.public_bytes(serialization.Encoding.PEM))
    for name in ("vetmed-root-ca.key.pem", "vetmed-server.key.pem"):
        try:
            (output / name).chmod(0o600)
        except OSError:
            pass


def renew_server_certificate(output: Path, dns_name: str, server_ip: str) -> None:
    """Renew only the HTTPS leaf certificate while preserving the clinic root CA."""
    output.mkdir(parents=True, exist_ok=True)
    ca_cert_path = output / "vetmed-root-ca.crt.pem"
    ca_key_path = output / "vetmed-root-ca.key.pem"
    leaf_cert_path = output / "vetmed-server.crt.pem"
    leaf_key_path = output / "vetmed-server.key.pem"

    for path in (ca_cert_path, ca_key_path, leaf_cert_path, leaf_key_path):
        if not path.is_file():
            raise FileNotFoundError(f"Required clinic certificate file is missing: {path}")

    ca_cert = x509.load_pem_x509_certificate(ca_cert_path.read_bytes())
    ca_key = serialization.load_pem_private_key(ca_key_path.read_bytes(), password=None)
    now = datetime.now(timezone.utc)

    if ca_cert.subject != ca_cert.issuer:
        raise ValueError("Clinic root certificate is not self-issued")
    constraints = ca_cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    if not constraints.ca:
        raise ValueError("Clinic root certificate is not marked as a CA")
    key_usage = ca_cert.extensions.get_extension_for_class(x509.KeyUsage).value
    if not key_usage.key_cert_sign:
        raise ValueError("Clinic root certificate does not permit certificate signing")
    if ca_cert.not_valid_before_utc > now or ca_cert.not_valid_after_utc <= now:
        raise ValueError("Clinic root certificate is outside its validity period")
    try:
        ca_cert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier)
    except x509.ExtensionNotFound as exc:
        raise ValueError(
            "Clinic root CA is missing a Subject Key Identifier; it predates the strict TLS profile. "
            "Deliberate CA rotation and client re-join are required before server certificate renewal."
        ) from exc

    public_format = serialization.PublicFormat.SubjectPublicKeyInfo
    encoding = serialization.Encoding.DER
    certificate_public_key = ca_cert.public_key().public_bytes(encoding, public_format)
    private_key_public_key = ca_key.public_key().public_bytes(encoding, public_format)
    if certificate_public_key != private_key_public_key:
        raise ValueError("Clinic root CA private key does not match its public certificate")

    ip_address = ipaddress.ip_address(server_ip)
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, dns_name)])
    leaf_cert = (
        x509.CertificateBuilder()
        .subject_name(leaf_name)
        .issuer_name(ca_cert.subject)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=825))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(dns_name), x509.IPAddress(ip_address)]),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=True,
                key_cert_sign=False,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(leaf_key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_cert.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )

    cert_bytes = leaf_cert.public_bytes(serialization.Encoding.PEM)
    key_bytes = leaf_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    temporary_paths: list[Path] = []
    old_cert_bytes = leaf_cert_path.read_bytes()
    old_key_bytes = leaf_key_path.read_bytes()
    try:
        with tempfile.NamedTemporaryFile(prefix=".vetmed-server-cert-", suffix=".tmp", dir=output, delete=False) as cert_temp:
            temporary_cert = Path(cert_temp.name)
            cert_temp.write(cert_bytes)
        temporary_paths.append(temporary_cert)

        with tempfile.NamedTemporaryFile(prefix=".vetmed-server-key-", suffix=".tmp", dir=output, delete=False) as key_temp:
            temporary_key = Path(key_temp.name)
            key_temp.write(key_bytes)
        temporary_paths.append(temporary_key)

        # Validate the staged certificate/key pair before replacing either live file.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certfile=str(temporary_cert), keyfile=str(temporary_key))

        try:
            os.replace(temporary_cert, leaf_cert_path)
            temporary_paths.remove(temporary_cert)
            os.replace(temporary_key, leaf_key_path)
            temporary_paths.remove(temporary_key)
        except Exception:
            # A process-level failure is also covered by the PowerShell wrapper's
            # protected backup. Restore the original pair for ordinary write errors.
            leaf_cert_path.write_bytes(old_cert_bytes)
            leaf_key_path.write_bytes(old_key_bytes)
            raise
    finally:
        for path in temporary_paths:
            path.unlink(missing_ok=True)

    print(f"HTTPS server certificate renewed for {dns_name} ({server_ip}).")
    print("The existing clinic root CA was preserved; joined clients do not need to reinstall CA trust.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate or renew Vet med clinic HTTPS certificates")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dns-name", default="vetmed.local")
    parser.add_argument("--server-ip", required=True)
    parser.add_argument(
        "--renew-server",
        action="store_true",
        help="Renew only the server leaf certificate, preserving the existing clinic root CA",
    )
    args = parser.parse_args()
    if args.renew_server:
        renew_server_certificate(args.output, args.dns_name, args.server_ip)
    else:
        create_certificates(args.output, args.dns_name, args.server_ip)
        print(f"Certificates written to: {args.output}")
        print("Keep vetmed-root-ca.key.pem on the server only. Copy only vetmed-root-ca.crt.pem to clients.")


if __name__ == "__main__":
    main()
