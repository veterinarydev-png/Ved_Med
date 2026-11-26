# Vet med — Build & Acceptance Status

Source version: `0.4.20` candidate | Snapshot: 26 November 2026  
Repository: `veterinarydev-png/Ved_Med` | Default branch: `main`

## Current Git state

- PR #5 — reproducible desktop npm lockfile: merged.
- PR #8 — PostgreSQL 17 migration/ledger fixes, encrypted PostgreSQL backup/restore acceptance, and inventory item editing/deactivation: merged.
- PR #10 — physical stocktake reconciliation: merged as `0.4.18`; workflow run #77 passed backend, PostgreSQL 17, FEFO concurrency, encrypted backup/restore and Windows installer smoke checks.
- PR #11 — supplier returns and credit notes: merged as `0.4.19`; workflow run #86 passed backend, PostgreSQL 17, FEFO concurrency, encrypted backup/restore and Windows NSIS install/launch/uninstall checks.
- PR #12 — supplier credit settlement (`0.4.20`): the supplier-credit application baseline passed all five CI jobs in Workflow #125. Hardening then added a PostgreSQL 17 customer-invoice payment race test (two concurrent 2.00 EGP payments against a 3.00 EGP invoice must yield one HTTP 200, one HTTP 422, one payment/cashbook row, and 1.00 EGP outstanding). Workflow #131 passed all four Linux/PostgreSQL jobs, including FEFO, supplier-credit, and invoice-payment races, but its Windows build correctly stopped because Rust `tauri 2.12.7` and JavaScript `@tauri-apps/api 2.8.0` had mismatched minor versions. This is fixed on latest PR head `d7589624e0c21fa8e8d1bafb13ba181d7868eaa3`: `@tauri-apps/api 2.12.5`, `@tauri-apps/cli 2.12.6`, regenerated npm lockfile, and committed Cargo lockfile. A new full CI pass on this head is required before merge.

- Latest published Windows release is [Vet med v0.4.19](https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.19). Version `0.4.20` is an unpublished source candidate on PR #12.

## Implemented product scope

- Clinical: owners, pets, visits, medical history, vitals, diagnoses, prescriptions, vaccinations, diagnostics, procedures, anesthesia and monitoring, hospitalization, follow-ups and attachments.
- Identity and permissions: Argon2id password hashing, expiring/revocable sessions, login throttling and per-user module/action permissions enforced by the API.
- Audit: hash-chained audit events; database triggers reject ordinary mutation of protected event and ledger tables. Audit visibility is also filtered by the source module's view permission.
- Finance: EGP invoices, discounts, partial payments/refunds, expenses, opening balance and append-only cashbook.
- Inventory: SKU catalogue editing/deactivation, supplier batch receipts, lot/expiry tracking, FEFO dispensing, adjustments, physical stocktake with stale-count protection, supplier returns and credit notes.
- Supplier-credit collection in the `0.4.20` candidate: partial/full collections, per-receipt cashbook income, remaining-credit checks and append-only settlement history.
- Backup: in-app encrypted backup creation/listing/verification; destructive restore remains an offline maintenance operation.
- Desktop: Arabic-first RTL React/TypeScript application packaged with Tauri 2 for Windows NSIS.

## Current documentation and release preparation

- Replaced the obsolete Windows build guide that still described version 0.4.14 and incorrectly said the npm lockfile was missing.
- Added [Arabic clinic trial deployment guide](docs/CLINIC_TRIAL_AR.md), covering PostgreSQL/API server setup, HTTPS/CA trust, client installation, permissions, clinical/finance/inventory acceptance, and backup/restore rehearsal.
- Updated the Arabic user guide and README to distinguish successful automated CI from the still-required live clinic acceptance.
- The desktop EXE is the Windows client only; it does not bundle PostgreSQL or the FastAPI server.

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

### Version 0.4.20 — previously accepted baseline and latest hardening

[Workflow run #125](https://github.com/veterinarydev-png/Ved_Med/actions/runs/45559094733) completed successfully on PR head `bc8f022ad72e0d6db6f0f9dd58d92cea341a15f2`:
- **86 backend tests passed**, with one Starlette/httpx TestClient deprecation warning.
- Fresh SQLite migration and PostgreSQL 17 migrations passed through Alembic head `0011_supplier_credit_settlements`.
- PostgreSQL append-only probe rejected all **16 UPDATE/DELETE attempts** across seven protected record tables.
- Concurrent PostgreSQL acceptance passed for FEFO dispensing and supplier-credit settlement. Two simultaneous 2.00 EGP collections against a 3.00 EGP credit note produced one success and one HTTP 409 conflict; exactly 2.00 EGP was posted once to the settlement ledger and cashbook, leaving 1.00 EGP outstanding.
- Encrypted PostgreSQL 17 backup/restore passed, including wrong-passphrase rejection, attachment byte restoration, removal of post-snapshot records and post-snapshot settlement/cashbook entries, and audit-chain verification.
- Windows x64 NSIS installer built; automated install, launch and uninstall smoke test passed.
- Release asset publishing was correctly skipped because this was a pull-request run. The latest published Windows installer remains `v0.4.19`; PR #12 must be merged before `v0.4.20` can be published by the main-branch workflow.


## Latest hardening after the green baseline

The current PR head `50c528c55f53dca135823a4174f996e62d26bebd` adds:
- A real PostgreSQL 17 concurrency test for customer invoice payments, alongside existing FEFO and supplier-credit settlement races.
- A committed Tauri/Rust `Cargo.lock`, generated by workflow run `45831571900`.
- A Windows pre-build `cargo metadata --locked` check that refuses missing or inconsistent Rust lock state.

Do not treat this new invoice race test as accepted until the full Windows release workflow passes on the latest PR head. The previous green application baseline is recorded in Workflow #125; a new commit requires a new green run.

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
