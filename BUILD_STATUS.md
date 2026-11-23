# Vet med — Build & Acceptance Status

Source: 0.4.16 candidate | Snapshot: 23 November 2026
Feature branch: `phase-1/inventory-stock`
Pull request: [#3 — feat: add inventory batches and FEFO dispensing](https://github.com/veterinarydev-png/Ved_Med/pull/3) (open, draft; not merged)

## Verified baseline inherited from 0.4.15
- 58 backend/API tests passed (one upstream Starlette/httpx deprecation warning).
- Python compile passed.
- Fresh SQLite Alembic migration reached `0008_expenses_cashbook`.
- The Windows x64 NSIS installer build passed on a GitHub-hosted runner.
- Automated NSIS install, application-process launch and uninstall smoke test passed.
- The 0.4.15 source PR was merged. The latest published GitHub Release is still 0.4.14.

These results validate the 0.4.15 baseline, not the 0.4.16 inventory changes.

## Implemented in the 0.4.16 candidate

### Inventory catalogue and receiving
- EGP-clinic inventory catalogue: medication, vaccine, consumable and equipment categories; SKU, stock unit, active ingredient/dosage form, reorder level and reference sale price.
- Supplier stock receipts can contain multiple item/batch lines and capture supplier, supplier reference, batch number, expiry, received quantity and unit cost.
- Multiple receipts can add quantity to the same supplier lot without overwriting earlier receipt history.
- Medication and vaccine batches require an expiry date. Already-expired stock cannot be newly received through the API.
- A receipt can be paid immediately or created unpaid and settled once later. Paid purchases create an ordinary `medicines` expense and an append-only cashbook outflow in the same transaction.

### Stock ledger and dispensing
- Batch-level on-hand projection plus append-only stock movement records for receipt, prescription, vaccination and adjustment sources.
- FEFO issue order: earliest non-expired batch first; medication with missing expiry is excluded from automatic issue.
- Medication prescriptions can optionally dispense stock; stock issue requires inventory permissions in addition to prescription permissions.
- Vaccine administration can optionally dispense from a vaccine SKU. One vaccine administration is restricted to one physical batch so the patient record stores the exact lot number and expiry.
- Adjustments are quantity movements with direction and mandatory reason. They do not rewrite the original supplier-received quantity.
- Dispense allocations and stock movement records are protected against ordinary update/delete operations; linked prescriptions/vaccinations cannot be deleted or detached through normal API routes.
- Inventory visibility separates expired stock and medication/vaccine quantities with unverified expiry. The desktop workspace exposes SKU search, balances, low-stock alerts, batches, expiry, receipts, stock movements and adjustments.

## 0.4.16 CI verification — passed
- GitHub Actions run `45219971809` on commit `7ee76180a347c419f2bb7e28d3dc526833d28419` completed successfully on 23 November 2026.
- Backend/API suite: **68 passed**, one warning.
- Python compile and release-version consistency checks passed.
- Fresh SQLite Alembic migration completed through `0009_inventory_stock`.
- Frontend production build and Windows x64 NSIS installer build passed.
- Automated clean-runner NSIS install, application launch and uninstall smoke test passed.
- The workflow's GitHub Release asset publishing step was skipped because this run was triggered by `pull_request`; no 0.4.16 installer release was published.
- PR #3 remains open and in draft while the final UI fixes are validated by a fresh CI run.

## Not implemented or not accepted yet
- Editing/deactivating inventory item records and SKU/unit changes after receiving stock.
- Supplier returns, credit notes, purchase order workflow and partial receipt settlement.
- Unit/package conversion (for example bottle-to-ml or box-to-tablet); stock quantities must use one consistent unit per SKU.
- Multi-batch allocation for one vaccine administration.
- Automatic conversion of a stock issue into an invoice line; the default sale price is reference-only and is not auto-applied to invoices.
- Full stocktake/count reconciliation, approval workflow for high-value adjustments, and scheduled expiry/reorder notifications.
- PostgreSQL 17 execution of migration 0009, PostgreSQL trigger/constraint tests, row-lock concurrency and simultaneous multi-client FEFO acceptance; current CI migration smoke tests use SQLite.
- Real LAN DNS/TLS/CA/firewall and offline/restart testing.
- Full role-based clinical/finance/inventory workflow E2E, physical clinic-PC acceptance and clinician approval.
- PostgreSQL plus attachment backup/restore drill on a separate staging server.
- Code signing, SmartScreen assessment and committed `apps/desktop/package-lock.json`.
- Google sign-in, phone OTP, cloud sync, in-app backup/restore and in-app server/LAN setup wizard remain unimplemented.

## Decision
0.4.16 is a development candidate, not a production-certified clinic system. The CI checks for the current candidate passed, but the PR is not merged and the application is not production-certified. Do not use live clinic stock or financial records until PostgreSQL, LAN, permissions, backup/recovery and controlled clinic-pilot gates pass.

## Pipeline
0.4.15 baseline -> 0.4.16 inventory/FEFO -> item maintenance/returns/stocktake -> Auth/RBAC hardening -> Backup/Restore -> PostgreSQL 17 -> LAN/TLS -> Cloud Sync -> E2E/Security/Performance -> Clinic pilot -> Release candidate.
