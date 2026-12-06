from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv("VETMED_DATA_DIR", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

def normalize_database_url(value: str) -> str:
    """Select psycopg 3 and require TLS for Supabase PostgreSQL endpoints."""
    if value.startswith("postgres://"):
        value = "postgresql+psycopg://" + value[len("postgres://"):]
    elif value.startswith("postgresql://"):
        value = "postgresql+psycopg://" + value[len("postgresql://"):]

    parsed = urlsplit(value)
    host = (parsed.hostname or "").lower()
    is_supabase = host.endswith(".supabase.co") or host.endswith(".pooler.supabase.com")
    if not is_supabase:
        return value

    query = parse_qsl(parsed.query, keep_blank_values=True)
    ssl_modes = [item.lower() for key, item in query if key.lower() == "sslmode"]
    if not ssl_modes or ssl_modes[-1] not in {"require", "verify-ca", "verify-full"}:
        query = [(key, item) for key, item in query if key.lower() != "sslmode"]
        query.append(("sslmode", "require"))
    return urlunsplit(parsed._replace(query=urlencode(query)))


DATABASE_URL = normalize_database_url(
    os.getenv("VETMED_DATABASE_URL", f"sqlite:///{DATA_DIR / 'vetmed_dev.db'}")
)


def get_migration_database_url() -> str:
    """Use a protected migration credential when supplied; otherwise retain the runtime URL for development/CI."""
    configured = os.getenv("VETMED_MIGRATION_DATABASE_URL") or os.getenv("VETMED_DATABASE_URL")
    return normalize_database_url(configured or f"sqlite:///{DATA_DIR / 'vetmed_dev.db'}")


MIGRATION_DATABASE_URL = get_migration_database_url()
BACKUP_STORAGE_BACKEND = os.getenv("VETMED_BACKUP_STORAGE_BACKEND", "local").strip().lower()
if BACKUP_STORAGE_BACKEND not in {"local", "supabase", "s3", "disabled"}:
    raise RuntimeError("VETMED_BACKUP_STORAGE_BACKEND must be 'local', 'supabase', 's3', or 'disabled'")
BACKUP_SUPABASE_BUCKET = os.getenv(
    "VETMED_BACKUP_SUPABASE_BUCKET", "vetmed-backup-archives"
).strip()

_backup_dir_value = os.getenv("VETMED_BACKUP_DIR", "").strip()
BACKUP_DIR_CONFIGURED = bool(_backup_dir_value)
if _backup_dir_value:
    _backup_path = Path(_backup_dir_value).expanduser()
    BACKUP_DIR = _backup_path if _backup_path.is_absolute() else (BASE_DIR / _backup_path).resolve()
else:
    # Used only for guidance in Local mode. Cloud deployments may store encrypted
    # backup archives in an S3-compatible bucket instead of an ephemeral disk.
    BACKUP_DIR = DATA_DIR / "backups"

BACKUP_S3_ENDPOINT_URL = os.getenv("VETMED_BACKUP_S3_ENDPOINT_URL", "").strip()
BACKUP_S3_BUCKET = os.getenv("VETMED_BACKUP_S3_BUCKET", "").strip()
BACKUP_S3_ACCESS_KEY_ID = os.getenv("VETMED_BACKUP_S3_ACCESS_KEY_ID", "").strip()
BACKUP_S3_SECRET_ACCESS_KEY = os.getenv("VETMED_BACKUP_S3_SECRET_ACCESS_KEY", "")
BACKUP_S3_REGION = os.getenv("VETMED_BACKUP_S3_REGION", "auto").strip() or "auto"
BACKUP_S3_PREFIX = os.getenv("VETMED_BACKUP_S3_PREFIX", "vetmed-backups").strip()
SESSION_TTL_HOURS = int(os.getenv("VETMED_SESSION_TTL_HOURS", "12"))
BOOTSTRAP_TOKEN_FILE = Path(os.getenv("VETMED_BOOTSTRAP_TOKEN_FILE", DATA_DIR / "bootstrap.token"))
BOOTSTRAP_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
# Optional one-time bootstrap secret for remote cloud deployments. Keep it in the
# hosting provider's secret store; never commit it to the repository.
BOOTSTRAP_TOKEN = os.getenv("VETMED_BOOTSTRAP_TOKEN", "")
if BOOTSTRAP_TOKEN and len(BOOTSTRAP_TOKEN) < 32:
    raise RuntimeError("VETMED_BOOTSTRAP_TOKEN must be at least 32 characters")
SYNC_TRANSPORT_ENABLED = os.getenv("VETMED_SYNC_TRANSPORT_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
APP_ENV = os.getenv("VETMED_ENV", "development")
CLINIC_NAME = os.getenv("VETMED_CLINIC_NAME", "Vet med Veterinary Clinic")
# Financial records are fixed to Egyptian Pound in this edition.
CURRENCY = "EGP"
# Retained only for the historical invoice-currency migration backfill.
LEGACY_CURRENCY = os.getenv("VETMED_CURRENCY", "EGP")

# Permission keys are intentionally granular. A user receives no write or finance
# permission unless an administrator explicitly grants it.
PERMISSION_KEYS = [
    f"{module}.{action}"
    for module in (
        "owners", "pets", "medical_history", "visits", "vitals", "diagnoses",
        "prescriptions", "vaccinations", "diagnostics", "procedures",
        "hospitalization", "followups", "attachments", "anesthesia", "finance", "expenses", "inventory", "users",
        "permissions", "audit", "backups", "reports", "clinic", "sync",
    )
    for action in (("view", "create", "verify", "manage") if module == "backups" else ("view", "create", "edit", "delete", "export", "print", "manage"))
]
DEFAULT_USER_VIEW_PERMISSIONS = {
    "owners.view", "pets.view", "medical_history.view", "visits.view",
    "vitals.view", "diagnoses.view", "prescriptions.view", "vaccinations.view", "anesthesia.view",
    "diagnostics.view", "procedures.view", "hospitalization.view", "followups.view",
    "attachments.view", "reports.view",
}
