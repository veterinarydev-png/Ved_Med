# Vet med — Veterinary Clinic Management System

**Source version:** `0.4.21` candidate  
**Target:** Windows desktop clients + one local clinic API + one central PostgreSQL database  
**Network model:** Multi-device LAN; ordinary clinic operation does not require Internet.

Vet med is built around a longitudinal medical record for every animal, linked to its owner. Client PCs connect to the API; only the server connects to PostgreSQL. Do not share a live SQLite file across PCs.

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for system, module and patient-workflow diagrams, [`docs/UI_INTERACTION_AUDIT.md`](docs/UI_INTERACTION_AUDIT.md) for visible actions and permission gates, and [`docs/CLINIC_TRIAL_AR.md`](docs/CLINIC_TRIAL_AR.md) for the Arabic server/client deployment and clinic acceptance checklist.

> **Release status (9 December 2026):** `v0.4.20` remains the latest published Windows installer. Source version `0.4.21` is in `main` as an unreleased candidate. PR #26 (Local V1: Windows first-run server provisioning, client joining, and atomic invoice-to-inventory posting) was merged on 9 December, but this newer source head has not yet passed a complete exact-commit acceptance run. The primary repository intentionally has no GitHub Actions workflows; the agreed CI test target is the secondary repository `mahmoudfarhatwork-hub/Ved_Med`, with passing evidence required before moving a tested commit back to this primary repository. Production acceptance remains pending; use dummy data only until every release gate passes.

## What is implemented

### Backend and data

- FastAPI + SQLAlchemy + Alembic; PostgreSQL is mandatory in production mode. SQLite is development/test only.
- Thirty-six application relational tables covering users, permissions, sessions, owners, pets, visits, vitals, diagnoses, prescriptions, vaccinations, diagnostic tests, procedures, anesthesia records/observations, hospitalization, follow-ups, attachments/photos, clinic identity, invoices/items/payments, expenses, the EGP cashbook, inventory items/receipts/batches/adjustments, supplier returns/lines/credit settlements, stock movements/dispenses and audit events.
- Authentication is username + password only. There is no public self-registration, phone/email sign-in, phone OTP or Google sign-in. The first administrator is bootstrapped on loopback with a one-time token; the administrator provisions all staff accounts.
- Initial administrator bootstrap restricted to loopback and protected by a one-time token.
- Argon2id password hashing, hashed opaque bearer sessions, session expiry/logout/revocation, login throttling and admin password reset.
- Per-user `module.action` permissions checked on the API. Finance is a separate protected module. Medical report fields are omitted unless the matching view permission is present.
- Owner/pet create, search, view, update and archive routes. Owner, pet and staff profile photos support permission-checked upload, download and deletion. Photo upload validates decoded image bytes, enforces size/dimension limits, re-encodes to strip unnecessary metadata, stores SHA-256, and supports audited replacement/deletion.
- Clinical entry routes for vitals, diagnoses, prescriptions, vaccinations, diagnostic tests, procedures, anesthesia records with monitoring observations, hospitalization, follow-ups and attachments.
- Clinical record update/delete routes (including anesthesia records) with field-level old/new audit entries. Attachments can be uploaded, downloaded and deleted with independent permissions and backup coordination. Search can resolve owners by pet name, patient code or microchip only when the user has pet-view permission. Anesthesia monitoring can be recorded atomically with its parent record. Procedure-to-visit links are validated. Visit deletion is refused while linked clinical items remain. Timeline events and attachment upload/download enforce each module and parent-patient permission separately.
- Editable singleton clinic identity (name, phone, email, address and license) protected by `clinic.manage`, with per-field old/new audit entries. Financial currency is fixed to Egyptian Pound (EGP / ج.م.) at the API, desktop and database layers. Legacy foreign-currency invoice snapshots are never relabeled; migration `0007_egyptian_pound_only` stops for a documented reconciliation.
- Invoices, invoice items, discounts, partial payments and refunds with server-side balance checks and PostgreSQL invoice row locking. EGP-only expenses and an append-only cashbook ledger capture payments, refunds, expenses and a one-time opening balance; historical payments/refunds are backfilled by migration 0008. Inventory purchasing uses batch receipts with supplier, lot, expiry, quantity and unit cost; paid receipts create an ordinary medicines expense and cashbook outflow, while unpaid receipts can be settled once later.
- Inventory tracks medications, vaccines, consumables and equipment by SKU and unit, with batch-level quantity, supplier, cost, lot and expiry. Stock receipts, FEFO issues, adjustments, physical stocktake reconciliation and supplier returns create auditable quantity movements. Versioned package-to-base-unit conversions are merged: receipt conversions are calculated server-side, historical batch snapshots remain immutable, and base-unit costs retain 8-decimal precision. Items can be edited or deactivated while historical batch units/categories are protected. Supplier credit notes support partial/full collection; each actual instalment posts to the same EGP cashbook, with remaining-credit and overcollection controls. Medication prescriptions and vaccine administrations can optionally dispense from stock; paid purchases post to the existing expense/cashbook ledger.
- Append-only audit events with hash chaining and application/DB protection against ordinary edits/deletes. PR #22 adds an administrator-only live staff-activity feed over SSE, incremental cursor retrieval, reconnect handling and a fallback audit event for otherwise-untracked authenticated API requests.
- Private clinic CA / HTTPS certificate generator, LocalSubnet firewall helper, database-backed readiness probe (`/health/ready`) and Windows Task Scheduler scripts for automatic API startup/restart.
- Encrypted backup using chunked AES-256-GCM streaming (VMBK02), Scrypt key derivation, SHA-256 manifests, path-safe extraction, verification, PostgreSQL dump/restore support and rollback preparation for failed restores. Older VMBK01 backups remain readable within a size cap. Local file writes coordinate with PostgreSQL backup locking. Version 0.4.17 adds in-app backup listing, encrypted backup creation and integrity verification against an explicit server-configured destination; destructive restore remains an offline operator procedure.

