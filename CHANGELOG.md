## 0.4.21 — maintenance status update, 2026-12-11 (source candidate; not released)

- Primary source maintenance commit `53cbf68bb456688c1a9746b190d2de67b90bb4cf` includes backup, TLS, service-preflight and Windows first-run/acceptance-script hardening.
- Added explicit Windows LAN client acceptance and reboot/recovery acceptance scripts.
- Removed obsolete GitLab CI configuration and the primary repository's Actions workflow files; the designated CI test mirror remains `inkstick339-spec/Test2_ved_med`.
- Test mirror Windows release Workflow #22 completed with 7/7 jobs on copied-source head `4c399cebea4ea1b6cc9711066ec2062a57f416212f45b6a292dd4b42bf7c134f`. This SHA differs from the primary source commit, so exact-head primary validation is still required.
- `v0.4.20` remains the latest published installer. `0.4.21` has not been released and is not production-approved.
- Real two-PC LAN, Windows restart/recovery, separate-destination restore, printer/PDF, signing and clinic-owner acceptance remain open.

## 0.4.21 — 2026-12-09 (source candidate; not released)

- Merged PR #14: invoice drafts can select an active inventory catalogue item and copy its description and permitted default sale price; stock is not deducted by selection.
- Merged PR #15: permission-checked in-app preview for JPEG, PNG, WebP, GIF and PDF medical attachments, including stale-request protection when switching patients and object-URL cleanup.
- Locked authentication to administrator-provisioned username/password accounts; phone and email remain contact fields only. No public registration, phone OTP or Google sign-in.
- Added a separate Linux frontend typecheck/build gate and changed production release publishing to run only from a matching version tag.
- Bumped desktop, Tauri, Rust and FastAPI version metadata to 0.4.21.
- Merged package-unit conversions with versioned base-unit factors, historical batch snapshots, server-side receipt conversion and cumulative supplier-return rounding. These changes are not included in the published `v0.4.20` installer.
- Merged Local V1 PR #26 into the primary `main` source line. The Windows first-run/server setup and employee-PC join flows remain pending clean-Windows acceptance.
- Fixed the one-click Windows installer so Winget receives the assembled `$WingetArguments` array rather than the automatic `$Args` variable.
- Removed the obsolete GitLab CI configuration. The primary repository intentionally has no GitHub Actions workflows; the secondary repository is the designated CI test target.
- Updated README and build-status documentation to reflect the merged Local V1 source, the unreleased `0.4.21` candidate and the secondary-repository test policy.
- Added authentication regression tests for casing-independent login throttling, password-change session revocation and the concurrent old-password-login/password-rotation race.
- These changes have not yet been validated by a fresh CI run or security rescan; `v0.4.20` remains the latest published Windows installer.

## 0.4.20 — 2026-11-26 (released)

- Added supplier credit-note settlement with partial and full collections. Actual money received is recorded as EGP income in the existing append-only cashbook; merely issuing a supplier credit note does not affect cash.
- Added batch/credit-note row locking, outstanding-credit calculation, overcollection rejection and settlement history protected by `finance.view` / `finance.create`.
- Added an immutable supplier-credit settlement ledger and PostgreSQL/SQLite UPDATE/DELETE guards.
- Hardened supplier-return records: source header fields and line snapshots reject direct database mutation; only valid settlement-state transitions are allowed. Inventory audit viewers can see supplier-return events.
- Added API, SQLite migration, PostgreSQL 17 schema/append-only and Windows desktop UI coverage; advanced desktop, lockfile, Tauri, Rust and FastAPI metadata to 0.4.20.

## 0.4.19 — 2026-11-24 (candidate)

