# Vet med — Build & Acceptance Status

**Snapshot:** 7 December 2026  
**Source version:** `0.4.21` candidate  
**Latest published Windows installer:** `v0.4.20`  
**Production decision:** NOT APPROVED — controlled dummy-data testing only.

## Source of truth

- Main repository: `veterinarydev-png/Ved_Med`
- Current Local V1 candidate: [PR #26](https://github.com/veterinarydev-png/Ved_Med/pull/26)
- Candidate branch: `work/local-v1-port-revalidation-2026-12-05`
- Functional fixes currently on the branch: `234ca7c31dfeb44e74011cbc48df6cad2e1720fa`
- This branch is the source for the next acceptance run. Any docs-only follow-up does not change application binaries; the workflow run must still be tied to its exact selected head SHA.

## Git and release state

- PR #23 (primary administrator and first-login password policy) was merged into `main` on 5 December 2026.
- PR #26 is the focused Local V1 candidate. It includes Windows setup/client-join packaging, local PostgreSQL 17 provisioning, TLS handling and invoice-to-inventory posting. It remains Draft until every exact-head job and manual clinic acceptance gate passes.
- PR #25 is an earlier overlapping Local V1 candidate. Do not merge #25 and #26 together.
- PR #29 combines Local, Cloud and Hybrid work. Its own description says inbound Hybrid events are staged but not applied, and conflict resolution, attachment sync and automatic Local↔Cloud failover are incomplete. It is not a substitute for Local V1 acceptance.
- PRs #27/#28 cover Cloud readiness/testing and are outside the Local V1 release scope.
- Do not publish `v0.4.21` while it is a candidate. The last published Windows installer remains `v0.4.20`.

## Last completed exact-head evidence

Workflow run [#47850382178](https://github.com/veterinarydev-png/Ved_Med/actions/runs/47850382178) on SHA `36bbd9d3f6ba96b86a573eb3ae0526ca37fc6f09`:
- Backend: 185 passed, 0 warnings.
- Frontend typecheck/production build: passed.
- PostgreSQL 17 migrations and append-only checks: passed.
- PostgreSQL 17 inventory/finance concurrency: passed.
- Encrypted PostgreSQL + attachment backup/restore: passed.
- Existing PostgreSQL installation protection: passed.
- Windows NSIS build, install, FlaUI UI smoke, launch and uninstall: passed.
- Windows first-run server provisioning failed because the disposable GitHub runner's active network profile was Public. Vet med correctly refused to configure its LAN endpoint/firewall on a Public network. The follow-up test log read also hit an ACL denial and masked the original failure detail.

These results apply only to SHA `36bbd9d`; they are not a pass for the newer candidate.

## Fixes awaiting the next acceptance run

Commit `234ca7c31dfeb44e74011cbc48df6cad2e1720fa`:
- Preflights the server's Private IPv4 network before stopping services, installing PostgreSQL or Python packages. Invalid/untrusted network setup now fails early.
- Prepares the disposable Windows Server 2022 GitHub runner's selected default-route interface as Private in the test harness only. The production app still rejects Public networks.
- Makes test-log retrieval best-effort so an ACL/read failure cannot hide the original first-run error.
- Changes CI economics: PR pushes no longer start the full Windows pipeline; Windows acceptance runs on main/tags or an explicit manual dispatch on a frozen branch.
- Keeps a short-retention QA installer artifact (3 days) after NSIS install/UI smoke and before the first-run gate.
- A successful manual full acceptance can publish a QA-only Draft Release tied to the tested SHA. It does not publish the production version tag.

**No acceptance run has yet executed on this new candidate.**

## Local V1 automated gates

The full release workflow includes:
- Frontend TypeScript check and Vite production build.
- Backend pytest with Python/Starlette deprecations treated as failures, compileall and fresh migration smoke test.
- PostgreSQL 17 full migrations and append-only acceptance.
- PostgreSQL 17 concurrent FEFO/inventory/finance acceptance.
- PostgreSQL 17 encrypted database + attachment backup/restore acceptance.
- Windows 2025 protection test for existing PostgreSQL installs.
- Windows Server 2022 NSIS build, installer install/launch/uninstall, FlaUI UI smoke and real first-run provisioning.
- SHA-256 release manifest and QA artifact availability for three days.

## Economical CI procedure

1. Finish code changes and freeze the PR branch.
2. Open GitHub Actions → **Vet med — Windows release**.
3. Choose **Run workflow**, select branch `work/local-v1-port-revalidation-2026-12-05`, and leave `run_full_acceptance=true`.
4. Do not push another commit while this expensive run is executing.
5. If one independent job fails and code is unchanged, rerun only that failed job.
6. Download the short-retention QA artifact if the NSIS build and UI smoke pass. It is a test candidate, not commercial approval.
7. Only a completely green full run plus real clinic LAN/Windows acceptance can move the PR toward merge and production release.

Documentation-only changes do not run the pipeline. Routine PR commits do not automatically consume Windows runner minutes. Pushes to `main` or version tags still invoke the full release gate.

## Production blockers still requiring evidence

1. A complete green workflow for one exact commit SHA, including NSIS and first-run Windows jobs.
2. Revalidation of CA trust in Windows `LocalMachine\\Root` under the real elevated setup flow. Earlier candidate runs showed `Access is denied`; Linux tests cannot prove that machine-store write is fixed.
3. Clean Windows 10 and Windows 11 x64 install/upgrade acceptance outside GitHub runners, including first/main PC server setup and a separate employee-PC join.
4. Real LAN test with at least two independent client devices, not just a TestClient or loopback simulation.
5. Full clinical, inventory and EGP finance acceptance through the actual desktop UI, including print/export.
6. Backup restore drill to a separate destination and proof of restored database relations, attachments, audit chain, stock and financial balances.
7. Authenticode code-signing and SmartScreen/Publisher validation for the distributed installer.
8. Branch protection and required status checks on `main`; at the last repository inspection, `main` was unprotected and had no required checks.
9. Verified release manifest/checksum tied to the built artifact's exact source SHA.

## Scope boundaries

Local V1 is the immediate product target. It must operate offline on a clinic LAN with one host and independent client PCs. Cloud backup, online database services and Hybrid event synchronization need separate feature/release gates. Hybrid must not be described as bidirectional synchronization or failover until inbound apply, idempotency, ordering, conflict handling, attachment transfer, recovery and split-brain prevention are implemented and accepted against a live staging environment.

## Release rule

No production tag and no real clinic data until every gate in `docs/PRODUCTION_RELEASE_ROADMAP_AR.md` passes on the same immutable commit and the clinic acceptance record is signed off.
