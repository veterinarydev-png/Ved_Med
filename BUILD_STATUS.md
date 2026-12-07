# Vet med — Build & Acceptance Status

**Snapshot:** 7 December 2026  
**Source version:** `0.4.21` candidate  
**Latest published Windows installer:** `v0.4.20`  
**Production decision:** NOT APPROVED — controlled dummy-data testing only.

## Source of truth

- Main repository: `veterinarydev-png/Ved_Med`
- Current Local V1 candidate: PR #26
- Candidate branch: `work/local-v1-port-revalidation-2026-12-05`
- Latest recorded commit: `1484aa267c8482f02f721c68285f01a85d6fc3a8`
- Current CI run for the recorded commit: [GitHub Actions run #47849563153](https://github.com/veterinarydev-png/Ved_Med/actions/runs/47849563153)
- Refresh this document from the exact current PR head and its workflow jobs whenever the branch changes. Results from older SHAs are not evidence for the current SHA.

## Git and release state

- PR #23 (primary administrator and first-login password policy) was merged into `main` on 5 December 2026.
- PR #26 is the focused Local V1 candidate. It includes Windows setup/client-join packaging, local PostgreSQL 17 provisioning, TLS handling and invoice-to-inventory posting. It remains Draft until every exact-head job and manual acceptance gate passes.
- PR #25 is an earlier overlapping Local V1 candidate. Do not merge #25 and #26 together.
- PR #29 combines Local, Cloud and Hybrid work. Its own description says inbound Hybrid events are staged but not applied, and conflict resolution, attachment sync and automatic Local↔Cloud failover are incomplete. It is not a substitute for Local V1 acceptance.
- PRs #27/#28 cover Cloud readiness/testing and are outside the Local V1 release scope.
- Do not publish `v0.4.21` while it is a candidate. The last published Windows installer remains `v0.4.20`.

## Latest verified failure history

The previous exact-head run on `91b7cb98344feabdff5c4cac96fec7c9c967fbc7` failed:
- Backend: 184 passed, 1 failed, 17 warnings.
- The failing TLS SAN test had incomplete fixture data: preflight correctly required the clinic root CA, but the negative test supplied only a mocked leaf certificate.
- Other warnings were the Starlette TestClient legacy httpx path, Alembic's missing `path_separator`, and deprecated SQLite date/datetime adapters.

Fix commit `1484aa267c8482f02f721c68285f01a85d6fc3a8` addresses those findings:
- Creates a real wrong-host leaf certificate signed by a valid temporary CA in the SAN-negative test.
- Restores only the FastAPI dependency override and test session factory changed by the fixture; it no longer clears unrelated overrides or leaves a disposed test session factory on the global app.
- Moves TestClient to `httpx2`.
- Adds Alembic `path_separator = os`.
- Uses explicit ISO-8601 strings in raw SQLite migration fixture inserts.
- Promotes Python and Starlette deprecation warnings to CI failures.

The first workflow on `1484aa267c8482f02f721c68285f01a85d6fc3a8` then exposed a dependency-consumer mismatch in the PostgreSQL concurrency probe: it still imported legacy `httpx` after the dev dependency moved to `httpx2`. The probe is now changed to `import httpx2 as httpx`. The new exact-head CI run must prove this correction; the interrupted/failed intermediate run is not a pass.

## Local V1 automated gates

The Windows release workflow includes:
- Frontend TypeScript check and Vite production build.
- Backend pytest, compileall and fresh migration smoke test.
- PostgreSQL 17 full migrations and append-only acceptance.
- PostgreSQL 17 concurrent FEFO/inventory/finance acceptance.
- PostgreSQL 17 encrypted database + attachment backup/restore acceptance.
- Windows 2025 protection test for existing PostgreSQL installs.
- Windows NSIS build, installer install/launch/uninstall, FlaUI UI smoke and first-run setup.

The Windows release job depends on the automated checks above. Passing only frontend or backend tests is not a release pass.

## Production blockers still requiring evidence

1. A complete green workflow for one exact commit SHA, including NSIS and first-run Windows jobs.
2. Revalidation of CA trust in Windows `LocalMachine\\Root` under the real elevated setup flow. Earlier candidate runs showed `Access is denied`; Linux tests cannot prove that machine-store write is fixed.
3. Clean Windows 10 and Windows 11 x64 install/upgrade acceptance outside GitHub runners, including first/main PC server setup and a separate employee-PC join.
4. Real LAN test with at least two independent client devices, not just a TestClient or loopback simulation.
5. Full clinical, inventory and EGP finance acceptance through the actual desktop UI, including print/export.
6. Backup restore drill to a separate destination and proof of restored database relations, attachments, audit chain, stock and financial balances.
7. Authenticode code-signing and SmartScreen/Publisher validation for the distributed installer.
8. Branch protection and required status checks on `main`; at the last repository inspection, `main` was unprotected and had no required checks.
9. Refreshed user guides and a verified release manifest/checksum tied to the built artifact's exact source SHA.

## Scope boundaries

Local V1 is the immediate product target. It must operate offline on a clinic LAN with one host and independent client PCs. Cloud backup, online database services and Hybrid event synchronization need separate feature/release gates. Hybrid must not be described as bidirectional synchronization or failover until inbound apply, idempotency, ordering, conflict handling, attachment transfer, recovery and split-brain prevention are implemented and accepted against a live staging environment.

## Release rule

No production tag and no real clinic data until every gate in `docs/PRODUCTION_RELEASE_ROADMAP_AR.md` passes on the same immutable commit and the clinic acceptance record is signed off.