### Desktop UI

- Tauri 2 + React + TypeScript source for Windows.
- Invoice composer: users with `inventory.view` can choose an active catalogue item to copy its description into an invoice draft line; the default sale price is copied only when the API exposes it under the user's finance-view permission. Manual entry remains available; selecting an item does not dispense stock or create a stock movement.
- Arabic-first RTL shell, login and first-admin setup, dashboard, owner directory, pet records, medical report sections, individual-permission editor with staff avatars and admin photo controls, EGP-only finance UI for invoices, payments, refunds, expenses and cashbook; inventory UI for item search, batches, expiry, receipts, movements, adjustments and one-time receipt settlement; backup workspace for encrypted backup creation, listing and verification; audit view and administrator-managed clinic identity settings.
- Medical report presentation includes history, visits, vitals, diagnoses, prescriptions, diagnostics, procedures, anesthesia records and monitoring observations, vaccinations, hospitalizations, follow-ups and attachment metadata when the current user has the corresponding permissions.
- Owner/pet edit and archive workflows; expanded pet identity fields; edit/delete controls for visits and clinical child records; follow-up completion state; hospitalization discharge; permission-checked attachment downloads and in-app previews for JPEG, PNG, WebP, GIF and PDF; audit old/new value display; A4-oriented browser print layout.
- Clinical entry panel provides forms for medical history, vitals, diagnoses, prescriptions, diagnostics, procedures, anesthesia and an initial monitoring observation, vaccinations, follow-ups, hospitalization and attachments when the user has create/edit permissions. With inventory permissions, medication prescriptions may dispense using FEFO, and vaccine administrations may dispense one complete dose from a single FEFO batch; the actual lot and expiry are copied into the vaccination record. Clinical record management also supports anesthesia record edit/archive deletion under granular permissions.
- The 0.4.13 desktop interface adds a permission-aware patient timeline, follow-up refresh after clinical writes, add/edit/delete actions for anesthesia monitoring observations, audit refresh and hash-chain verification, and an accessible animated mobile navigation drawer with reduced-motion support.
- WhatsApp opens a conversation only; the application does not send messages automatically.
- Print invokes the browser/WebView print dialog and is audit-logged. Dedicated clinic-branded A4 PDF templates are still pending.

## Not finished / not accepted for production

