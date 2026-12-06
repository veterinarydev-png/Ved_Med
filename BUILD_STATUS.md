# Vet med — Build & Acceptance Status

**Source candidate:** `0.4.21`  
**Latest published Windows installer:** `v0.4.20`  
**Snapshot:** 6 December 2026  
**Local V1 CI:** Backend/DB/backup/installer smoke gates pass on PR #26; first-run Windows acceptance still fails during CA trust installation (`Access is denied`). This revision centralizes trust installation in a shared PowerShell module using .NET `X509Store`, writes only to `LocalMachine\\Root`, verifies the exact thumbprint and DER bytes after installation, and records identity/elevation/HRESULT diagnostics on failure. The fix remains unverified until the exact-head Windows workflow passes.  
**Repository:** `veterinarydev-png/Ved_Med`

## Current Git state

- PR #19 — 0.4.21 source baseline, username/password-only administrator-provisioned authentication policy, dedicated Linux frontend gate and tag-only production publishing: merged.
- PR #21 — versioned inventory package-unit conversions, immutable receipt/batch snapshots, base-unit cost precision and Arabic manager UI: merged into `main`.
- PR #22 — administrator-only live staff-activity feed over Server-Sent Events, cursor-based reconnect and audit fallback coverage: merged into `main`. Exact-head workflow run #46113107617 passed all six jobs.
- PR #23 — primary administrator protection and first-login temporary-password enforcement: open Draft, not merged. Fixed a nullable-user guard and logout state in the desktop password-change screen; hardened migration 0013 for both fresh installs and legacy 0012 databases; added migration regression tests. Latest exact-head run #179 failed before any runner was assigned (`runner_id=0`, no steps); the cause is outside executed workflow steps and remains unconfirmed. Do not merge until all required gates actually execute and pass.
- The latest published Windows installer remains `v0.4.20`; `0.4.21` is a source candidate, not a published release.

## Implemented product scope

- Clinical records: owners, pets, visits, history, vitals, diagnoses, prescriptions, vaccinations, diagnostics, procedures, anesthesia/monitoring, hospitalization, follow-ups and attachments.
- Identity/security: administrator-provisioned users, username/password authentication, Argon2id password hashing, expiring/revocable sessions, login throttling and granular API-enforced permissions.
- Audit: hash-chained events and database protection against ordinary UPDATE/DELETE attempts on protected ledgers; PR #22 adds a live administrator-only SSE activity feed with reconnect cursor and fallback audit coverage.
- Finance: EGP invoices, discounts, partial payments, refunds, expenses, opening balance and append-only cashbook; supplier credit notes with partial/full settlement.
- Inventory: SKU catalogue, supplier receipts, batches/lots/expiry, FEFO dispensing, adjustments, physical stocktake, supplier returns and merged package-to-base-unit conversions with immutable receipt snapshots.
- Desktop: Arabic-first RTL Windows client; invoice draft catalogue picker; in-app preview for supported medical images and PDFs.
- Backup: encrypted database + attachment backup, in-app list/create/verify; destructive restore remains an offline maintenance operation.

## Release pipeline

- CI gates: frontend typecheck/build, backend tests + SQLite migration smoke test, PostgreSQL 17 migration/append-only validation, PostgreSQL concurrency acceptance, encrypted PostgreSQL backup/restore, and Windows NSIS build/install/launch/uninstall smoke test.
- Production Release assets must be published only by pushing a version tag matching all package metadata (for example `v0.4.21`). A normal push to `main` must never overwrite an existing release.
- The desktop installer is the Windows client only. It does not install PostgreSQL or deploy the FastAPI server.

## Phase 1 — package-unit conversion (complete)

PR #21 is merged into `main`. The implementation includes versioned package-to-base-unit conversions, server-side receipt conversion, immutable batch snapshots, 8-decimal base-unit cost precision, cumulative supplier-return rounding and an Arabic manager interface. Existing inventory and historical batch records are preserved by migration 0012.

## Remaining product work — tracked in implementation order

1. Invoice-to-inventory posting: persist catalogue item IDs, post stock movements atomically, prevent overselling and duplicate posts, and handle voids/refunds with compensating movements.
2. Encrypted off-site backup using Cloudflare R2 or an equivalent object store, followed by separately designed record synchronization and tested cloud failover. No completed Supabase/R2 integration or live failover currently exists.
3. Duplicate owner/pet merge with reviewed reassignment and immutable audit history.
4. Consent and emergency workflows.
5. Species-specific clinical decision support with veterinarian-reviewed guardrails.
6. Clinic-branded A4 PDF/receipt templates and English/LTR localization.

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
