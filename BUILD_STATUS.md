# Vet med — Build & Acceptance Status

Source version: `0.4.20` candidate | Snapshot: 25 November 2026  
Repository: `veterinarydev-png/Ved_Med` | Default branch: `main`

## Current Git state

- PR #5 — reproducible desktop npm lockfile: merged.
- PR #8 — PostgreSQL 17 migration/ledger fixes, encrypted PostgreSQL backup/restore acceptance, and inventory item editing/deactivation: merged.
- PR #10 — physical stocktake reconciliation: merged as `0.4.18`; workflow run #77 passed backend, PostgreSQL 17, FEFO concurrency, encrypted backup/restore and Windows installer smoke checks.
- PR #11 — supplier returns and credit notes: merged as `0.4.19`; workflow run #86 passed backend, PostgreSQL 17, FEFO concurrency, encrypted backup/restore and Windows NSIS install/launch/uninstall checks.
- PR #12 — supplier credit settlement (`0.4.20`): application-code commit `1c5b6a960dede43dfd6ffb9a11eefdfcf6bd5d4f` passed all five CI jobs in workflow #118 (`45401062942`) on 24 November 2026. It includes 86 backend tests, PostgreSQL 17 migration/append-only acceptance, concurrent inventory and supplier-settlement acceptance, encrypted backup/restore, and Windows NSIS build/install/launch/uninstall smoke tests. Later commits changed documentation only; the latest PR head is `12bcefde2a5dad9d482e991cba17775abdb9e49b`, and workflow #121 is validating that updated head.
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

### Version 0.4.20 — current PR head passed on workflow run #117

[Workflow run #117](https://github.com/veterinarydev-png/Ved_Med/actions/runs/45382440958) passed all five gates on the current supplier-settlement PR head (`95b2fcb2fd3c9a29496af0f988cd4b1d2588ae61`):
- **86 backend tests passed** (one Starlette/httpx TestClient deprecation warning).
- PostgreSQL 17 migration through `0011_supplier_credit_settlements` passed; 16 UPDATE/DELETE attempts against seven protected record tables were rejected.
- FEFO concurrency acceptance passed.
- Encrypted PostgreSQL backup/restore passed with supplier credit note, return-line snapshot, partial settlement and cashbook row restored; post-snapshot settlement/cashbook entries were removed.
- Windows NSIS build and install/launch/uninstall smoke test passed.

The NSIS installer was built and passed automated install/launch/uninstall smoke testing. Release publishing was correctly skipped because this was a `pull_request` workflow event; the `main` push workflow is configured to publish the versioned installer and checksum manifest after merge.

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
