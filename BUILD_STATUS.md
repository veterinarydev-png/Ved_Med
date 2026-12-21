# Vet_Med — Build & Acceptance Status

**Snapshot:** 20 December 2026  
**Source candidate:** `0.4.21`  
**Latest published installer:** `v0.4.20`  
**Automated V1 acceptance:** PASS  
**Real-clinic field acceptance:** PENDING  
**Decision:** Do not replace the clinic's existing system yet. The automated software gates passed; physical LAN, external-media restore, actual clinic hardware, and doctor sign-off remain untested.

## Repository state

- Primary repository: `veterinarydev-png/Ved_Med`.
- Main branch baseline: `1c72be72a49ec9de3204d87f523fb50dbf1ef1e8`.
- All review changes are isolated on `audit/v1-readiness-2026-12-20`; main has not been modified or merged.
- The branch adds `.github/workflows/vetmed-v1-acceptance.yml`, the hardening fixes, migrations, test updates, and the audit/history documents.
- The secondary test mirror is not used for this acceptance run.

## Pull request

- PR #40: [V1 readiness audit: security hardening and automated acceptance](https://github.com/veterinarydev-png/Ved_Med/pull/40).
- State: open, mergeable, not merged.
- Head branch: `audit/v1-readiness-2026-12-20` (see PR #40 for the live SHA); base main SHA: `1c72be72a49ec9de3204d87f523fb50dbf1ef1e8`.
- 22 changed files; the live commit count is shown on PR #40. Main remains unchanged until review/merge.

## Automated acceptance evidence

Run: [#50688119398](https://github.com/veterinarydev-png/Ved_Med/actions/runs/50688119398)  
Result: **success — all 11 jobs passed**.  
Workflow event SHA and reviewed PR head: `6c9c796be9d05867d0330a8fc4ba70c1cbd32601`. Windows job and full workflow completed successfully on this PR revision.

| Gate | Result |
|---|---|
| Backend tests, Python 3.12 | 231/231 passed |
| Backend tests, Python 3.14 | 231/231 passed |
| Deprecation warnings treated as errors | Passed |
| Frontend TypeScript + production build | Passed |
| npm audit | Passed |
| pip-audit | Passed |
| SQLite migrations | Passed |
| PostgreSQL 17 migrations through Alembic head 0016 | Passed |
| PostgreSQL runtime-role isolation | Passed |
| PostgreSQL inventory/finance concurrency | Passed |
| Encrypted PostgreSQL backup and restore | Passed |
| Windows Server 2025 protection of unrelated PostgreSQL installations | Passed |
| Windows Server 2022 NSIS build | Passed |
| Windows install, launch, UI smoke and uninstall | Passed |
| Clean Windows first-run PostgreSQL 17/API/TLS provisioning | Passed |
| Final V1 automated acceptance gate | Passed |

The Windows first-run test also verified a standard non-admin user could trust the LocalMachine root CA and complete HTTPS health checks on localhost and the server LAN address.

## Candidate installer

- Artifact: `vet-med-v1-installer-15.zip`, Artifact ID `17391383719`.
- [Open the successful Actions run](https://github.com/veterinarydev-png/Ved_Med/actions/runs/50686135217).
- Artifact ZIP size: 2,074,366 bytes; GitHub retention until 27 December 2026.
- Installer: `Vet med_0.4.21_x64-setup.exe`.
- Installer size: 2,092,441 bytes.
- Build time: `2026-12-20T22:31:21.8178380+00:00`.
- API origin: `https://vetmed.local:8765`.
- Installer SHA-256: `959647E2FEC7FFC14357DFEB1A8DD2EEC84759FB498920F47452F5494A496C72`.
- Manifest SHA-256: `2d8c099e13a9fdb63b7fb31c85992a7672d1a8e432cca13c5b8ab9fdbfd68386`.
- Code signing: **not configured**. The SHA-256 proves file integrity only, not publisher identity.

This is a CI candidate artifact, not a published GitHub Release. The latest published installer remains v0.4.20.

## Additional review scope and exclusions

This run verifies the 11 jobs in the V1 acceptance workflow on the PR head SHA above. It is not a complete line-by-line audit of every legacy source file in the repository. This PR changes 22 files; source, tests, workflow, migration and documents were reviewed in the PR scope.

The current workflow does not run dedicated CodeQL/SAST, secret-scanning, Rust `cargo audit`, measured coverage thresholds, or a long-duration load/soak test. Do not interpret npm/pip audits as coverage for Rust or application source code.

## Fixes made during this review

- Upgraded vulnerable/outdated dependencies: cryptography 50, Pillow 13, Vite 6.4.6; npm and Python dependency audits now pass.
- Replaced deprecated `asyncio.iscoroutinefunction` use with `inspect.iscoroutinefunction` for Python 3.14.
- Updated the Windows installer contract test to target the actual V1 acceptance workflow.
- Added streamed ASGI request-body limits: 26 MiB for attachment requests and 6 MiB for profile-photo requests, including chunked requests.
- Added 30-day retention for login-attempt records, deleting at most 500 old rows per login, plus an IP lookup index.
- Added Alembic migration `0016_login_attempt_ip_index`; made it safe when metadata bootstrap already created the index.
- Updated PostgreSQL acceptance and backup/restore scripts to expect migration head 0016.
- Added automatic npm lockfile synchronization on the audit branch before Windows packaging.
- Added a field acceptance checklist and full commit-history CSV.

## Remaining field-only acceptance

These cannot be proven by GitHub-hosted runners:

1. Install and restart on the actual clinic server PC and actual Windows client PCs.
2. Test a real two-PC private LAN, concurrent edits, disconnect/reconnect and server restart.
3. Restore an encrypted backup to a physically separate device/media destination and verify all attachments and records.
4. Test the clinic's printers/peripherals and the doctor's/reception workflow.
5. Run a controlled parallel period while the existing system remains the source of truth.
6. Obtain explicit clinic-owner/doctor sign-off before V1 becomes the primary system.

Use [VET_MED_FIELD_ACCEPTANCE_CHECKLIST.md](VET_MED_FIELD_ACCEPTANCE_CHECKLIST.md). Do not put real patient-identifying data in GitHub issues or test artifacts.

## V2 boundary

Cloud/hybrid sync, failover and Android remote management are not V1 blockers. PR #29 remains a separate Draft and must not be represented as production-ready.