- Added permission-gated supplier returns linked to the original supplier and stock batches.
- Added immutable supplier return documents and line snapshots, supplier credit-note references, and estimated credit values based on batch purchase cost.
- Returns lock batch rows, reject wrong-supplier or excessive returns, reduce stock through append-only adjustment movements, and write audit-chain events.
- Supplier credit notes are not treated as cash income; the cashbook remains unchanged until funds are actually received.
- Added desktop return workflow, supplier-return history, and API tests for authorization, source supplier matching, quantity validation, stock balances and audit integrity.
- Added Alembic migration 0010_supplier_returns and aligned desktop, Tauri, Rust and FastAPI versions to 0.4.19.

## 0.4.18 — 2026-11-24 (candidate)

- Added PostgreSQL 17 release acceptance for migrations through Alembic head `0009_inventory_stock`, including rejection of ordinary UPDATE/DELETE attempts against protected ledgers.
- Added concurrent FEFO dispensing acceptance so simultaneous prescription issues cannot overspend a batch.
- Added encrypted PostgreSQL database + attachment backup/restore acceptance using the production VMBK02 tooling, including manifest/SHA-256 checks, wrong-passphrase rejection, database and byte-for-byte attachment restore, removal of post-snapshot records, and audit-chain verification.
- Added inventory item editing and deactivation with audit history; category and stock unit are protected after historical batches exist.
- Added physical batch stocktake with a row lock, stale-count HTTP 409 guard, recorded stock adjustments/movements, audit events and expired-batch exclusion from FEFO stock.
- Added a reproducible npm dependency lockfile and locked dependency installation for Windows packaging.
- Advanced desktop, Tauri, Rust and FastAPI version identifiers to `0.4.18`.

## 0.4.17 — 2026-11-23

- Added a permission-gated Arabic backup workspace to create encrypted database + attachment backups, list backup files and verify their passphrase, manifest and SHA-256 integrity.
- Added explicit server-side backup destination configuration via `VETMED_BACKUP_DIR`; production requires a separate filesystem and backup creation fails closed when the configured drive/folder is missing instead of silently falling back to the application disk.
- Added API audit events for backup creation and verification, with separate `backups.view/create/verify` permissions.
- Strengthened restore preflight: SQLite `PRAGMA integrity_check` and PostgreSQL `pg_restore --list` run before replacing live files; SQLite WAL is checkpointed and DB replacement is atomic; attachment rollback staging is safe across volumes; PostgreSQL restore/rollback stop on first error. If an automatic rollback fails, the tool attempts to preserve an encrypted pre-restore recovery archive with the database and attachments.
- Added encrypted backup, API permission (including separate `backups.verify`), wrong-passphrase, path-traversal, same-volume rejection, read-only verification, SQLite database + attachment restore-drill and encrypted rollback-recovery failure tests.
- Updated the Windows API Task Scheduler installer to prepare the external backup folder for the LocalSystem service account and resolve relative backup paths consistently.
- Kept production restore as an offline maintenance operation requiring the API to be stopped; no destructive in-session restore endpoint is exposed.
- Advanced desktop, Tauri, Rust and FastAPI version identifiers to `0.4.17`.

## 0.4.16 — 2026-11-23

- Added inventory items for medications, vaccines, consumables and equipment with SKU, stock unit, reorder level and reference sale price.
- Added supplier stock receipts with batch/lot, expiry, quantity and unit cost; receipts can be paid immediately or recorded unpaid and settled later.
- Linked paid stock purchases to the existing EGP expense and cashbook ledgers without introducing a second financial source type.
- Added batch stock balances, append-only stock movements, documented inbound/outbound adjustments, low-stock/expiry visibility and protection against editing issued-stock records.
- Added FEFO medicine dispensing from prescription forms and FEFO vaccine dispensing from vaccination records; vaccine administration uses one physical batch so the patient's lot and expiry remain exact.
- Medication/vaccine batches require an expiry date; expired and unknown-expiry medication/vaccine stock is not considered available for automatic dispensing.
- Added an Arabic inventory workspace, optional clinical stock selectors and granular inventory permission checks.
- Advanced desktop, Tauri, Rust and FastAPI version identifiers to `0.4.16`.

