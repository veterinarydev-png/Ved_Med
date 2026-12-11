from __future__ import annotations

import socket
import ssl
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from app.tls import create_certificates, renew_server_certificate
from app.service_preflight import validate_tls_certificate


def _assert_python_tls_client_trusts_server_certificate(
    cert_dir: Path,
    server_hostname: str = "vetmed.local",
) -> None:
    """Exercise CA-chain validation for either the clinic DNS name or its LAN IP."""
    root_certificate = cert_dir / "vetmed-root-ca.crt.pem"
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(
        certfile=str(cert_dir / "vetmed-server.crt.pem"),
        keyfile=str(cert_dir / "vetmed-server.key.pem"),
    )
    client_context = ssl.create_default_context(cafile=str(root_certificate))

    listener = socket.socket()
    listener.settimeout(5)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    server_errors: list[Exception] = []

    def serve_one_client() -> None:
        try:
            connection, _ = listener.accept()
            with connection:
                with server_context.wrap_socket(connection, server_side=True) as tls_connection:
                    if tls_connection.recv(1) != b"x":
                        raise AssertionError("TLS client did not complete the certificate-verification probe")
        except Exception as exc:
            server_errors.append(exc)

    server_thread = threading.Thread(target=serve_one_client, daemon=True)
    server_thread.start()
    try:
        with socket.create_connection(listener.getsockname(), timeout=5) as connection:
            with client_context.wrap_socket(connection, server_hostname=server_hostname) as tls_connection:
                tls_connection.sendall(b"x")
    finally:
        server_thread.join(timeout=5)
        listener.close()

    assert not server_thread.is_alive(), "TLS verification server thread did not finish"
    assert not server_errors, f"TLS verification server failed: {server_errors!r}"


def _replace_root_with_legacy_certificate_without_subject_key_identifier(cert_dir: Path) -> None:
    root_path = cert_dir / "vetmed-root-ca.crt.pem"
    root_certificate = x509.load_pem_x509_certificate(root_path.read_bytes())
    root_key = serialization.load_pem_private_key(
        (cert_dir / "vetmed-root-ca.key.pem").read_bytes(),
        password=None,
    )
    now = datetime.now(timezone.utc)
    legacy_root = (
        x509.CertificateBuilder()
        .subject_name(root_certificate.subject)
        .issuer_name(root_certificate.subject)
        .public_key(root_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_cert_sign=True,
                key_encipherment=False,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(root_key, hashes.SHA384())
    )
    root_path.write_bytes(legacy_root.public_bytes(serialization.Encoding.PEM))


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
    root_ski = root.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value
    root_aki = root.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier).value
    leaf_ski = renewed_leaf.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value
    leaf_aki = renewed_leaf.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier).value
    assert root_aki.key_identifier == root_ski.digest
    assert leaf_ski.digest
    assert leaf_aki.key_identifier == root_ski.digest
    _assert_python_tls_client_trusts_server_certificate(cert_dir)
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



def test_generated_certificates_pass_default_python_tls_chain_validation(tmp_path: Path):
    cert_dir = tmp_path / "certs"
    create_certificates(cert_dir, "vetmed.local", "192.168.1.10")

    root = x509.load_pem_x509_certificate((cert_dir / "vetmed-root-ca.crt.pem").read_bytes())
    leaf = x509.load_pem_x509_certificate((cert_dir / "vetmed-server.crt.pem").read_bytes())
    root_ski = root.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value
    root_aki = root.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier).value
    leaf_aki = leaf.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier).value

    assert root_aki.key_identifier == root_ski.digest
    assert leaf_aki.key_identifier == root_ski.digest
    san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert san.get_values_for_type(x509.DNSName) == ["vetmed.local"]
    assert "192.168.1.10" in [str(item) for item in san.get_values_for_type(x509.IPAddress)]
    _assert_python_tls_client_trusts_server_certificate(cert_dir, "vetmed.local")
    _assert_python_tls_client_trusts_server_certificate(cert_dir, "192.168.1.10")


def test_service_preflight_accepts_valid_clinic_leaf_certificate(tmp_path: Path):
    cert_dir = tmp_path / "certs"
    create_certificates(cert_dir, "vetmed.local", "192.168.1.10")

    remaining = validate_tls_certificate(cert_dir / "vetmed-server.crt.pem")

    assert remaining > timedelta(days=800)


def test_service_preflight_and_renewal_reject_legacy_ca_without_subject_key_identifier(tmp_path: Path):
    cert_dir = tmp_path / "certs"
    create_certificates(cert_dir, "vetmed.local", "192.168.1.10")
    leaf_path = cert_dir / "vetmed-server.crt.pem"
    key_path = cert_dir / "vetmed-server.key.pem"
    old_leaf = leaf_path.read_bytes()
    old_key = key_path.read_bytes()

    _replace_root_with_legacy_certificate_without_subject_key_identifier(cert_dir)

    with pytest.raises(ValueError, match="Subject Key Identifier.*deliberate rotation"):
        validate_tls_certificate(leaf_path)
    with pytest.raises(ValueError, match="Subject Key Identifier.*Deliberate CA rotation"):
        renew_server_certificate(cert_dir, "vetmed.local", "192.168.1.25")

    assert leaf_path.read_bytes() == old_leaf
    assert key_path.read_bytes() == old_key


def test_service_preflight_rejects_expired_leaf_certificate(tmp_path: Path, monkeypatch):
    now = datetime.now(timezone.utc)
    fake_san = SimpleNamespace(get_values_for_type=lambda kind: ["vetmed.local"])
    fake_certificate = SimpleNamespace(
        not_valid_before_utc=now - timedelta(days=10),
        not_valid_after_utc=now - timedelta(seconds=1),
        extensions=SimpleNamespace(
            get_extension_for_oid=lambda oid: SimpleNamespace(value=fake_san)
        ),
    )
    monkeypatch.setattr(
        "app.service_preflight.x509.load_pem_x509_certificate",
        lambda data: fake_certificate,
    )
    certificate_path = tmp_path / "expired.crt.pem"
    certificate_path.write_text("test", encoding="ascii")

    with pytest.raises(ValueError, match="has expired"):
        validate_tls_certificate(certificate_path)


def test_service_preflight_rejects_certificate_without_clinic_dns_san(tmp_path: Path):
    cert_dir = tmp_path / "certs"
    create_certificates(cert_dir, "vetmed.local", "192.168.1.10")

    root_certificate = x509.load_pem_x509_certificate(
        (cert_dir / "vetmed-root-ca.crt.pem").read_bytes()
    )
    root_private_key = serialization.load_pem_private_key(
        (cert_dir / "vetmed-root-ca.key.pem").read_bytes(),
        password=None,
    )
    leaf_private_key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    wrong_host_certificate = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "other.local")]))
        .issuer_name(root_certificate.subject)
        .public_key(leaf_private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=100))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("other.local")]),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(leaf_private_key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(root_certificate.public_key()),
            critical=False,
        )
        .sign(root_private_key, hashes.SHA256())
    )
    certificate_path = cert_dir / "wrong-host.crt.pem"
    certificate_path.write_bytes(wrong_host_certificate.public_bytes(serialization.Encoding.PEM))

    with pytest.raises(ValueError, match="missing the required vetmed.local DNS SAN"):
        validate_tls_certificate(certificate_path)
