# Vet med — Build & Acceptance Status

Source version: `0.4.18` candidate | Snapshot: 24 November 2026  
Repository: `veterinarydev-png/Ved_Med` | Default branch: `main`

## Current Git state

- PR #5 (reproducible desktop npm lockfile) is merged into `main`.
- PR #8 (PostgreSQL 17 acceptance, encrypted PostgreSQL backup/restore acceptance, inventory item editing/deactivation) is merged into `main`.
- PR #10 — [physical inventory stocktake](https://github.com/veterinarydev-png/Ved_Med/pull/10) is the clean single-feature review based on current `main`. It carries the `0.4.18` candidate version and is undergoing final CI validation.
- The older stacked PostgreSQL PR #6 and stocktake PR #9 were superseded and closed; their useful changes are either merged (#8) or carried by the clean PR #10.
- Latest published release: [Vet med v0.4.17](https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.17). Version `0.4.18` is not published yet.

## Implemented capabilities

- Clinical records: owners, pets, visits, medical history, vitals, diagnoses, prescriptions, vaccinations, diagnostics, procedures, anesthesia and observations, hospitalization, follow-ups and attachments.
- Authentication and access control: Argon2id password hashing, expiring/revocable sessions, login throttling, per-user module/action permissions enforced by the API, and append-only audit events.
- Finance: EGP-only invoices, discounts, payments/refunds, expenses, opening balance and append-only cashbook.
- Inventory: SKU catalogue with editing/deactivation, supplier batch receipts, lot/expiry tracking, FEFO dispensing, adjustments and permission-gated physical stocktake with stale-count protection.
- Backup: encrypted database + attachment backup, listing and integrity verification in-app; destructive restore remains an offline maintenance operation.
- Desktop: Arabic-first RTL React/TypeScript client packaged with Tauri 2 for Windows NSIS.

## Verified CI evidence

### Integrated PostgreSQL/recovery baseline — run #73

[Workflow run #73](https://github.com/veterinarydev-png/Ved_Med/actions/runs/45348336493) completed successfully on the PR #8 integration branch immediately before merge:

- 82 backend tests passed (one Starlette/httpx TestClient deprecation warning).
- Fresh PostgreSQL 17 migrations reached Alembic head `0009_inventory_stock`.
- Eight UPDATE/DELETE attempts against four protected ledgers were rejected.
- FEFO concurrency acceptance passed: two simultaneous 7-unit requests against 10 units produced one success and one conflict; final stock was 3 units with one dispense.
- Encrypted PostgreSQL backup/restore passed. The test checks manifest/SHA-256 integrity, wrong-passphrase rejection, restoration of owner/patient/medical history/deleted visit/attachment bytes/audit event, removal of post-snapshot data, and audit-chain integrity after restore.
- Windows x64 NSIS installer built and automated install/launch/uninstall smoke test passed on a GitHub-hosted Windows runner.
- Release publishing was skipped for the pull-request run.

### Physical stocktake — PR #10

The stocktake branch adds permission-gated batch reconciliation. It locks the batch, compares the live quantity with the balance shown when the count form opened, rejects stale submissions with HTTP 409, and records differences as stock movements and audit events. Expired stock can be counted physically but remains excluded from FEFO availability. An initial clean-branch Windows type-check exposed a JSX sibling-fragment error; the action cell has been corrected, and the current PR workflow is the acceptance gate for the corrected `0.4.18` candidate. No successful Windows claim is made for this exact candidate until its current workflow passes.

## Explicitly not production-certified

CI runs do not replace an on-site staging and clinic pilot. These checks remain:

- PostgreSQL staging migration and recovery using the clinic's actual database/attachment layout and separate backup media.
- Multi-device LAN operation, concurrent clinical/finance/inventory writes, FEFO contention under clinic load, and restart/network recovery.
- Windows server service account, Task Scheduler, TLS certificate trust, firewall scope and filesystem ACLs on clinic hardware.
- Permission-isolation checks with real role accounts, clinical/finance user acceptance, printer/PDF output and controlled clinic pilot.
- Backup retention/rotation, off-site copy and tested recovery-point objectives.
- Code signing/SmartScreen reputation.

## Remaining product scope

Not implemented as complete workflows yet: supplier returns/credit notes, package-unit conversions, automatic invoice-line creation from inventory sale prices, Google sign-in, phone OTP and cloud sync. Destructive restore is intentionally offline-only; server installation/configuration and LAN TLS/firewall setup remain operator-script workflows.

**Production decision: not certified. Use dummy data only until the manual acceptance gates above pass.**
