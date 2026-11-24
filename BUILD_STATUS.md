# Vet med — Build & Acceptance Status

Source version: `0.4.17` candidate | Snapshot: 23 November 2026  
Repository: `veterinarydev-png/Ved_Med` | Default branch: `main`

## Current Git state

- `main` includes the inventory increment (PR #3) and backup-management/recovery increment (PR #4).
- PR #5 — [desktop npm lockfile](https://github.com/veterinarydev-png/Ved_Med/pull/5): open, Draft. Its CI run `45265614442` passed the 81-test backend suite, Python compilation, release-version consistency, SQLite migration through `0009_inventory_stock`, TypeScript/Vite build, NSIS packaging and Windows install/launch/uninstall smoke test. It adds `apps/desktop/package-lock.json`; it has not yet been merged.
- PR #6 — [PostgreSQL 17 acceptance gate](https://github.com/veterinarydev-png/Ved_Med/pull/6): open, Draft. It corrects PostgreSQL trigger-function quoting in migrations 0008/0009 and adds a PostgreSQL 17 service job. Its latest workflow run is pending; no PostgreSQL pass is claimed yet.
- Latest published Windows installer: [GitHub Release v0.4.14](https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.14). PR installer builds are not published as Releases.

## Verified capabilities in the source

- Clinical records: owners, pets, visits, medical history, vitals, diagnoses, prescriptions, vaccinations, diagnostics, procedures, anesthesia and monitoring, hospitalization, follow-ups and attachments.
- Access control: per-user module/action permissions enforced by the API, session expiry/revocation, login throttling and an append-only audit trail.
- Finance: EGP-only invoices, discounts, payments/refunds, expenses, one-time opening balance and append-only cashbook.
- Inventory: SKU catalogue, batch receipts, lot/expiry tracking, FEFO dispensing and controlled stock adjustments.
- Backup: encrypted database + attachment backup creation, listing and integrity verification in-app; destructive restore remains an offline maintenance procedure.
- Desktop client: Arabic-first RTL React/TypeScript UI packaged by Tauri 2 for Windows NSIS.

## CI evidence and its boundary

### SQLite/backend + Windows
Run `45265614442` on PR #5 completed successfully:
- **81 backend tests passed** (one Starlette/httpx deprecation warning).
- Python compilation and release-version consistency passed.
- Fresh SQLite Alembic migration reached `0009_inventory_stock`.
- TypeScript and Vite production build passed.
- Windows x64 NSIS installer built and automated install/launch/uninstall smoke test passed.
- Release publishing was skipped because this run was triggered by a Pull Request.

Run `45234568760` for the merged backup/recovery increment also passed the backend tests and Windows installer smoke checks.

### PostgreSQL 17
- The current `main` branch has not yet passed an end-to-end PostgreSQL 17 migration/trigger gate.
- PR #6 adds a PostgreSQL 17 service container, runs the full Alembic chain to `0009_inventory_stock`, and exercises actual UPDATE/DELETE attempts against four protected ledgers. The probe transaction is rolled back.
- Until that job passes, PostgreSQL production migration remains unverified.
- Even a passing CI migration/trigger job will not prove backup restoration, concurrency under clinic load, or a successful real clinic deployment.

## Not accepted for production

- PostgreSQL 17 staging database migration, backup/restore and rollback drill using a real database and attachment set.
- Multi-device LAN operation, simultaneous invoice/stock transactions, FEFO contention and restart/network recovery.
- Windows server setup, TLS certificate trust, firewall scope, service account ACLs and Task Scheduler operation on clinic hardware.
- Full role-based clinic workflow E2E, clinician/accounting review, physical printer acceptance and controlled clinic pilot.
- Automated backup scheduling, retention/rotation, second-site/cloud replication and restore-point management.
- Inventory item editing/deactivation, supplier returns/credit notes, package-unit conversions, full stocktake and sale-price invoice automation.
- Google sign-in, phone OTP, cloud sync, branded PDF templates, English/LTR localization and code signing/SmartScreen validation.

## Production decision

**Not production-certified. Use dummy data only.** Do not enter live patient or financial records until PostgreSQL 17, backup/restore, LAN/TLS, multi-client concurrency, permission isolation and clinic-pilot acceptance have been independently completed.

## Next work sequence

1. Complete PR #5 lockfile checks and merge.
2. Complete PR #6 PostgreSQL 17 migration + append-only trigger checks; fix any issues found.
3. Run a staging PostgreSQL backup/restore + rollback drill with database and attachments.
4. Test multi-client LAN operation, concurrent finance/inventory writes and service restart recovery.
5. Complete clinical/financial E2E, physical printer checks and controlled clinic pilot.
6. Publish a signed release only after all acceptance gates pass.
