## 0.4.16 — 2026-11-23

- Added inventory items for medications, vaccines, consumables and equipment with SKU, stock unit, reorder level and reference sale price.
- Added supplier stock receipts with batch/lot, expiry, quantity and unit cost; receipts can be paid immediately or recorded unpaid and settled later.
- Linked paid stock purchases to the existing EGP expense and cashbook ledgers without introducing a second financial source type.
- Added batch stock balances, append-only stock movements, documented inbound/outbound adjustments, low-stock/expiry visibility and protection against editing issued-stock records.
- Added FEFO medicine dispensing from prescription forms and FEFO vaccine dispensing from vaccination records; vaccine administration uses one physical batch so the patient's lot and expiry remain exact.
- Medication/vaccine batches require an expiry date; expired and unknown-expiry medication/vaccine stock is not considered available for automatic dispensing.
- Added an Arabic inventory workspace, optional clinical stock selectors and granular inventory permission checks.
- Advanced desktop, Tauri, Rust and FastAPI version identifiers to `0.4.16`.

## 0.4.15 — 2026-11-23

- Added EGP-only clinic expenses with validated categories, payment methods, vendor/reference metadata and independent permissions.
- Added an append-only cashbook ledger for invoice payments, refunds, expenses and the one-time opening balance; source writes and ledger postings share one database transaction.
- Backfilled historical invoice payments/refunds into the ledger in Alembic migration `0008_expenses_cashbook`, with a corresponding idempotent backfill for existing local SQLite databases.
- Added cashbook operating totals, current cash balance, payment-method summaries and an Arabic expenses/cashbook desktop workspace.
- Added append-only database protection, audit-visibility permission checks, expense/opening-balance validation, and regression tests.
- Advanced desktop, Tauri, Rust and FastAPI version identifiers to `0.4.15`.

## 0.4.14 — 2026-11-23

- Expanded invoice creation from a single line to multiple editable line items, with add/remove controls and a live EGP subtotal, discount and total preview; the server remains authoritative for final calculations.
- Expanded the new-visit form to capture Subjective, Objective, Assessment and Plan fields at creation time, matching the backend visit schema.
- After creating a pet, the UI refreshes the owner list and opens the new patient profile automatically.
- Hardened clinic settings: when the existing clinic profile cannot be loaded, the edit form is withheld and an explicit retry action is shown so default values cannot accidentally overwrite saved identity data.
- Added Escape-key handling and accessible dialog semantics to shared, clinical, user and finance dialogs.
- Improved responsive invoice-composer layout and dynamic interaction states.
- Made the Windows release manifest read its version from `apps/desktop/package.json`, preventing stale hard-coded installer version labels.
- Updated UI interaction audit to distinguish implemented controls from operator-script-only backup/restore and modules not currently implemented in the app.
- Advanced desktop, Tauri, Rust and FastAPI version identifiers to `0.4.14`.

## 0.4.13 — 2026-11-23

- Added an interactive patient timeline to the patient file with visit, vaccination and follow-up filters, date labels, loading/error/empty states, and refresh after clinical changes.
- Added anesthesia monitoring observation controls: add a new observation from an anesthesia record, edit existing observations and delete them under the corresponding anesthesia.create, anesthesia.edit and anesthesia.delete permissions.
- Added Audit page refresh and chain-integrity verification actions with a visible pass/fail status.
- Added an accessible mobile navigation drawer so every permitted section can be opened on narrow screens; navigation closes the drawer after selection.
- Added page/modal transitions, button hover/active/focus states, loading indicators and reduced-motion support.
- Added explicit refresh/loading states in owner, user and finance lists; protected user selection from late permission responses; made owner table open actions keyboard-accessible and independently clickable.
- Advanced desktop, Tauri, Rust and FastAPI version identifiers to 0.4.13.

## 0.4.12 — 2026-11-22

- Fixed the financial currency to Egyptian Pound (EGP / ج.م.) across the desktop UI, API and persistence layer; removed the foreign-currency selector and USD display from finance screens and receipts.
- Rejected non-EGP clinic-profile updates at the API boundary and added database check constraints for clinic currency and invoice snapshots.
- Added Alembic revision `0007_egyptian_pound_only`. It safely pins the current clinic profile to EGP only when there are no foreign-currency invoice snapshots; it stops instead of relabeling any existing non-EGP invoice amounts.
- Added a development-startup guard for legacy foreign-currency invoices and updated currency validation tests.
- Added the system architecture map and clarified LAN/API/PostgreSQL trust boundaries.
- Advanced desktop, Tauri, Rust and FastAPI version identifiers to `0.4.12`.

