# Vet med 0.4.21 — Windows build and clinic trial deployment

## Current source and release status

- Source candidate: `0.4.21` (PR #14 and PR #15 merged into `main`; release pending).
- Latest published installer: `v0.4.20`.
- Workflow #131 passed all four Linux/PostgreSQL jobs, including 86 backend tests, protected-ledger checks, concurrent FEFO dispensing, concurrent supplier-credit collection, concurrent customer-invoice payment, and encrypted backup/restore.
- The first Windows build on that head caught a Tauri version mismatch: Rust `tauri 2.12.7` vs JavaScript `@tauri-apps/api 2.8.0`. The candidate has now been aligned to `@tauri-apps/api 2.12.5` and `@tauri-apps/cli 2.12.6`, and the npm lockfile was regenerated successfully.
- Latest PR head: `d7589624e0c21fa8e8d1bafb13ba181d7868eaa3`. A fresh full CI run, including Windows NSIS installation, launch and uninstall, is required before merge.
- Rust dependencies are locked in `apps/desktop/src-tauri/Cargo.lock` and validated with `cargo metadata --locked`.


## Important: what the EXE contains

The NSIS EXE is the **Windows desktop client only**. It does not install PostgreSQL, the FastAPI clinic API, the clinic TLS certificate, or the firewall rule. A multi-PC clinic deployment needs:

- One Windows server PC running PostgreSQL 17 and the Vet med API.
- One or more Windows client PCs running the Vet med desktop EXE.
- A private clinic LAN with HTTPS trust configured.

All desktop clients connect to one API. Only the server connects to PostgreSQL. Never share a live SQLite file across PCs.

## Download and verify the release

After PR #12 is merged, the `main` push workflow is configured to build and publish `v0.4.20` as a GitHub Release, including:

- `Vet.med_0.4.21_x64-setup.exe`
- `Vet-med-release-manifest.txt`

Download both files from the `v0.4.20` Releases page. Compare the installer SHA-256 with the manifest before distributing it. The installer is not code-signed in the current pipeline; SHA-256 verification confirms file identity, not publisher identity or malware-free status.

## Build from source (Windows 10/11 x64)

On an Internet-connected Windows x64 build PC:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\BUILD_VET_MED_ONE_CLICK.ps1 -ApiBaseUrl https://vetmed.local:8765
```

Or double-click `START_VET_MED_BUILD.cmd`.

The bootstrap/build process checks or prepares the Windows build tools, Node.js 22/npm 10, Rust MSVC and the Tauri NSIS package. It runs the frontend typecheck/build and produces the installer plus a SHA-256 manifest under:

```text
apps\desktop\src-tauri\target\release\bundle\nsis\
```

The desktop npm lockfile is already committed. Do not regenerate it as a prerequisite for this release.

Use the exact API origin that the clinic server certificate covers. The CI release build defaults to `https://vetmed.local:8765`. If the clinic uses another DNS name or IP, the certificate SAN and the client build's `ApiBaseUrl` must match.

## Prepare the clinic server

The following is a server deployment, separate from installing the desktop EXE.

1. Prepare a dedicated Windows server PC and reserve a stable LAN IP.
2. Install Docker Desktop/Engine with Compose, or provide a separately managed PostgreSQL 17 service. The repository's supplied Compose file binds PostgreSQL to `127.0.0.1:5432` only.
3. Copy `.env.example` to `apps/server/.env`. Set a long random PostgreSQL password and use the same value in `VETMED_DATABASE_URL`. Never commit or send this secret file.
4. Configure `VETMED_DATA_DIR` for protected application data. Set `VETMED_BACKUP_DIR` to a dedicated separate drive or approved network backup target; do not use the Windows system drive.
5. From the repository root, start PostgreSQL:

```powershell
docker compose --env-file apps/server/.env up -d postgres
```

6. Run `scripts/start-server.ps1`. It installs the API runtime requirements, runs Alembic migrations, and starts the API. Production mode refuses SQLite.
7. Before a LAN certificate exists, the API binds to loopback only. Create the first administrator from the server PC using the local development UI pointed at `http://127.0.0.1:8765`; use the one-time bootstrap token stored under `apps/server/data/bootstrap.token`.
8. Create the clinic certificate on the server, replacing the sample IP:

```powershell
.\scripts\create-lan-certificate.ps1 -DnsName vetmed.local -ServerIp 192.168.1.10
```

9. Configure DNS or the Windows hosts file so `vetmed.local` resolves to the reserved server IP. Run `scripts/install-api-task.ps1` from an elevated PowerShell window to register the API startup task. Confirm the task and API health endpoint.
10. Copy **only** `apps/server/certs/vetmed-root-ca.crt.pem` to each client PC. Never copy either private key. Trust the CA on each client, configure DNS/hosts, and run `scripts/allow-lan-api.ps1` as Administrator on the server to permit TCP/8765 from the local subnet on the Private profile.

Keep PostgreSQL port 5432 loopback-only. Do not port-forward 5432 or 8765 to the Internet.

## Install client PCs

1. Install the verified `v0.4.20` NSIS EXE on each Windows client PC.
2. Trust the clinic CA certificate on that PC.
3. Confirm `vetmed.local` resolves to the server.
4. Open the app and sign in using an administrator-created account.
5. Open `https://vetmed.local:8765/health/ready` from each client browser and confirm it reports ready before testing the desktop app.

## Clinic trial acceptance

Use dummy owners, dummy animals and fictional financial records only. Do not enter real patient or owner information until the clinic owner accepts the live deployment.

- [ ] Clean installation and first launch on every client PC.
- [ ] Server starts after reboot; API Task Scheduler task recovers after a controlled restart.
- [ ] Every client reaches the same clinic data through HTTPS.
- [ ] Create owner, animal, visit, diagnosis, prescription, vaccination, attachment and follow-up; verify the complete patient file.
- [ ] Create invoices, partial payments, refunds and expenses; verify EGP totals and cashbook.
- [ ] Receive stock, dispense FEFO, adjust stock, perform stocktake, return stock and settle a supplier credit note.
- [ ] Test separate staff accounts: a clinical/inventory user without `finance.view` must not see financial values or cashbook records.
- [ ] Test two clients making concurrent updates and verify no duplicate payment, over-collection or stock oversell.
- [ ] Print clinical and financial reports; verify layout, clinic identity and confidentiality.
- [ ] Create an encrypted backup on separate media, verify it, then restore it to an isolated staging environment and inspect records and attachments.
- [ ] Record defects, screenshots, Windows version, number of client PCs and exact reproduction steps.

## Release and safety boundary

GitHub Actions success proves the automated checks passed on the tested commit. It does not certify the clinic network, Windows service account, firewall, printers, physical backup media or real clinic workflows. Keep the pilot on dummy data until all applicable clinic acceptance items pass.

Restore is destructive and must be rehearsed on staging first. Keep the backup passphrase separate from the backup drive.