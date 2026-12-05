from __future__ import annotations

import os
from urllib.parse import urlsplit, urlunsplit

from cryptography.fernet import Fernet, InvalidToken


class SyncCredentialKeyUnavailable(RuntimeError):
    """The API has not been provisioned with its protected sync encryption key."""


class SyncCredentialInvalid(ValueError):
    """A sync endpoint or encrypted credential is invalid."""


def _fernet() -> Fernet:
    raw_key = os.getenv("VETMED_SYNC_CREDENTIAL_KEY", "").strip()
    if not raw_key:
        raise SyncCredentialKeyUnavailable(
            "The sync encryption key (VETMED_SYNC_CREDENTIAL_KEY) is not configured."
        )
    try:
        return Fernet(raw_key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise SyncCredentialKeyUnavailable(
            "The configured sync encryption key is invalid."
        ) from exc


def encrypt_outbound_token(token: str) -> str:
    value = token.strip()
    if len(value) < 32 or len(value) > 512:
        raise SyncCredentialInvalid("The remote peer token must contain 32 to 512 characters.")
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_outbound_token(ciphertext: str) -> str:
    try:
        return _fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except SyncCredentialKeyUnavailable:
        raise
    except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError, ValueError) as exc:
        raise SyncCredentialInvalid("The stored remote peer credential cannot be decrypted.") from exc


def normalize_remote_base_url(value: str, *, app_env: str) -> str:
    raw = value.strip()
    try:
        parsed = urlsplit(raw)
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError as exc:
        raise SyncCredentialInvalid("The remote API address or port is invalid.") from exc

    if not hostname:
        raise SyncCredentialInvalid("The remote API address must include a hostname.")
    if parsed.username or parsed.password:
        raise SyncCredentialInvalid("Do not place credentials in the remote API address.")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise SyncCredentialInvalid("Enter only the remote API origin, without a path or query.")
    if parsed.scheme not in {"https", "http"}:
        raise SyncCredentialInvalid("The remote API must use HTTPS.")
    is_loopback = hostname in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and (app_env == "production" or not is_loopback):
        raise SyncCredentialInvalid("Unencrypted HTTP is allowed only for loopback development tests.")
    if port is not None and not 1 <= port <= 65535:
        raise SyncCredentialInvalid("The remote API port is outside the allowed range.")

    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), "", "", "")).rstrip("/")
