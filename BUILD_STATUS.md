# Vet med — Build, CI & Acceptance Status

**Snapshot:** 27 November 2026  
**Repository:** `veterinarydev-png/Ved_Med` (private), default branch `main`  
**Latest published Windows installer:** [`v0.4.20`](https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.20)  
**Current feature branch:** `feat/inventory-package-unit-conversions` (unreleased)

## 1. Release and Git state

- PR #12 — supplier-credit settlement and immutable settlement history: merged into `main`; included in published `v0.4.20`.
- PR #14 — invoice draft catalogue selector: merged into `main` after `v0.4.20` was published; not in the existing installer.
- PR #15 — in-app JPEG/PNG/WebP/GIF/PDF attachment preview: merged into `main` after `v0.4.20` was published; not in the existing installer.
- PR #16 (documentation policy attempt): closed without merge. Authentication behavior is still administrator-created username/password only; account policy is being documented in the current feature PR.
- Issue #17 — package-unit conversions: implementation is in progress on `feat/inventory-package-unit-conversions`; it is not merged or released.
- Do not replace or overwrite the `v0.4.20` release asset. The next installer should be `v0.4.21` only after feature review, version metadata alignment, full CI success and a matching tag.

## 2. Authentication policy

- User accounts are created by the clinic administrator.
- Login is username + password. Passwords use Argon2id; sessions are expiring/revocable.
- There is no public self-registration and no email, phone-number, SMS/phone OTP or Google authentication.
- Phone/email fields on owner and clinic profiles are contact information only, not user login identifiers.
- This is the intended product policy, not an unfinished authentication feature.

## 3. Implemented product scope on main

- **Medical:** owners, pets, visits, medical history, vitals, diagnoses, prescriptions, vaccinations, diagnostics, procedures, anesthesia/monitoring, hospitalization, follow-ups, attachments and patient timelines.
- **Permissions/security:** granular API-enforced user permissions, administrator-created accounts, Argon2id password hashing, session revocation/expiry, login throttling and admin password reset.
- **Audit:** hash-chained audit events and database guards for protected ledgers and snapshots.
- **Finance:** EGP-only invoices, discounts, payments, partial settlement, refunds, expenses, opening balance and cashbook.
- **Inventory:** catalogue/SKU, batch receipts, lots/expiry, FEFO dispense, stock adjustments, physical stocktake, supplier returns and supplier credit settlement.
- **Backup:** encrypted database + attachments, in-app list/create/verify; destructive restore is an offline maintenance procedure.
- **Desktop:** Arabic-first RTL React/TypeScript + Tauri 2 Windows client.
- **Post-release main updates:** invoice composer can copy description and authorized default sale price from the active stock catalogue; patient file can preview JPEG/PNG/WebP/GIF/PDF attachments. These two changes need a new installer.

## 4. Package-unit conversion — current branch scope

The feature branch is implementing the following, pending tests and merge:

- Per-item, versioned package definitions (e.g. 1 box = 10 capsules).
- Canonical base stock unit remains the only unit for batch balance, FEFO, dispensing, stocktake, adjustments and returns.
- Receipt API calculates converted base quantity server-side and rejects any result not exactly representable at 0.001 stock precision.
- Batch snapshot stores receipt unit label, package quantity, factor, package unit price and derived base-unit cost.
- Existing batch rows are backfilled as one old stock unit = one base unit; legacy quantity and cost are preserved.
- Used conversion definitions cannot be edited, reactivated after deactivation or deleted. New versions are appended.
- Base-unit costs use 8 decimal places to avoid package-price division drift; EGP receipt totals and supplier credit totals remain cents.
- Supplier return credit is calculated cumulatively per batch from the immutable original package price, so several partial returns reconcile to the purchased package value without repeated one-cent drift.
- UI allows managers to define/deactivate package units and choose them during receipt, with a conversion preview.

### Tests being added for this feature

1. Base-unit receipt remains backward-compatible.
2. Package and multi-package receipt conversion into base stock.
3. FEFO dispensing and supplier return continue to use base units.
4. Wrong-item and inactive conversion IDs are rejected.
5. Fractional/precision-incompatible quantities, zero factors and overflow are rejected.
6. Conversion definitions cannot be mutated/deleted; old versions remain visible.
7. Repeated partial supplier returns reconcile exactly to the original package price.
8. SQLite migration test backfills legacy batch snapshots and confirms append-only triggers survive table rebuilds.
9. PostgreSQL 17 migration, immutable conversion guard, concurrency and encrypted restore include the new schema and snapshots.
10. Full Windows NSIS build and install/launch/uninstall smoke test on the final PR head.

## 5. CI pipeline and publishing rules

Workflow: [`.github/workflows/windows-release.yml`](.github/workflows/windows-release.yml)

Triggers include PRs, pushes to `main`/`master`, version tags matching `v*`, and manual dispatch.

Five gates:
1. Backend test suite, Python compile, package/release version consistency and fresh SQLite migration.
2. Full PostgreSQL 17 migration and append-only/conversion-immutability checks.
3. PostgreSQL 17 concurrent FEFO dispensing, supplier-credit settlement and customer invoice payment.
4. PostgreSQL 17 encrypted database + attachment backup/restore, including batch/conversion snapshot recovery.
5. Windows x64 Tauri/NSIS build, PowerShell syntax validation, install/launch/uninstall smoke test.

- Normal pushes to `main` run all quality gates and Windows packaging but must not publish or overwrite production releases.
- Pull requests from this repository may publish their test installer as a **draft** release.
- Production installers are published only when a tag beginning with `v` is pushed; the workflow verifies that the tag exactly matches the desktop package version.
- Do not tag an untested or unmerged feature branch.

## 6. Remaining product work — sequenced, not bundled

1. Complete and merge package-unit conversion after all gates pass.
2. Design automatic invoice-to-stock dispensing as a separate feature: explicit confirmation, FEFO batch selection, idempotency, transaction boundary linking invoice and stock movement, cancellation/refund behavior and concurrency tests. Merely selecting a catalogue item in an invoice does not reduce inventory.
3. Define cloud backup/sync separately. Live cloud sync and automatic local-to-cloud failover are not implemented; do not claim Supabase or Cloudflare R2 integration exists until code, security/key ownership, conflict handling, retention, restore and outage tests are delivered.
4. Duplicate owner/pet merge with audit history and safeguards.
5. Consent/emergency workflows and species-specific clinical support.
6. Branded PDF/receipt templates and English/LTR localization.

Google/email/phone account registration is intentionally out of scope and not in the backlog.

## 7. Required clinic acceptance before real data

CI success is not a clinic pilot. Before real patient or financial records are entered, record and approve:

- Staging PostgreSQL migration and restoration with the clinic's actual schema and attachment layout.
- A separate physical backup medium and successful restore into an isolated staging environment.
- Two or more real client PCs over the clinic LAN, including simultaneous clinical/finance/inventory work and recovery after restart/network interruption.
- Windows Task Scheduler/service account, TLS certificate trust, DNS, firewall scope and filesystem ACLs on clinic hardware.
- Least-privilege role isolation using real staff roles.
- Printer, WebView print, receipt and PDF checks.
- Backup retention/rotation, off-site copy and documented recovery objectives.
- Clinic owner/doctor/reception approval, privacy/retention review and code-signing/SmartScreen decision.

**Production decision:** not certified. Use dummy data only until every clinic acceptance item is recorded as passed.
