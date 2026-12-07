from __future__ import annotations

import ssl
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.tls import create_certificates, renew_server_certificate


def test_server_certificate_renewal_preserves_ca_and_updates_leaf_san(tmp_path: Path):
    cert_dir = tmp_path / "certs"
    create_certificates(cert_dir, "vetmed.local", "192.168.1.10")
    root_cert_before = (cert_dir / "vetmed-root-ca.crt.pem").read_bytes()
    root_key_before = (cert_dir / "vetmed-root-ca.key.pem").read_bytes()
    old_leaf = x509.load_pem_x509_certificate((cert_dir / "vetmed-server.crt.pem").read_bytes())

    renew_server_certificate(cert_dir, "vetmed.local", "192.168.1.25")

    assert (cert_dir / "vetmed-root-ca.crt.pem").read_bytes() == root_cert_before
    assert (cert_dir / "vetmed-root-ca.key.pem").read_bytes() == root_key_before

    root = x509.load_pem_x509_certificate(root_cert_before)
    renewed_leaf = x509.load_pem_x509_certificate((cert_dir / "vetmed-server.crt.pem").read_bytes())
    assert renewed_leaf.serial_number != old_leaf.serial_number
    assert renewed_leaf.issuer == root.subject
    assert renewed_leaf.not_valid_after_utc > datetime.now(timezone.utc)
    san = renewed_leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert san.get_values_for_type(x509.DNSName) == ["vetmed.local"]
    assert "192.168.1.25" in [str(item) for item in san.get_values_for_type(x509.IPAddress)]

    root.public_key().verify(
        renewed_leaf.signature,
        renewed_leaf.tbs_certificate_bytes,
        ec.ECDSA(renewed_leaf.signature_hash_algorithm),
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(
        certfile=str(cert_dir / "vetmed-server.crt.pem"),
        keyfile=str(cert_dir / "vetmed-server.key.pem"),
    )


def test_server_certificate_renewal_rejects_mismatched_ca_key_without_changing_leaf(tmp_path: Path):
    cert_dir = tmp_path / "certs"
    create_certificates(cert_dir, "vetmed.local", "192.168.1.10")
    old_leaf = (cert_dir / "vetmed-server.crt.pem").read_bytes()
    old_key = (cert_dir / "vetmed-server.key.pem").read_bytes()

    unrelated_key = ec.generate_private_key(ec.SECP384R1())
    (cert_dir / "vetmed-root-ca.key.pem").write_bytes(
        unrelated_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )

    with pytest.raises(ValueError, match="does not match"):
        renew_server_certificate(cert_dir, "vetmed.local", "192.168.1.25")

    assert (cert_dir / "vetmed-server.crt.pem").read_bytes() == old_leaf
    assert (cert_dir / "vetmed-server.key.pem").read_bytes() == old_key


def test_server_certificate_renewal_requires_existing_complete_ca_and_leaf_pair(tmp_path: Path):
    cert_dir = tmp_path / "certs"
    cert_dir.mkdir()
    with pytest.raises(FileNotFoundError, match="Required clinic certificate file"):
        renew_server_certificate(cert_dir, "vetmed.local", "192.168.1.10")
