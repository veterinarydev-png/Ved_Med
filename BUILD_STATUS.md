# Vet med — Build & Acceptance Status

Source: 0.4.17 candidate | Snapshot: 23 November 2026
Base: `main` includes merged inventory release increment 0.4.16
Feature branch: `phase-2/backup-restore`
Pull request: [#4](https://github.com/veterinarydev-png/Ved_Med/pull/4) open as draft; latest rollback-recovery update awaits fresh CI

## Verified main baseline — 0.4.16 inventory

- PR #3 merged to `main` as commit `90ffeeb5af18892dc0ad01ae1472311872e3d6fd`.
- GitHub Actions run `45225158547` passed on the final 0.4.16 candidate commit.
- Backend/API suite: **68 passed**, one warning.
- Python compilation and release-version consistency passed.
- Fresh SQLite Alembic migration reached `0009_inventory_stock`.
- Frontend TypeScript/Vite production build and Windows x64 NSIS installer build passed.
- Automated clean-runner NSIS install, application launch and uninstall smoke test passed.
- GitHub Release asset publication was skipped on the PR workflow; the latest published installer is still v0.4.14.

## Implemented in 0.4.17 candidate — backup management and recovery hardening

### In-app backup operations
- Server backup destination is explicit through `VETMED_BACKUP_DIR`; the API refuses all operations when this setting is blank or the target is missing. Creating backups requires write access; verifying existing backups requires read access only. Production mode checks that the backup target resides on a different filesystem from the clinic data directory. It does not fall back to the application disk if an external drive is disconnected.
- Permission-gated API supports backup listing, encrypted backup creation and integrity verification; `backups.verify` is an explicit permission key distinct from `backups.create`. Passphrases are sent only for the request and are not stored by the application.
- Arabic desktop backup workspace displays storage status and backup files, creates encrypted backups and verifies a selected file without restoring it.
- Backup create/verify actions are recorded in the append-only audit chain and are visible under the `backups.view` permission.
- VMBK02 backup format includes the database and uploads, chunked AES-256-GCM encryption, Scrypt-derived key, a SHA-256 manifest and safe extraction checks.

### Restore safety
- Restore remains a deliberate offline maintenance operation; no in-session destructive restore endpoint or button is exposed.
- Restore preflights the staged SQLite database with `PRAGMA integrity_check` or a PostgreSQL custom dump with `pg_restore --list` before replacing live uploads/database. SQLite WAL is checkpointed before replacement, SQLite database replacement uses a sibling temporary file and atomic replace; existing upload files are copied into rollback staging rather than renamed across volumes. If automatic rollback fails, the tool attempts to save an encrypted, independently restorable pre-restore recovery snapshot outside the temporary staging directory and reports its path.
- PostgreSQL restore and automatic rollback use `--exit-on-error`; if automatic rollback fails the tool reports that explicitly and instructs the operator to keep the API stopped.
- Added API tests for permission boundaries, create/list/verify, wrong passphrase, path traversal, missing destination fail-closed behavior and verification from a read-only destination.
- Added isolated SQLite recovery drills for database and upload restoration, active-WAL refusal, atomic copy failures and encrypted pre-restore recovery archive persistence.

## 0.4.17 verification still pending
- The previous complete backend run `45233468119` passed **80 tests**, Python compilation, version consistency and fresh SQLite migration. A later safety change added persistent encrypted recovery snapshots and one additional failure-path test; this latest change set must complete a fresh CI run before merge.
- SQLite backup/restore drills passed on the preceding head, including active-WAL refusal and upload restoration. The new encrypted rollback-recovery failure test awaits the next CI run.
- TypeScript/Vite and Windows NSIS build + install/launch/uninstall smoke test must pass for 0.4.17.
- The code path for PostgreSQL dump listing and restore rollback still requires a staging PostgreSQL 17 restore drill. It has not been validated against a real PostgreSQL server in this increment.
- The in-app backup UI requires an operator to set `VETMED_BACKUP_DIR` to a dedicated external filesystem or mounted backup volume accessible to the server. The Windows API-task installer checks that a local backup drive is ready, rejects the Windows system drive, attempts to grant LocalSystem modify access, and resolves relative backup paths consistently.

## Not implemented or not accepted yet
- Destructive restore from the in-app UI; restore deliberately uses the offline PowerShell maintenance procedure.
- Automated backup schedules, retention/rotation policy, backup copying to a second location, cloud replication and restore-point browser.
- PostgreSQL 17 production migration/trigger/concurrency acceptance and simultaneous multi-client FEFO testing.
- Real LAN DNS/TLS/CA/firewall and offline/restart testing.
- Full role-based clinical/finance/inventory workflow E2E, physical clinic-PC acceptance and clinician approval.
- Google sign-in, phone OTP and application cloud sync.
- Inventory item editing/deactivation, supplier returns/credit notes, package conversions and formal stocktake workflow.
- Code signing, SmartScreen assessment, committed `apps/desktop/package-lock.json`, branded print/PDF templates and printer acceptance.

## Decision
0.4.16 inventory is merged and CI-verified. The previous 0.4.17 backend/API job passed 80 tests, but the additional encrypted rollback-recovery change now requires fresh backend and Windows CI. PR #4 remains draft and is not merged. The application is not production-certified. Use test data until PostgreSQL, LAN, backup/recovery, permissions and controlled clinic-pilot acceptance gates pass.

## Pipeline
0.4.16 inventory -> 0.4.17 backup management/recovery hardening -> offline PostgreSQL 17 restore drill -> inventory maintenance/returns/stocktake -> Auth/RBAC hardening -> LAN/TLS -> Cloud Sync -> E2E/Security/Performance -> Clinic pilot -> Release candidate.