- Latest published Windows installer: `v0.4.20`.
- PR #12 supplier-credit settlement is merged and included in the published `v0.4.20` release.
- The project is not production-certified. Windows CI is not a clinic-PC acceptance test.
- Still required before real clinic data: PostgreSQL staging migration and physical-media restore drill; multi-PC LAN and concurrent-write/restart recovery tests; Windows service account, TLS, firewall and filesystem ACL validation; role-isolation checks with real staff accounts; printer/PDF acceptance; backup retention/off-site copy and clinic-owner approval; code signing and privacy/retention review.
- PR #21 package-unit conversions are merged into source candidate `0.4.21`, but are not included in the published `v0.4.20` installer.
- PR #26 Local V1 is merged into `main`, but invoice-to-inventory posting and first-run/client-join deployment remain release-candidate paths until backend, PostgreSQL concurrency, migration and clean Windows end-to-end tests pass on the exact current SHA.
- Cloud sync and local-to-cloud failover are not implemented. No completed Supabase or Cloudflare R2 integration is present. Encrypted local backup/restore exists; cloud backup, sync, recovery and failover require their own design and acceptance.
- The Android remote-management application (manager dashboard over the cloud) is a planned Vet_Med V2 feature; it is not implemented in the current desktop release.
- Google sign-in and phone OTP are intentionally excluded; account access remains username/password provisioned by the clinic administrator. Owner/clinic phone and email fields remain contact information only.
- Destructive restore remains an offline maintenance operation; in-app backup listing, creation and integrity verification are implemented.
- PR #23 (primary administrator and first-login password policy) was merged into `main` on 5 December 2026. Its earlier run #179 is historical and must not be used as the current release status.
- Duplicate owner/pet merge, consent/emergency workflows, species-specific clinical decision support, branded PDF/receipt templates and English/LTR localization remain incomplete.


## Repository layout

```text
Vet_med/
├── apps/
│   ├── server/          # FastAPI, SQLAlchemy, Alembic, tests, backup/TLS tools
│   └── desktop/         # React + TypeScript + Tauri 2 client
├── docs/                # Security notes and Arabic operating guide
├── scripts/             # Windows setup, start, LAN, TLS, backup, build and tests
├── docker-compose.yml   # PostgreSQL, bound to server loopback only
├── .env.example
├── README.md
└── BUILD_STATUS.md
```

## Requirements

### Server PC

- Windows 10/11 64-bit.
- Python 3.11+ (recommended 3.14.11 for the Windows local-server runtime).
- Docker Desktop with Compose, or a managed local PostgreSQL 17 installation.
- PostgreSQL client tools (`pg_dump`, `pg_restore`) for database backup/restore.
- Reserved LAN IP, stable local DNS name, wired Ethernet and preferably a UPS.

### Client PCs / build workstation

- Windows 10/11 64-bit and Microsoft Edge WebView2 Runtime.
- Node.js 22.x + npm 10.x are required by the current frontend build scripts; the complete frontend build remains unverified until the CI/Windows build passes.
- Rust stable with the `x86_64-pc-windows-msvc` target + Microsoft C++ Build Tools (MSVC) for Tauri Windows packaging.
- Clinic root CA public certificate installed in the Windows `LocalMachine\\Root` trust store by the elevated machine installer; this applies to every Windows account on the PC.

## Build the Windows desktop installer