## 0.4.11 — 2026-11-22

- Unified the desktop, Tauri, Rust package and API version identifiers at `0.4.11`.
- Added a Windows CI pipeline that runs the 53-test backend suite and builds the NSIS desktop installer on a Windows runner.
- Consolidated the Windows packaging path around one build script, including an API-origin-specific Content Security Policy override so a clinic's configured LAN host is actually reachable by the desktop WebView.
- Hardened the one-click build bootstrap: Node.js 22, Rust MSVC target, Visual C++ Build Tools detection/setup, WebView2 runtime check, dependency gate, installer existence and SHA-256 manifest checks.
- Updated release/acceptance documentation to clearly separate desktop-client packaging from PostgreSQL/API server deployment and clinic acceptance.
- Hardened USB backup to require a ready non-system removable drive by default, identify the newly created encrypted backup and verify it immediately; added a deliberate override for USB SSD/HDD devices reported as fixed drives.
- Hardened destructive restore to require an existing backup, a prepared Python environment and no active listener on the Vet med API port or running API scheduled task.

## 0.4.10 — 2026-11-21

- Added an explicit `npm run typecheck` command.
- Made the Vite production build depend on a successful TypeScript type-check.
- Added a PowerShell dependency bootstrapper that checks supported Node/npm versions, installs from npm or an approved mirror, retains/uses a package lock, and runs type-check plus production build.
- Updated Windows packaging to use the same dependency/type-check/Vite gate before Tauri packaging.
- Recorded the confirmed network restriction blocking npm dependency installation in the current build environment. No frontend build success is claimed.

## 0.4.9 — 2026-11-21

- Fixed the audit-log authorization boundary so audit access cannot expose clinical/financial old/new values without the relevant module view permission.
- Split public clinic branding from private clinic identity. Unauthenticated clients receive only name, contact phone and currency; email, address and license details require `clinic.manage`.
- Desktop connection state now uses `/health/ready`, checking database reachability and writable attachment storage rather than the liveness endpoint alone.
- Serialized clinic profile updates and invoice snapshot creation with a PostgreSQL transaction advisory lock to avoid a first-invoice/currency-change race.
- Strengthened clinical and financial input validation: future date of birth, timezone-aware timestamps, vaccine batch/booster chronology, positive doses/volumes, payment methods/precision, required text, owner email, and bounded medical-history lists.
- Expanded the test suite to 53 passing tests, including privacy, clinical-data and financial-input cases.
- Direct npm dependencies are pinned to exact versions. A full npm/Vite/Tauri release build remains blocked until dependencies can be installed in a network-enabled Windows build environment.

# Changelog

## 0.4.8 — 2026-11-21

- Added invoice-time snapshots of clinic name, phone, email, address and license number.
- Financial receipts now display the legal/contact identity stored on the invoice instead of the clinic's current settings, so later edits do not rewrite the identity shown on historical receipts.
- Added migration `0006_invoice_clinic_snapshot`; existing invoices are backfilled from the persisted clinic profile, or the configured clinic name when no profile exists. Historical identity values that were never recorded cannot be reconstructed by this migration.
- Added an API regression test proving that clinic identity changes after an invoice do not change the invoice's saved receipt identity.

## 0.4.7 — 2026-11-21

- Added administrator-managed clinic identity settings: name, phone, email, address, license number and currency.
- Added a dedicated `clinic.manage` permission and per-field old/new audit events for clinic profile updates.
- Added a database migration for the singleton clinic profile.
- Added a currency snapshot to each invoice and exposed it in invoice list/detail/receipt responses.
- Prevented currency changes after the first invoice to avoid reinterpreting historical financial amounts; blocked change attempts are also audited.
- Added safe backfill for existing invoices using the persisted clinic currency, or the configured default when no clinic profile exists.
- Updated clinic-branded report and receipt UI to use configured clinic identity and invoice-specific currency.
- Added API tests covering settings authorization, normalization, audit logging, invalid values, invoice currency persistence and currency lock behavior.

## Verification

- 45 backend/API tests passing.
- Python compile check passing.
- Fresh Alembic migration through `0006_invoice_clinic_snapshot` passing.
- Staged legacy invoice migration verified backfill of currency and clinic receipt identity from the saved clinic profile.
- TypeScript syntax transpilation passing for 9 `.ts` / `.tsx` source files.
- Full React/Vite type-check and Windows packaging remain unverified because frontend dependencies and the Windows build toolchain are unavailable in the current environment.
## 0.4.11 — 2026-11-22

