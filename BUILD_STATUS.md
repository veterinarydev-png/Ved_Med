# Vet med — Build & Acceptance Status

**Source drop:** `0.4.12` — Egyptian Pound-only finance enforced in UI/API/database, migration 0007 added, architecture diagrams published, and all release version identifiers aligned.
**Last verified:** 22 November 2026.
**Truth status:** 53 backend/API/schema tests pass in this workspace. This is an improved source release, not yet an accepted production Windows release.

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
| Frontend | Tauri 2 + React/TypeScript source; Arabic RTL shell, dashboards, owners/pets, clinical forms, reports, users/permissions, finance, audit and clinic settings; owner-list and status indicators are permission/readiness-aware | Install npm modules, full TypeScript type-check, Vite production build, Tauri compilation and full role-based UI walkthrough. |
| Localization | Arabic-first interface | English translation and complete LTR QA are not complete. |
| Reporting | Permission-filtered medical reports and browser/WebView print layout | Dedicated clinic-branded fixed-layout PDFs, financial receipt templates, page numbering and printer acceptance. |
| Packaging | NSIS target, dependency gate, one-click build script, CI workflow and SHA-256 release manifest are included | No `.exe` has been built, signed, installed, upgraded or uninstalled in this workspace; CI has not yet run in the user GitHub repository. |
| LAN / TLS | Certificate generator, CA trust helper, firewall helper, Windows API task scripts and readiness endpoint exist | Execute on actual Windows PCs; validate HTTPS trust, DNS, firewall, simultaneous edits and recovery after server/network loss. |

## Verification performed in this workspace

- **Backend/API/schema suite:** `53 passed` using isolated in-memory SQLite test databases.
- **Python compile:** `python -m compileall -q app migrations tests` passed.
- **Migrations:** fresh temporary SQLite database upgraded through `0007_egyptian_pound_only`; 25 application tables plus the Alembic revision-tracking table created. Verified on 22 November 2026 during the 0.4.12 currency-lock pass. Previous upgrade tests covered invoice currency/clinic-identity backfill.
- **Frontend syntax:** TypeScript `transpileModule` syntax pass for all 9 `.ts` / `.tsx` source files. This is syntax validation, not semantic type-check or bundle verification.
- **Backup unit/integration coverage:** VMBK02 encrypt/decrypt round-trip, wrong passphrase rejection, VMBK01 compatibility, SQLite backup/restore, archive path traversal, manifest checks and PostgreSQL DSN formatting are covered by tests.
- **Security regression tests:** audit old/new values cannot bypass clinical/finance view permissions; public clinic branding excludes email/address/license; clinic settings require authentication and management permission.

## Not verified — production blockers

- **Frontend build:** Still blocked in this execution environment. `npm install --no-audit --no-fund --fetch-retries=0 --fetch-timeout=8000` failed with `EAI_AGAIN registry.npmjs.org`. Direct HTTPS to the published registry IP was also blocked (`curl: (7) Could not connect`). Offline lock generation failed with `ENOTCACHED`. `npm run typecheck` stops because React and its JSX type declarations are absent; `npm run build` stops at that same type-check step before Vite. No npm lockfile or production `dist/` bundle has been produced here. See `FRONTEND_DEPENDENCY_STATUS.md` and run `scripts/install-desktop-deps.ps1` on a network-enabled Windows build workstation.
- **Windows packaging:** no Rust/Cargo/MSVC/WebView2/Windows environment is available here; no Tauri `.exe`/NSIS installer has been produced or tested. The new GitHub Actions workflow is configured but remains unverified until it completes in the connected repository.
- **Production database:** no live PostgreSQL server or Docker engine is available; PostgreSQL row/advisory locking, migrations, dump/restore and concurrency remain unverified against a real server.
- **LAN acceptance:** no Windows PowerShell execution, clinic DNS, trusted CA installation, firewall or multiple PCs are available here.
- **Operational acceptance:** no actual USB restore drill, UPS/power-loss test, printer test or clinic staff acceptance has occurred.

## Build/release changes in 0.4.12

- `apps/desktop/package.json`, `apps/desktop/src-tauri/tauri.conf.json`, `apps/desktop/src-tauri/Cargo.toml` and FastAPI metadata all use version `0.4.12`; `scripts/check-release-version.py` checks this in CI.
- `BUILD_VET_MED_ONE_CLICK.ps1` bootstraps Node.js 22, Rust MSVC and Visual C++ Build Tools using winget, then invokes the shared packaging script.
- `scripts/build-desktop-windows.ps1` verifies Node/npm/Rust/MSVC, runs the frontend dependency/type-check/build gate, and applies a narrow Tauri CSP override for the configured API origin.
- `.github/workflows/windows-release.yml` runs backend tests, Python compile, fresh Alembic migration and a Windows NSIS build. It uploads the installer and SHA-256 manifest.
- Desktop installer generation does not provision the PostgreSQL/API server. Server deployment and the real-world acceptance gates remain separate.
- Release archives exclude runtime data, development SQLite files, uploaded attachments, bootstrap tokens, local certificates/keys, `.env` files and backup archives; a new one-time bootstrap token is created on the server at first startup.
- USB backup/restore PowerShell scripts received safer destination checks, automatic post-create verification and an active-API guard. Their syntax will be parsed and their behavior still must be executed on Windows; the ZIP does not count as a successful USB/restore drill.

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
