from __future__ import annotations

import argparse
import ipaddress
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a private clinic CA and HTTPS server certificate")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dns-name", default="vetmed.local")
    parser.add_argument("--server-ip", required=True)
    args = parser.parse_args()
    create_certificates(args.output, args.dns_name, args.server_ip)
    print(f"Certificates written to: {args.output}")
    print("Keep vetmed-root-ca.key.pem on the server only. Copy only vetmed-root-ca.crt.pem to clients.")


if __name__ == "__main__":
    main()
