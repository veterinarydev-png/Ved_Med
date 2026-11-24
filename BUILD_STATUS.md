# Vet med — Build & Acceptance Status

Source version: `0.4.20` candidate | Snapshot: 24 November 2026  
Repository: `veterinarydev-png/Ved_Med` | Default branch: `main`

## Current Git state

- PR #5 — reproducible desktop npm lockfile: merged.
- PR #8 — PostgreSQL 17 migration/ledger fixes, encrypted PostgreSQL backup/restore acceptance, and inventory item editing/deactivation: merged.
- PR #10 — physical stocktake reconciliation: merged as `0.4.18`; workflow run #77 passed backend, PostgreSQL 17, FEFO concurrency, encrypted backup/restore and Windows installer smoke checks.
- PR #11 — supplier returns and credit notes: merged as `0.4.19`; workflow run #86 passed backend, PostgreSQL 17, FEFO concurrency, encrypted backup/restore and Windows NSIS install/launch/uninstall checks.
- Current development branch: `phase-8/supplier-credit-settlement`; candidate version `0.4.20`. It adds supplier credit-note partial/full settlement into the EGP cashbook and closes two automated-review findings around supplier-return audit visibility and DB-level snapshot immutability. Fresh CI is required before merge.
- Latest published Windows release remains [Vet med v0.4.17](https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.17). Versions `0.4.18`, `0.4.19` and `0.4.20` are source versions, not published releases.

## Implemented product scope

- Clinical: owners, pets, visits, medical history, vitals, diagnoses, prescriptions, vaccinations, diagnostics, procedures, anesthesia and monitoring, hospitalization, follow-ups and attachments.
- Identity and permissions: Argon2id password hashing, expiring/revocable sessions, login throttling and per-user module/action permissions enforced by the API.
- Audit: hash-chained audit events; database triggers reject ordinary mutation of protected event and ledger tables. Audit visibility is also filtered by the source module's view permission.
- Finance: EGP invoices, discounts, partial payments/refunds, expenses, opening balance and append-only cashbook.
- Inventory: SKU catalogue editing/deactivation, supplier batch receipts, lot/expiry tracking, FEFO dispensing, adjustments, physical stocktake with stale-count protection, supplier returns and credit notes.
- Supplier-credit collection in the `0.4.20` candidate: partial/full collections, per-receipt cashbook income, remaining-credit checks and append-only settlement history.
- Backup: in-app encrypted backup creation/listing/verification; destructive restore remains an offline maintenance operation.
- Desktop: Arabic-first RTL React/TypeScript application packaged with Tauri 2 for Windows NSIS.

## Verified CI evidence

### Version 0.4.18 — workflow run #77

[Run #77](https://github.com/veterinarydev-png/Ved_Med/actions/runs/45351148876) passed:
- Backend API tests and SQLite migration smoke test.
- PostgreSQL 17 migrations and append-only ledger checks.
- Concurrent FEFO issue: two simultaneous 7-unit requests against 10 units produced one success and one conflict; 3 units remained.
- Encrypted PostgreSQL database + attachment backup/restore, including wrong-passphrase rejection, byte-for-byte attachment restore, restoration of deleted clinical data, removal of post-snapshot data and audit-chain verification.
- Windows x64 NSIS build and automated install/launch/uninstall smoke test.

### Version 0.4.19 — workflow run #86

[Run #86](https://github.com/veterinarydev-png/Ved_Med/actions/runs/45355189428) passed the same backend, PostgreSQL 17, FEFO, backup/restore and Windows installer gates after adding supplier returns. This verifies the merged `0.4.19` baseline, not the new `0.4.20` settlement work.

### Version 0.4.20 — not yet accepted

The settlement feature and security hardening have been committed on `phase-8/supplier-credit-settlement`. It is not declared complete until a fresh workflow passes:
- API tests for partial/full supplier-credit collection, overcollection rejection, finance permissions, cashbook accounting and settlement immutability.
- SQLite migration through `0011_supplier_credit_settlements`.
- PostgreSQL 17 migration through `0011_supplier_credit_settlements` and 15 rejected UPDATE/DELETE attempts across seven protected ledgers/snapshots.
- Existing FEFO concurrency and encrypted PostgreSQL backup/restore checks against the new Alembic head, including restoration of supplier credit notes, partial settlements and related cashbook entries.
- Windows typecheck, NSIS build, and installer install/launch/uninstall smoke test.

## Remaining manual clinic acceptance

CI runs are not a live clinic pilot. Before real patient or financial data is entered, the clinic must still validate:
- PostgreSQL staging migration and restore using the actual database and attachment layout, with separate physical backup media.
- Two or more client PCs over the actual LAN, including concurrent clinical/finance/inventory transactions and restart/network recovery.
- Windows service account, Task Scheduler, TLS certificate trust, firewall scope and filesystem ACLs on clinic hardware.
- Role isolation with real staff accounts, clinical/financial acceptance, printer/PDF output and clinic-owner approval.
- Backup retention/rotation, an off-site copy and recovery-point objectives.
- Code signing/SmartScreen reputation and legal/privacy/retention obligations.

## Remaining product features

Not implemented as complete workflows: package-unit conversions, automatic invoice-line creation from inventory sale prices, Google sign-in, phone OTP and cloud sync. Destructive restore is intentionally offline-only; server installation/configuration and LAN TLS/firewall setup remain operator-script workflows.

**Production decision: not certified. Use dummy data only until the manual clinic acceptance gates pass.**
