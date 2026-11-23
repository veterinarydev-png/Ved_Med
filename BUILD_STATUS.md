# Vet med — Build & Acceptance Status

**Source drop:** `0.4.14` — multi-line EGP invoice composer with live totals, complete SOAP visit creation, open-new-patient flow, safe clinic-settings loading, accessible Escape-close dialogs and interaction audit updated.
**Last updated:** 23 November 2026.
**Truth status:** The 0.4.13 baseline passed GitHub Actions including the Windows NSIS build and Release-asset publishing. Version 0.4.14 adds desktop interaction changes; its own CI type-check, Vite and Windows installer verification are pending. Neither version is production-certified until the real Windows/PostgreSQL/LAN/recovery acceptance tests pass.

## Implementation status

| Area | Current state | Remaining acceptance work |
|---|---|---|
| Architecture | Local-first Windows desktop clients → HTTPS API → central PostgreSQL; Internet is not required for ordinary LAN operation | Verify using the clinic's actual server, switches, DNS and client PCs. |
| Data model | 25 application tables plus the Alembic revision-tracking table; seven Alembic revisions; fresh SQLite migration reached `0007_egyptian_pound_only` | Run migrations against the target PostgreSQL version; validate upgrade/restore with production-like data. |
| Authentication | Argon2id password hashing, hashed opaque sessions, expiry/logout/revocation, login throttling, admin reset | Native Windows credential storage and live security review. |
| Authorization | Granular per-user module/action checks in API; finance and report isolation; audit diffs filtered by source-module view permissions | Complete external negative-permission review against every endpoint. |
| Clinic profile | Admin-managed identity with per-field audit; private email/address/license protected by `clinic.manage`; public login endpoint is redacted | Review clinic's desired public contact data and staff access policy. |
| Owners and pets | Owner/pet create/search/view/update/archive, photos and microchip-aware search | Duplicate merge workflow, richer edit forms and final clinic-user acceptance. |
| Clinical records | Medical history, visits, vitals, diagnoses, prescriptions, diagnostic tests, vaccinations, procedures, anesthesia/monitoring, hospitalization, follow-ups and attachments | Clinician validation of every template, correction/provenance workflow, emergency and consent modules. |
| Clinical validation | DOB not in future; timezone-aware user timestamps; vaccine expiry/booster chronology; bounded vital/history/text fields; required clinical text cannot be blank | Add species-specific reference ranges and clinician-approved decision support only if separately scoped. No clinical dosing engine is included. |
| Finance | Invoices, items, discounts, partial payments/refunds, server-side balance checks, EGP-only invoice currency snapshots, database currency constraints, payment locking and PostgreSQL clinic-profile advisory lock | PostgreSQL concurrency test; cash reconciliation, expense/inventory modules and signed financial receipt templates. |
| Audit | Per-field old/new values, timestamp to microseconds, user, device/IP; append-only database triggers and hash-chain verification; audit output obeys module view permissions | External signed checkpoints, retention/export policy, and privileged server/database tampering controls. Hash chaining is tamper-evident, not absolute immutability. |
| Attachments | Size/type/signature controls, private random filenames, SHA-256, scoped download and audited deletion | Malware scanning, in-app preview/annotation and clinic retention policy. |
| Backup/restore | VMBK02 streaming AES-256-GCM + Scrypt, manifest SHA-256, extraction/path checks, old VMBK01 compatibility, staged restore and rollback logic; USB helper checks the destination drive and verifies new backups; restore helper refuses an active API listener/task | Real PostgreSQL `pg_dump`/`pg_restore` and USB recovery drill on Windows; define and measure RPO/RTO. |
| Frontend | Tauri 2 + React/TypeScript; Arabic RTL shell, role-filtered navigation, owner/patient files, clinical forms, timeline, anesthesia observations, users/permissions, EGP finance, audit verification and clinic settings; mobile drawer, transitions, loading/empty/error states and reduced-motion support | 0.4.13 type-check/Vite/NSIS CI; then full role-based Windows UI walkthrough. |
| Localization | Arabic-first interface | English translation and complete LTR QA are not complete. |
| Reporting | Permission-filtered medical reports and browser/WebView print layout | Dedicated clinic-branded fixed-layout PDFs, financial receipt templates, page numbering and printer acceptance. |
| Packaging | 0.4.12 Windows x64 NSIS installer built successfully and was published as GitHub Release asset `v0.4.12`, with SHA-256 manifest; Actions pipeline now publishes Release assets instead of Actions artifacts | Run 0.4.13 CI build; install/upgrade/uninstall on actual Windows PCs; code signing and SmartScreen assessment remain future release tasks. |
| LAN / TLS | Certificate generator, CA trust helper, firewall helper, Windows API task scripts and readiness endpoint exist | Execute on actual Windows PCs; validate HTTPS trust, DNS, firewall, simultaneous edits and recovery after server/network loss. |

## Verification performed in this workspace