- Unified the desktop, Tauri, Rust package and API version identifiers at `0.4.11`.
- Added a Windows CI pipeline that runs the 53-test backend suite and builds the NSIS desktop installer on a Windows runner.
- Consolidated the Windows packaging path around one build script, including an API-origin-specific Content Security Policy override so a clinic's configured LAN host is actually reachable by the desktop WebView.
- Hardened the one-click build bootstrap: Node.js 22, Rust MSVC target, Visual C++ Build Tools detection/setup, WebView2 runtime check, dependency gate, installer existence and SHA-256 manifest checks.
- Updated release/acceptance documentation to clearly separate desktop-client packaging from PostgreSQL/API server deployment and clinic acceptance.
- Hardened USB backup to require a ready non-system removable drive by default, identify the newly created encrypted backup and verify it immediately; added a deliberate override for USB SSD/HDD devices reported as fixed drives.
- Hardened destructive restore to require an existing backup, a prepared Python environment and no active listener on the Vet med API port or running API scheduled task.

## 0.4.10 — 2026-11-21

- Added an explicit `npm run typecheck` command.
- Made the Vite production build depend on a successful TypeScript type-check.
- Added a PowerShell dependency bootstrapper that checks supported Node/npm versions, installs from npm or an approved mirror, retains/uses a package lock, and runs type-check plus production build.
- Updated Windows packaging to use the same dependency/type-check/Vite gate before Tauri packaging.
- Recorded the confirmed network restriction blocking npm dependency installation in the current build environment. No frontend build success is claimed.

## 0.4.9 — 2026-11-21

- Fixed the audit-log authorization boundary so audit access cannot expose clinical/financial old/new values without the relevant module view permission.
- Split public clinic branding from private clinic identity. Unauthenticated clients receive only name, contact phone and currency; email, address and license details require `clinic.manage`.
- Desktop connection state now uses `/health/ready`, checking database reachability and writable attachment storage rather than the liveness endpoint alone.
- Serialized clinic profile updates and invoice snapshot creation with a PostgreSQL transaction advisory lock to avoid a first-invoice/currency-change race.
- Strengthened clinical and financial input validation: future date of birth, timezone-aware timestamps, vaccine batch/booster chronology, positive doses/volumes, payment methods/precision, required text, owner email, and bounded medical-history lists.
- Expanded the test suite to 53 passing tests, including privacy, clinical-data and financial-input cases.
- Direct npm dependencies are pinned to exact versions. A full npm/Vite/Tauri release build remains blocked until dependencies can be installed in a network-enabled Windows build environment.

# Changelog

## 0.4.8 — 2026-11-21

- Added invoice-time snapshots of clinic name, phone, email, address and license number.
- Financial receipts now display the legal/contact identity stored on the invoice instead of the clinic's current settings, so later edits do not rewrite the identity shown on historical receipts.
- Added migration `0006_invoice_clinic_snapshot`; existing invoices are backfilled from the persisted clinic profile, or the configured clinic name when no profile exists. Historical identity values that were never recorded cannot be reconstructed by this migration.
- Added an API regression test proving that clinic identity changes after an invoice do not change the invoice's saved receipt identity.

## 0.4.7 — 2026-11-21

- Added administrator-managed clinic identity settings: name, phone, email, address, license number and currency.
- Added a dedicated `clinic.manage` permission and per-field old/new audit events for clinic profile updates.
- Added a database migration for the singleton clinic profile.
- Added a currency snapshot to each invoice and exposed it in invoice list/detail/receipt responses.
- Prevented currency changes after the first invoice to avoid reinterpreting historical financial amounts; blocked change attempts are also audited.
- Added safe backfill for existing invoices using the persisted clinic currency, or the configured default when no clinic profile exists.
- Updated clinic-branded report and receipt UI to use configured clinic identity and invoice-specific currency.
- Added API tests covering settings authorization, normalization, audit logging, invalid values, invoice currency persistence and currency lock behavior.

## Verification

- 45 backend/API tests passing.
- Python compile check passing.
- Fresh Alembic migration through `0006_invoice_clinic_snapshot` passing.
- Staged legacy invoice migration verified backfill of currency and clinic receipt identity from the saved clinic profile.
- TypeScript syntax transpilation passing for 9 `.ts` / `.tsx` source files.
- Full React/Vite type-check and Windows packaging remain unverified because frontend dependencies and the Windows build toolchain are unavailable in the current environment.
