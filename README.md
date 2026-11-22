# Vet med

Windows veterinary clinic management system built with Tauri 2, React, TypeScript, FastAPI, SQLAlchemy, Alembic, and PostgreSQL.

## Repository status

- Project source baseline: 0.4.11
- Backend baseline tests: 53 passed
- Python compile check: passed
- Release-version consistency check: passed
- Fresh SQLite migration smoke test: passed through Alembic head `0006_invoice_clinic_snapshot`
- Frontend dependency installation, TypeScript check, desktop build, and Windows installer: pending verification

**Important:** the GitHub repository bootstrap is in place, but the complete application source has not yet been imported. The clean source archive is prepared separately and must be added to the repository root as `Vet_med_0.4.11_baseline.tar.xz`. The import workflow then expands it into the tracked project tree. Do not treat this repository as the complete application until that import commit appears.

## Architecture

- `apps/desktop`: React, TypeScript, Vite, Tauri 2
- `apps/server`: FastAPI, SQLAlchemy, Alembic
- `scripts`: Windows setup, LAN, TLS, backup, restore, and build helpers
- `docs`: user, security, and review documentation

The source import workflow verifies the archive SHA-256 before extraction. Runtime databases, bootstrap tokens, local uploads, private keys, environment files, and backups are excluded from the source snapshot.
