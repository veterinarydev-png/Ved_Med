from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv("VETMED_DATA_DIR", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.getenv("VETMED_DATABASE_URL", f"sqlite:///{DATA_DIR / 'vetmed_dev.db'}")
_backup_dir_value = os.getenv("VETMED_BACKUP_DIR", "").strip()
BACKUP_DIR_CONFIGURED = bool(_backup_dir_value)
if _backup_dir_value:
    _backup_path = Path(_backup_dir_value).expanduser()
    BACKUP_DIR = _backup_path if _backup_path.is_absolute() else (BASE_DIR / _backup_path).resolve()
else:
    # Shown for setup guidance only. API writes are disabled until an operator
    # explicitly configures a dedicated backup destination in the server .env.
    BACKUP_DIR = DATA_DIR / "backups"
SESSION_TTL_HOURS = int(os.getenv("VETMED_SESSION_TTL_HOURS", "12"))
BOOTSTRAP_TOKEN_FILE = Path(os.getenv("VETMED_BOOTSTRAP_TOKEN_FILE", DATA_DIR / "bootstrap.token"))
BOOTSTRAP_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
APP_ENV = os.getenv("VETMED_ENV", "development").strip().lower() or "development"
if APP_ENV not in {"development", "production", "test"}:
    raise RuntimeError("VETMED_ENV must be one of: development, production, test")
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
        "permissions", "audit", "backups", "reports", "clinic",
    )
    for action in (("view", "create", "verify", "manage") if module == "backups" else ("view", "create", "edit", "delete", "export", "print", "manage"))
]
DEFAULT_USER_VIEW_PERMISSIONS = {
    "owners.view", "pets.view", "medical_history.view", "visits.view",
    "vitals.view", "diagnoses.view", "prescriptions.view", "vaccinations.view", "anesthesia.view",
    "diagnostics.view", "procedures.view", "hospitalization.view", "followups.view",
    "attachments.view", "reports.view",
}
