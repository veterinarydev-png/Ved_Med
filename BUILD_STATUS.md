# Vet med — Build & Acceptance Status

**Source candidate:** `0.4.21`  
**Latest published Windows installer:** `v0.4.20`  
**Snapshot:** 30 November 2026  
**Repository:** `veterinarydev-png/Ved_Med`

## Current Git state

- PR #19 — 0.4.21 source baseline, username/password-only administrator-provisioned authentication policy, dedicated Linux frontend gate and tag-only production publishing: merged.
- PR #21 — versioned inventory package-unit conversions, immutable receipt/batch snapshots, base-unit cost precision and Arabic manager UI: merged into `main`.
- PR #22 — administrator-only live staff-activity feed over Server-Sent Events, cursor-based reconnect and audit fallback coverage: merged into `main`. Exact-head workflow run #46113107617 passed all six jobs.
- PR #23 — primary administrator protection and first-login temporary-password enforcement: open Draft, not merged. Fixed a nullable-user guard and logout state in the desktop password-change screen; hardened migration 0013 for both fresh installs and legacy 0012 databases; added migration regression tests. Latest exact-head run #180 failed before any runner was assigned (`runner_id=0`, no steps); the cause is outside executed workflow steps and remains unconfirmed. Do not merge until all required gates actually execute and pass.
- Cloud foundation — Supabase project is active with 37/37 public tables protected by RLS and direct-API deny policies, 16 required append-only/immutability trigger events, three private Storage buckets and no clinic records. Base branch `feat/cloud-storage-and-bootstrap` adds the server-side Storage adapter, psycopg 3 URL normalization, guarded first-admin Cloud bootstrap and read-only schema-adoption check. Work branch `work/cloud-readiness-2026-11-30` adds HTTPS-only Supabase Storage URL validation, tests for safe object endpoints, desktop-configurable API origin with endpoint-scoped sessions, accurate Local/Cloud status labels, and Render startup schema adoption followed by pending Alembic upgrades. Initial CI run #181 exposed two concrete defects: a legacy inventory test still expected revision 0012 after upgrading to head, and the 0013 revision identifier exceeded Alembic's 32-character PostgreSQL version column. Both have been corrected on this branch by shortening the revision identifier to `0013_primary_admin_policy`, updating the schema-adoption constant and correcting both migration assertions. The fixes are awaiting a fresh exact-head CI run; this work is not merged or deployed. Cloud backup remains blocked until database and private objects are backed up/restored together; sync and failover remain unimplemented.
- The latest published Windows installer remains `v0.4.20`; `0.4.21` is a source candidate, not a published release.

## Work branch — Local and Cloud readiness (30 November 2026)

- `scripts/install-local-server.ps1` now provides a single Windows PowerShell entry point for Local server setup: optional Docker Compose PostgreSQL 17 provisioning (default), readiness wait, or an existing PostgreSQL endpoint with `-SkipDockerPostgres`, followed by the existing API Task Scheduler installer.
- `docs/CLINIC_TRIAL_AR.md` documents the new setup path. The script deliberately does not open LAN firewall access, create the first administrator, or create/deploy cloud services.
- The desktop login screen can select an API origin. Non-loopback endpoints require HTTPS, and session tokens are scoped to the configured endpoint so changing servers does not send an old token to the new host.
- Supabase Storage now rejects non-HTTPS origins, URL credentials, paths and query strings before sending the service-role key. Additional mocked endpoint tests were added.
- Render start command now validates and stamps the existing Supabase schema, then applies pending Alembic migrations before starting Uvicorn.
- **Verification state:** CI was triggered on PR #24. The first exact-head attempt reported five jobs failed before steps were available; the supplied job output later identified 101 passing backend tests plus one stale migration assertion, and PostgreSQL migration failure caused by the overlong revision ID. Both code defects are fixed in the current branch. A fresh exact-head run must pass all gates before merge. No Render service was deployed and the Supabase database was not modified.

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
2. Complete the Cloud foundation on `feat/cloud-storage-and-bootstrap`: review and validate the Supabase Storage adapter and schema adoption, connect and test the FastAPI service on Render, then implement encrypted backup/restore of both PostgreSQL data and private Storage objects. Only after recovery is proven should record synchronization, conflict handling and Local↔Cloud failover be designed and tested. No live Cloud API, Cloud backup, sync or failover is currently accepted.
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