- **Backend/API/schema suite:** `53 passed` using isolated in-memory SQLite test databases.
- **Python compile:** `python -m compileall -q app migrations tests` passed.
- **Migrations:** fresh temporary SQLite database upgraded through `0007_egyptian_pound_only`; 25 application tables plus the Alembic revision-tracking table created. Verified on 22 November 2026 during the 0.4.12 currency-lock pass. Previous upgrade tests covered invoice currency/clinic-identity backfill.
- **Frontend (0.4.12):** Codespaces `npm install` succeeded; `npm run typecheck` passed; `npm run build` passed and Vite produced the production `dist/` bundle. Codespaces used Node 24.22.2/npm 11.19.1 outside package.json's declared Node 20.19–22/npm 10 range and emitted an engine warning. The Windows release workflow uses Node 22. The 0.4.13 UI changes still require their own CI run.
- **Backup unit/integration coverage:** VMBK02 encrypt/decrypt round-trip, wrong passphrase rejection, VMBK01 compatibility, SQLite backup/restore, archive path traversal, manifest checks and PostgreSQL DSN formatting are covered by tests.
- **Security regression tests:** audit old/new values cannot bypass clinical/finance view permissions; public clinic branding excludes email/address/license; clinic settings require authentication and management permission.

## Not verified — production blockers

- **0.4.13 frontend build:** The source changes in this drop have not yet passed their own TypeScript/Vite build. The 0.4.12 baseline did pass in Codespaces; use the next GitHub Actions run to verify these new UI components and interactions. The Codespaces Node 24/npm11 engine warning is avoided by the Windows workflow's Node 22 setup.
- **0.4.13 Windows packaging:** The 0.4.12 NSIS installer was built and published at `https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.12`. The 0.4.13 source changes must complete their own GitHub Actions Windows build before a new installer is accepted.
- **Production database:** no live PostgreSQL server or Docker engine is available; PostgreSQL row/advisory locking, migrations, dump/restore and concurrency remain unverified against a real server.
- **LAN acceptance:** no Windows PowerShell execution, clinic DNS, trusted CA installation, firewall or multiple PCs are available here.
- **Operational acceptance:** no actual USB restore drill, UPS/power-loss test, printer test or clinic staff acceptance has occurred.

## Build/release changes in 0.4.13

- Desktop package, Tauri config, Rust package and FastAPI metadata are aligned at `0.4.13`; `scripts/check-release-version.py` validates them.
- `BUILD_VET_MED_ONE_CLICK.ps1` bootstraps Node.js 22, Rust MSVC and Visual C++ Build Tools using winget, then invokes the shared packaging script.
- `scripts/build-desktop-windows.ps1` verifies Node/npm/Rust/MSVC, runs the frontend dependency/type-check/build gate, and applies a narrow Tauri CSP override for the configured API origin.
- `.github/workflows/windows-release.yml` uses Node 24-capable action releases (`checkout@v7`, `setup-python@v7`, `setup-node@v7`) and publishes the installer plus SHA-256 manifest as GitHub Release assets, avoiding the separate Actions artifact quota.
- 0.4.12 CI successfully built NSIS and published the installer at Release `v0.4.12`. 0.4.13 UI source changes require a new successful CI run before installer acceptance.
- Desktop installer generation does not provision the PostgreSQL/API server. Server deployment and the real-world acceptance gates remain separate.
- Release archives exclude runtime data, development SQLite files, uploaded attachments, bootstrap tokens, local certificates/keys, `.env` files and backup archives; a new one-time bootstrap token is created on the server at first startup.
- USB backup/restore PowerShell scripts received safer destination checks, automatic post-create verification and an active-API guard. A physical Windows USB restore drill is still required.

## Five independent review passes

Finance is now EGP-only. Historical non-EGP invoice rows cause migration 0007 to stop rather than changing their currency labels. A fresh SQLite migration and the legacy guard cases were verified locally. See `docs/ARCHITECTURE.md` for system and workflow diagrams.

See `docs/FINAL_FIVE_REVIEWS.md` for findings from security/privacy, clinical-data integrity, finance/concurrency, frontend/workflow, and deployment/recovery perspectives.

## Release decision

**Not production-ready yet. Do not enter live patient data.** This source release has stronger validation and security tests, but “100% ready” cannot be certified until the production blockers above are tested on the actual Windows/PostgreSQL/LAN environment and the clinician-approved workflows and language requirements are accepted.

### Minimum acceptance gate

1. Install and migrate a fresh PostgreSQL instance on the intended Windows server.
2. Build, install, update and uninstall the Tauri Windows client on all intended PCs.
3. Test login, disable/revoke sessions, every role/permission boundary, audit privacy and private clinic fields.
4. Run concurrent visit, vaccination, invoice, payment and refund workflows from at least two client PCs.
5. Verify LAN HTTPS certificate trust, internet-disconnected operation, server outage and recovery.
6. Create encrypted USB backup, verify it independently, restore to a clean staging server, and verify medical records, files, invoices and audit chain.
7. Validate Arabic clinical reports, financial receipts and printer output with clinic staff; complete English/LTR only if the clinic requires bilingual operation.
8. Sign the release, archive its hashes and issue a deployment/change log.


## UI interaction audit — 0.4.13

- Patient timeline: visible on a patient file when its parent view and at least one event-family view permission are granted; filters are limited to permitted event families and refreshes after clinical create/edit/delete actions.
- Anesthesia monitoring: add/edit/delete observation controls map to the server's independent create/edit/delete permissions.
- Audit: refresh and audit-chain verification controls are available under `audit.view`.
- Mobile navigation: slide-in drawer exposes every permitted section; it closes after navigation and includes an overlay close action.
- Owner, user and finance lists expose loading/empty/error states and refresh actions where applicable.
- Backup/restore remains an operator-run Windows workflow through the PowerShell helpers; it is not yet an in-app backup/restore screen. USB/PostgreSQL recovery drills remain required before production acceptance.


The 0.4.13 button, navigation and interaction inventory is tracked in `docs/UI_INTERACTION_AUDIT.md`. Backup/restore remains script-led rather than an in-app screen.
