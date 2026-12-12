> **Historical record — 22 November 2026.** This file documents the 0.4.11 baseline only. Its test counts, migration head, repository-import status and open items are not the current project status. For current status, use [BUILD_STATUS.md](../BUILD_STATUS.md).

# Baseline status — 0.4.11

Date: 2026-11-22

## Verified on the working source tree

- Backend test suite: 53 passed.
- Python compile check: passed.
- Project release-version consistency check: passed; all declared versions are 0.4.11.
- Fresh SQLite Alembic migration smoke test: passed; current head is `0006_invoice_clinic_snapshot`.
- Clean source snapshot generated and reviewed for runtime/secret exclusions.

## Not verified yet

- Frontend npm dependency installation and TypeScript check.
- Tauri desktop production build.
- Windows 10/11 installer build and clean-machine install.
- PostgreSQL multi-client LAN tests.
- Full backup/restore acceptance test on a second machine.
- End-to-end role/permission matrix.
- Production security review under the actual clinic deployment configuration.

## GitHub import state

The GitHub repository contains the initial README and source-import workflow. The complete source tree is **not yet imported**. The next import artifact must be placed at repository root as:

`Vet_med_0.4.11_baseline.tar.xz`

Expected SHA-256:

`2643b737683b4c98ecc4b7e42c91cc1670fac64109285be327dec00581beb35c`

The workflow `.github/workflows/expand-source-snapshot.yml` verifies this hash, safely extracts the source snapshot, and commits the application tree. Do not consider source import complete until the resulting `chore: import Vet med 0.4.11 source baseline` commit exists and its files can be fetched from GitHub.

## Snapshot hygiene

The prepared archive excludes local SQLite databases, bootstrap tokens, upload fixtures, private keys/certificates, environment files, backups, dependency caches, and generated build outputs.
