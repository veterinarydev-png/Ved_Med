> **Historical review — 22 November 2026, version 0.4.11.** The findings below describe that review snapshot, not the current source tree. Do not use its old test counts or incomplete-feature list as current facts. Current acceptance status is maintained in [BUILD_STATUS.md](../BUILD_STATUS.md).

# Vet med 0.4.11 — Five independent review passes

**Review date:** 22 November 2026  
**Scope:** Source code and tests available in this workspace. These passes are source-level reviews; they do not substitute for production Windows/PostgreSQL/LAN acceptance.

## 1. Security and privacy review

**Question:** Can a staff user read or modify data outside the permissions granted to that account?

**Findings and actions:**

- Found that `audit.view` could expose old/new medical field values for records whose source-module view permission was absent. Added source-module permission filtering in the audit endpoint and a regression test proving that visit/diagnosis/history/finance values remain hidden until the matching view permission is granted.
- Found that unauthenticated `/api/clinic` returned email, address and license details. Split out `/api/public/clinic` for limited login branding; `/api/clinic` now requires `clinic.manage`.
- Checked that authentication uses Argon2id password hashes, opaque session tokens stored as SHA-256 digests, expiry/revocation and login throttling.
- Checked that backup archives use authenticated encryption and extraction rejects traversal, links and special files; uploads are bounded and use random stored names with scoped retrieval.
- Confirmed the audit chain is tamper-evident and database triggers block ordinary audit-row updates/deletes. It is not immutable against a privileged database/Windows administrator; external signed checkpoints are still absent.

**Outcome:** The two identified application-level privacy gaps were fixed and covered by tests. External penetration testing, Windows ACL review and privileged-server tamper controls remain open.

## 2. Clinical-data integrity review

**Question:** Can the API accept obviously incoherent or malformed clinical inputs?

**Findings and actions:**

- Reject future pet birth dates.
- Require timezone-aware timestamps for visits, procedures, diagnostic tests, anesthesia, hospital admission, follow-ups and vaccination events.
- Reject non-positive vaccine dose/volume values, a batch expiry date before administration, and booster time that is not later than administration.
- Bound medical-history list sizes and item lengths; bound visit/vital text; reject blank mandatory complaint, diagnosis, test, procedure, hospitalization, vaccine and prescription fields.
- Validate prescription required fields and owner email syntax.

**Outcome:** Source-level validation and tests cover these cases. This does **not** verify the medical correctness of a diagnosis, drug, dose, route, species-specific normal range or treatment. No automated prescribing or clinical decision-support engine is certified.

## 3. Finance and concurrency review

**Question:** Can concurrent operations corrupt balances or relabel historical monetary values?

**Findings and actions:**

- Existing invoice payment/refund code uses row locking and server-side balance checks; amount precision and payment method are validated.
- Each invoice keeps its currency and clinic identity as an issue-time snapshot; later edits to clinic name/contact do not change an old receipt.
- Added a shared PostgreSQL advisory transaction lock around clinic-profile edits and invoice creation. This prevents the first invoice and a currency edit from racing each other.
- Added/retained tests for overpayment, partial payments/refunds and immutable historical snapshots.

**Outcome:** SQLite/API tests pass, but the advisory lock and true multi-client race must still be exercised on PostgreSQL. There is no completed cash reconciliation, expense ledger or inventory accounting module.

## 4. Frontend and clinic-workflow review

**Question:** Does the visible application respect permissions and show the true state of its server?

**Findings and actions:**

- Owner lists are fetched only when `owners.view` is available; the medical-files navigation is hidden when the user's available permissions cannot support the owner-to-pet workflow.
- Dashboard owner information is hidden from accounts lacking owner-view permission.
- The desktop online indicator now polls `/health/ready`, which checks the database and writable attachment storage, instead of treating a basic API liveness response as proof of readiness.
- Unauthenticated startup fetches only redacted clinic branding. Once authenticated, clinic details are loaded through the protected endpoint.
- TypeScript/TSX syntax checks pass for all 9 source files.

**Outcome:** The source-level UI permission and readiness issues reviewed here are fixed. Full React type-check, Vite build, keyboard/accessibility pass, full role-based UI walkthrough and English/LTR localization remain incomplete because npm dependencies could not be installed in this environment. The current UI remains Arabic-first.

## 5. Deployment, backup and recovery review

**Question:** Can the source be installed, operated offline on a LAN, backed up and restored after failure?

**Findings and actions:**

- Reviewed startup, HTTPS certificate, CA trust, firewall, backup and restore scripts.
- Backup tests cover VMBK02 streaming AES-256-GCM, Scrypt key derivation, manifest hashes, wrong passphrases, archive traversal, SQLite restore and VMBK01 compatibility.
- Fresh Alembic migration reached revision `0006_invoice_clinic_snapshot` in a temporary SQLite database.
- Source supports PostgreSQL-only production mode; SQLite is explicitly development/test only.

**Outcome:** Windows PowerShell, PostgreSQL, Docker, Rust/Cargo/MSVC, client PCs, printers and USB hardware are not available in this environment. Therefore the Windows installer, PostgreSQL migrations/locks, LAN TLS, multiple-PC operation, PostgreSQL restore, power-loss recovery and physical media drill are **not verified**.

## Release verdict

`0.4.11` is a strengthened development source package with **53 passing backend/API/schema tests**. It is not a clinic-ready production release. Production approval requires the external acceptance gate in `BUILD_STATUS.md`; do not use live patient records before those gates pass.


## 0.4.11 build/release follow-up review

- Aligned `package.json`, `tauri.conf.json`, `Cargo.toml` and the FastAPI metadata version to `0.4.11`.
- Added a Windows CI workflow with independent backend tests, Python compilation, fresh Alembic migration and NSIS installer build jobs. The workflow is configured but has not yet run in the user's GitHub repository.
- Added a build-time Tauri CSP override that whitelists the exact `VITE_API_BASE_URL` origin; previously, changing the API origin to a private LAN IP would have left the static CSP permitting only the default DNS name and loopback.
- Reviewed the one-click build prerequisites against current Tauri Windows requirements: MSVC C++ build tools, Rust MSVC target and WebView2 support.
- Confirmed that the desktop build script is not a complete server installer. PostgreSQL/API deployment, Windows service operation, LAN TLS, live restore and multi-PC concurrency remain separate acceptance gates.

**0.4.11 verification in this environment:** 53 backend tests passed; Python compile passed; a fresh SQLite Alembic migration reached `0006_invoice_clinic_snapshot`. The npm type-check, Vite bundle and Tauri EXE remain unverified because npm registry access and Windows/MSVC are unavailable in this workspace.


## 0.4.11 deployment safety follow-up

- Removed local development database, bootstrap token, upload data and generated Python cache files from the release archives. The one-time bootstrap token is generated on the clinic server at first startup.
- USB backup now checks that the destination is a ready removable drive distinct from the Windows system volume, finds the newly created `.vmbak`, and immediately runs its integrity verifier. An explicit override exists for external USB SSD/HDD devices that Windows reports as fixed drives.
- Destructive restore now refuses to run when TCP/8765 still has a listener or the `VetMed API` scheduled task is running; it also verifies the selected backup path exists.
- These changes were source-reviewed and packaged. Windows PowerShell parsing, real removable-media behavior, PostgreSQL restore and recovery remain unverified until the Windows acceptance run.