On a Windows 10/11 x64 build workstation, extract the source package and double-click `START_VET_MED_BUILD.cmd`, or run this command from the project root:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\BUILD_VET_MED_ONE_CLICK.ps1 -ApiBaseUrl https://vetmed.local:8765
```

The script uses winget to install missing Node.js 22, Rust and the Microsoft C++ Build Tools workload, checks/installs the Microsoft WebView2 Runtime when needed, prepares the MSVC environment, installs/checks frontend dependencies, runs TypeScript + Vite, then builds the Tauri NSIS installer and writes a SHA-256 release manifest. Internet access is required for prerequisite/package downloads unless the dependencies are already installed; use `-Registry` for an approved npm mirror. The output is under `apps\desktop\src-tauri\target\release\bundle\nsis`.

The Local V1 source candidate changes the installer flow: on the first/main clinic PC, the NSIS post-install hook can start the elevated first-run setup that installs the dedicated PostgreSQL 17 service and local API; on an employee PC, it launches the clinic-join flow using the server-generated join ZIP. The build script creates the installer; deployment happens when the installer is run. This primary repository does not run GitHub Actions. The designated secondary test repository is `mahmoudfarhatwork-hub/Ved_Med`; its workflow must validate the exact source SHA before that validated revision is copied back here. A local build or draft installer is not proof of production readiness.

## Run backend tests

On the development workstation, create the virtual environment and install the Python requirements, then:

```powershell
cd apps\server
python -m pip install -r requirements-dev.txt
$env:PYTHONPATH = (Get-Location).Path
python -m pytest -q
python -m compileall -q app migrations
```

Or after preparing `.venv`, run `scripts/run-tests.ps1`.

## Single-PC development mode

1. Run `scripts/start-dev.ps1` in one PowerShell window. It starts a loopback-only API with a development SQLite database.
2. Run `scripts/start-desktop-dev.ps1` in a second window.
3. Open the local Vite URL shown in the terminal (normally `http://127.0.0.1:1420`).
4. Use **إعداد المدير لأول مرة** and paste the one-time manager token displayed in the elevated PowerShell window after the installed local server becomes ready. If you need to display it again on the installed host, run `C:\\ProgramData\\VetMed\\scripts\\show-bootstrap-token.ps1` from an elevated PowerShell window. Development mode uses `apps/server/data/bootstrap.token` and the source-tree helper `scripts/show-bootstrap-token.ps1`.
5. This mode is only for development. Do not share the SQLite database with other PCs or use it for live clinic records.

## Prepare the local PostgreSQL server

1. Copy `.env.example` to `apps/server/.env`.
2. Set **two different random secrets**: `POSTGRES_PASSWORD` must match the password in `VETMED_MIGRATION_DATABASE_URL`; `VETMED_DATABASE_URL` must use a separate runtime password. Do not reuse the migration password for the API. Use URL-safe characters or percent-encode reserved characters in both URLs. Never commit or send this file.
3. From the repository root run:

   ```powershell
   docker compose --env-file apps/server/.env up -d postgres
   ```

4. Run `scripts/start-server.ps1` for an interactive foreground launch. It provisions and verifies a separate `vetmed_app` login with DML-only access, uses the migration credential only for Alembic, and starts the API with the restricted runtime credential. Production startup fails closed if the credentials are missing, identical, or the runtime login has elevated database privileges.
5. Before the LAN certificate exists, the API binds to `127.0.0.1` only. From the server PC, open the desktop Vite app locally with `VITE_API_BASE_URL=http://127.0.0.1:8765` and create the first administrator. Then create the LAN certificate and restart the API.

**Existing PostgreSQL Docker volumes:** changing `POSTGRES_USER` or `POSTGRES_PASSWORD` in `.env` does not reinitialize an existing volume. Do not delete the volume or change its owner to follow this example. Keep `POSTGRES_USER` and `VETMED_MIGRATION_DATABASE_URL` set to the actual existing database owner/account, and set only `VETMED_DATABASE_URL` to a new, separate `vetmed_app` login with a different password. `start-server.ps1` will provision that runtime role against the existing database after verifying that the migration account owns it. For a volume created with the older example, the owner is normally `vetmed`.

## Enable HTTPS on the clinic LAN

On the server PC, replace the example IP with the reserved server IP:

```powershell
.\scripts\create-lan-certificate.ps1 -DnsName vetmed.local -ServerIp 192.168.1.10
```

The first-run installer selects an active IPv4 adapter on a Windows `Private` network profile, prefers a physical adapter with a gateway, and scopes the TCP/8765 firewall rule to that adapter and its local subnet. Reserve the selected server IP in the router so it does not change. Public network profiles are rejected; do not change a public/untrusted network to Private merely to bypass this check. The setup creates the clinic CA and server certificate, then restricts the certificate directory with Windows ACLs while preserving access for the elevated setup identity. The private CA key and server private key must stay on the server. The server leaf certificate is valid for 825 days; renew it before expiry with `scripts/renew-lan-server-certificate.ps1 -ServerIp 192.168.1.10` from an elevated PowerShell window on the server. This renews only the leaf certificate under the existing CA, backs up the previous cert/key pair, stops the API, validates the new HTTPS readiness, and rolls back on failure. Existing clients do not need to reinstall CA trust; if the server IP changed, regenerate the clinic join ZIP and rerun the join script on each client so its hosts entry is updated. For an automatic startup task, run `scripts/install-api-task.ps1` as Administrator after PostgreSQL and the `.env` file are ready. The installer applies database migrations using the protected migration credential before registering the task. At startup, the task waits for PostgreSQL to become reachable, verifies the schema is current, validates the ASGI startup lifecycle and TLS key pair, then starts Uvicorn with separate stdout/stderr logs and Task Scheduler restart recovery. The selected `-EnvFile` path is passed through to the startup task. Production installation uses only the runtime packages in `apps/server/requirements.txt`; test tools stay in `requirements-dev.txt`. Without a valid TLS pair the service intentionally binds to loopback only. Check `https://vetmed.local:8765/health/ready` from the server and from each client after certificate trust and join-package setup. To remove only the scheduled task (not clinic data), run `scripts/remove-api-task.ps1`.

