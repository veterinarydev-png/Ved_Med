# Vet med 0.4.12 source and release manifest

Included in the source package:
- Tauri 2 + React/TypeScript Windows desktop client.
- FastAPI/PostgreSQL server source and seven Alembic revisions.
- Granular access control, audit logging, clinical record workflows, finance, attachments and encrypted backup/restore code.
- One-click Windows desktop build script, double-click CMD launcher and shared build gate.
- GitHub Actions backend-test, migration-smoke and Windows NSIS release workflow.
- LAN/TLS, Windows startup-task, backup and restore PowerShell scripts.

Version identifiers aligned at `0.4.12`: desktop package, Tauri config, Rust package and API metadata.

The release ZIP intentionally excludes `apps/server/data/`, local SQLite databases, uploads, bootstrap tokens, certificates, private keys, `.env` files and backup archives. The server creates a fresh data directory and one-time bootstrap token at first startup. Never copy development data or a bootstrap token into a release package.

## EGP-only finance

The settings screen no longer offers foreign currencies. API validation and database checks enforce EGP. Migration `0007_egyptian_pound_only` aborts without relabeling any old non-EGP invoice snapshot; a documented conversion/reconciliation is required before retrying.

## Important release status

This is a source package, not a certified clinic release. The 53 backend tests, Python compile, fresh SQLite migration through `0007_egyptian_pound_only`, and EGP/legacy-currency migration guards have passed in the present workspace. npm/Vite/Tauri packaging, PostgreSQL production deployment, Windows startup tasks, LAN/TLS, multiple-PC concurrency and a physical backup/restore drill have not been accepted here.

The generated NSIS installer is a desktop client only. The clinic API and PostgreSQL must be installed on a separate server PC and verified before real patient data is entered.
