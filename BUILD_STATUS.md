# Vet med — Build & Acceptance Status

**Source candidate:** `0.4.21`  
**Latest published Windows installer:** `v0.4.20`  
**Snapshot:** 27 November 2026  
**Repository:** `veterinarydev-png/Ved_Med`

## Current Git state

- PR #12 — supplier-credit partial/full settlement, immutable settlement ledger and PostgreSQL concurrency/restore coverage: merged into `main`; included in published `v0.4.20`.
- PR #14 — invoice draft catalogue selection: merged into `main`.
- PR #15 — in-app medical attachment preview (JPEG, PNG, WebP, GIF and PDF): merged into `main`.
- Both PR #14 and PR #15 passed all five CI jobs on their final PR heads. Each run reported 86 backend tests passed, PostgreSQL 17 migration/append-only, FEFO/supplier/invoice concurrency, encrypted backup/restore, and Windows NSIS build/install/launch/uninstall.
- The PR #15 head included the PR #14 invoice composer changes; the final merge contains both features once.
- The main-branch merge push starts a fresh full validation run. A PR green run is not a substitute for verifying the merge-commit run.

## Implemented product scope

- Clinical records: owners, pets, visits, history, vitals, diagnoses, prescriptions, vaccinations, diagnostics, procedures, anesthesia/monitoring, hospitalization, follow-ups and attachments.
- Identity/security: administrator-provisioned users, username/password authentication, Argon2id password hashing, expiring/revocable sessions, login throttling and granular API-enforced permissions.
- Audit: hash-chained events and database protection against ordinary UPDATE/DELETE attempts on protected ledgers.
- Finance: EGP invoices, discounts, partial payments, refunds, expenses, opening balance and append-only cashbook; supplier credit notes with partial/full settlement.
- Inventory: SKU catalogue, supplier receipts, batches/lots/expiry, FEFO dispensing, adjustments, physical stocktake and supplier returns.
- Desktop: Arabic-first RTL Windows client; invoice draft catalogue picker; in-app preview for supported medical images and PDFs.
- Backup: encrypted database + attachment backup, in-app list/create/verify; destructive restore remains an offline maintenance operation.

## Release pipeline

- CI gates: frontend typecheck/build, backend tests + SQLite migration smoke test, PostgreSQL 17 migration/append-only validation, PostgreSQL concurrency acceptance, encrypted PostgreSQL backup/restore, and Windows NSIS build/install/launch/uninstall smoke test.
- Production Release assets must be published only by pushing a version tag matching all package metadata (for example `v0.4.21`). A normal push to `main` must never overwrite an existing release.
- The desktop installer is the Windows client only. It does not install PostgreSQL or deploy the FastAPI server.

## Phase 1 — package-unit conversion in active development

Branch: `feat/inventory-package-units-0.4.21` (unreleased; do not tag or distribute yet).

- Versioned package-to-base-unit conversions per inventory item.
- Stock, FEFO, dispensing, returns, adjustments and stocktakes remain in the base stock unit.
- Receipts calculate base quantity and unit cost on the server; incompatible precision is rejected rather than silently rounded.
- Every batch stores its original package label, quantity, factor and package cost, while per-base-unit cost uses 8 decimal places.
- Old conversion definitions cannot be edited/reactivated/deleted; deactivation plus a new version preserves history.
- Supplier-return credits use cumulative batch-level rounding to reconcile repeated partial returns to the original package price.
- Arabic manager UI supports defining/deactivating package units and choosing them on receipt.

Acceptance pending on the exact final branch head: API/SQLite immutability tests, legacy 0011-to-0012 data migration test, PostgreSQL 17 migration/guards, encrypted backup/restore snapshot test, FEFO and return reconciliation, Linux frontend quality, Windows NSIS install/launch/uninstall.

## Remaining product work — tracked in implementation order

1. Invoice-to-inventory posting (after package conversions merge): explicit catalogue item linkage, atomic stock movements, concurrent oversell protection, retries/idempotency, and refunds/cancellations as compensating movements.
2. Cloud backup and synchronization architecture (Supabase/R2 requirements, encryption/key ownership, retention, conflict model and tested recovery/failover; not currently implemented).
4. Duplicate owner/pet merge with audited reassignment and conflict-safe rules.
5. Consent and emergency workflows.
6. Species-specific clinical decision-support requirements and clinician-reviewed guardrails.
7. Clinic-branded A4 PDF/receipt templates and English/LTR localization.

## Production acceptance — not yet certified

Before real patient or financial data is entered, the clinic must complete and record:
- PostgreSQL staging migration and restore on separate physical backup media.
- Two or more real clinic PCs over the actual LAN, including concurrent transactions and server/network restart recovery.
- Windows service account, Task Scheduler, TLS trust, firewall scope and filesystem ACL checks on clinic hardware.
- Role isolation using real staff accounts.
- Printer/PDF acceptance and clinic-owner approval.
- Backup retention/rotation, off-site copy and recovery-point objectives.
- Code signing/SmartScreen and privacy/retention review.

**Decision:** source is a strong feature-complete candidate for controlled dummy-data clinic trials, but is not production-certified. Do not use real clinic data until the manual acceptance gates above pass.