The server setup creates a join package containing the public CA certificate and clinic endpoint metadata only. The CA private key and server private key must never be copied to employee PCs.

On each employee PC, run the client join flow as Administrator, select the ZIP generated on the main clinic PC, and compare the displayed verification code with the code shown on the server:

```powershell
.\scripts\join-clinic.ps1 -Interactive
```

The join flow verifies the CA code, installs the public CA into `LocalMachine\\Root`, and configures the clinic hostname. This machine-wide store is deliberate: it keeps the clinic API trusted for ordinary employee accounts even when the installer was elevated by a different administrator account. The standalone `scripts/trust-vetmed-ca.ps1` helper also requires Administrator rights and uses the same verified machine-store implementation.

Build every client against the same DNS name (not an arbitrary IP unless the IP is also included in the certificate SAN and the installer is built with that exact API origin):

```powershell
.\scripts\build-desktop-windows.ps1 -ApiBaseUrl https://vetmed.local:8765
```

Run `scripts/allow-lan-api.ps1` as Administrator on the server to allow TCP/8765 from the local subnet on the Private profile. Keep 5432 loopback-only. Never port-forward either port to the Internet.

## Encrypted USB backup and restore

For the in-app backup workspace, set `VETMED_BACKUP_DIR` in `apps/server/.env` to a dedicated folder on a separate local NTFS volume (for example `E:/VetMedBackups`), then run `scripts/install-api-task.ps1` elevated so the scheduled API task can validate the drive and grant `NT AUTHORITY\\LOCAL SERVICE` the required folder access. Network shares and non-NTFS volumes are not supported by this LocalService configuration. The Windows installer refuses the system drive. Re-run the setup command after changing the destination; it stops the API before changing service ACLs and restarts it after the updated settings are applied. The desktop page can then create an encrypted backup and verify its integrity. A missing/disconnected target fails closed; the API does not silently fall back to the system drive.

Create an encrypted backup manually when needed:

```powershell
.\scripts\backup-to-usb.ps1 -Destination E:\VetMedBackups
```

The tool requests a passphrase of at least 16 characters. Keep the passphrase separate from the USB. Verify the file:

```powershell
.\scripts\verify-backup.ps1 -File E:\VetMedBackups\VetMed_YYYYMMDD_HHMMSS.vmbak
```

Restore is destructive. Stop the API, confirm the target DB and test on staging before touching production:

```powershell
.\scripts\restore-backup.ps1 -File E:\VetMedBackups\VetMed_YYYYMMDD_HHMMSS.vmbak -ConfirmDestructive
```

If automatic rollback also fails during a restore, the tool attempts to create an encrypted pre-restore recovery archive and reports its path. Keep the API stopped and preserve the original backup and recovery archive for manual recovery. A backup is not accepted until a separate restore test has succeeded and its records, files and audit verification have been checked.

## Architecture

```text
Reception PC ─┐
Doctor PC    ─┼── HTTPS / Private Clinic LAN ──> Vet med API ──> PostgreSQL (server PC only)
Admin PC     ─┘                                      │
                                                    ├── Protected attachments
                                                    ├── Audit hash chain
                                                    └── Encrypted backup / restore
```

See `BUILD_STATUS.md`, `FRONTEND_DEPENDENCY_STATUS.md`, `docs/SECURITY_NOTES.md` and `docs/USER_GUIDE_AR.md` before deployment.
