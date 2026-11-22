# Vet med

Windows veterinary clinic management system (Tauri + React + FastAPI + PostgreSQL).

## Current baseline

- Project version: 0.4.11
- Source snapshot: [Vet_med_0.4.11_baseline.zip](releases/Vet_med_0.4.11_baseline.zip)
- Backend tests on the working source: 53 passed
- Python compile check: passed
- Release version consistency check: passed
- Frontend TypeScript/build checks: not yet verified in this environment because npm dependencies could not be installed.

The baseline ZIP preserves the complete working source tree as of the initial repository import. The archive's SHA-256 is recorded in `RELEASE_MANIFEST.md`.

## Architecture

- `apps/desktop`: React, TypeScript, Vite, Tauri 2
- `apps/server`: FastAPI, SQLAlchemy, Alembic
- `scripts`: Windows setup, LAN, backup, restore, and build helpers
- `docs`: user, security, and review documentation

See `BUILD_STATUS.md`, `ONE_CLICK_WINDOWS.md`, and `docs/USER_GUIDE_AR.md` for project and operational details.
