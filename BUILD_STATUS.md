# Vet med — Build, CI & Acceptance Status

**Snapshot:** 27 November 2026  
**Repository:** `veterinarydev-png/Ved_Med` — private, default branch `main`  
**Published installer:** [Vet med v0.4.20](https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.20)  
**Source note:** `main` contains merged changes newer than the published v0.4.20 installer. Do not treat the current source as identical to the published binary.

## 1. Current Git state

- PR #12 — supplier-credit settlement and immutable settlement records: merged and included in published `v0.4.20`.
- PR #14 — inventory catalogue selector for invoice draft lines: merged into `main`.
- PR #15 — in-app preview of JPEG, PNG, WebP, GIF and PDF medical attachments: merged into `main`.
- There are currently no open PRs.
- PR #14 and #15 each passed all five jobs in the full workflow before merge. Their respective heads included the invoice-prefill and attachment-preview changes.
- Current `package.json` version remains `0.4.20`; a new production release must first bump all aligned application/package metadata to a new version (expected next patch: `0.4.21`), run the full pipeline, then publish the matching `v0.4.21` tag.

## 2. Authentication policy

- User accounts are created by the clinic administrator.
- Authentication uses username + password; passwords are hashed with Argon2id and sessions are opaque, expiring and revocable.
- Public self-registration, email-based login/registration, phone-number login/registration, SMS/phone OTP and Google sign-in are intentionally out of scope.
- Owner and clinic phone/email fields remain contact details only. They must not be used as authentication identifiers.

The current `User` model contains username, full name and password hash; `LoginIn` accepts username/password/device ID. There is no email or phone identity on the user account model and no public registration endpoint.

## 3. Implemented product modules

- **Medical records:** owners, pets, visits, history, vitals, diagnoses, prescriptions, vaccinations, tests, procedures, anesthesia and monitoring, hospitalization, follow-ups, attachments, patient timeline and medical reports.
- **Users/security:** administrator-created users, granular module/action permissions enforced by the API, login throttling, session expiry/revocation, Argon2id password hashing and admin password reset.
- **Audit:** append-only hash-chained events, old/new values for protected changes and database protection against ordinary update/delete operations on protected ledgers.
- **Finance:** EGP-only invoices, multi-line invoice drafts, discounts, partial/full payments, refunds, expenses, opening cash balance and cashbook.
- **Inventory:** catalogue, SKU, suppliers, batch receipts, lots/expiry, FEFO issue, stock movements, adjustments, physical stocktake, supplier returns and credit notes.
- **Supplier-credit settlement:** partial/full amounts actually received are posted to the EGP cashbook, with outstanding-credit and overcollection controls.
- **Backup:** encrypted database + attachment backups, listing and verification in the app; destructive restore remains an offline maintenance procedure.
- **Desktop:** Arabic-first RTL React/TypeScript + Tauri 2 Windows client. The desktop installer does not include the PostgreSQL/FastAPI server.

## 4. Changes merged after v0.4.20

### PR #14 — invoice line prefill
- Select an active inventory item while drafting an invoice.
- Copy the item description and, when authorized, its default sale price.
- Keep manual description, quantity and price editable.
- Inventory item API exposes default sale price only to users with `finance.view`.
- Selecting an item does not dispense stock or create stock movement.
- [Workflow #144](https://github.com/veterinarydev-png/Ved_Med/actions/runs/45950346123): all five jobs succeeded; backend log reports 86 passed and one deprecation warning.

### PR #15 — medical attachment preview
- Preview JPEG, PNG, WebP, GIF and PDF inside the patient file.
- Reuse the existing permission-checked attachment download endpoint.
- Hide preview without `attachments.view`.
- Release temporary object URLs and invalidate in-flight requests when patient/user context changes.
- Permit PDF blob frames through the Tauri CSP in both normal and custom API-origin builds.
- [Workflow #146](https://github.com/veterinarydev-png/Ved_Med/actions/runs/45950575567): all five jobs succeeded; backend log reports 86 passed and one deprecation warning.

## 5. CI pipeline

Workflow: [`.github/workflows/windows-release.yml`](.github/workflows/windows-release.yml)

Triggers:
- Pull requests targeting `main` (also the configured legacy targets).
- Pushes to `main` for validation/build.
- Version tags matching `v*` for production release publication.
- Manual `workflow_dispatch`.

Five quality gates:
1. Backend test suite, Python compile, release-version consistency and fresh SQLite migration.
2. PostgreSQL 17 full Alembic migration and append-only ledger checks.
3. PostgreSQL concurrency acceptance for FEFO dispensing, supplier-credit settlement and invoice payments.
4. PostgreSQL 17 encrypted backup/restore including attachment integrity and restored database guards.
5. Windows x64 frontend/Tauri/NSIS build, PowerShell syntax checks, installer install/launch/uninstall smoke test.

PR test installers are stored in draft GitHub Releases. Production release assets are published only from a matching version tag; a normal push to `main` must not overwrite an existing production release.

## 6. Not implemented / remaining product work

These are separate scoped tasks, not assumed complete:

1. Package-unit conversions (e.g. pack/box/strip/single item), including stock normalization and historical movement safety.
2. Optional invoice-to-stock dispensing: stock must be reduced only after explicit confirmation, with batch/FEFO selection, idempotency and a transactional link to the invoice. Invoice draft selection by itself must never reduce stock.
3. Full cloud backup/sync strategy: define encryption and key ownership, backup vs live sync semantics, conflict handling, retention, restore, costs and offline behavior before selecting Supabase/R2 architecture.
4. Local-to-cloud failover: explicitly not implemented; do not claim instant cloud takeover until data replication, freshness detection, write ownership/fencing and recovery tests exist.
5. Duplicate owner/pet merge with audit history and strict safeguards.
6. Consent and emergency workflows, species-specific clinical decision support, branded PDF/receipt templates and English/LTR localization.

Google/email/phone account authentication is not a pending feature; it is intentionally out of scope. Destructive restore remains offline-only by design.

## 7. Required clinic acceptance before real data

- Staging PostgreSQL migration and restore using the clinic's actual database and attachment layout.
- Physical separate-media backup and a successful restore to an isolated staging environment.
- Two or more clinic client PCs over the real LAN; simultaneous clinical/finance/inventory writes and restart/network-recovery tests.
- Windows Task Scheduler/service account, TLS trust, DNS, firewall scope and filesystem ACLs on the clinic hardware.
- Role isolation with real clinic roles and least-privilege accounts.
- Printer, browser/WebView print dialog, receipts and PDF output.
- Backup retention/rotation, off-site copy, documented recovery objectives and clinic-owner sign-off.
- Code signing/SmartScreen and privacy/retention review.

**Production decision:** not certified. Use dummy data until every clinic acceptance gate is recorded as passed.

