# Vet med — Build & Acceptance Status

**Snapshot:** 9 December 2026  
**Source version:** `0.4.21` candidate  
**Latest published Windows installer:** `v0.4.20`  
**Production decision:** NOT APPROVED — controlled dummy-data testing only.

## Repository and CI policy

- Primary source of truth: `veterinarydev-png/Ved_Med`, branch `main`.
- Baseline inspected for this maintenance update: `afbf236bb85ee643b9fd0d6d914b994f1a997ea7`.
- GitLab is no longer part of the project CI plan; the obsolete `.gitlab-ci.yml` file is removed.
- The primary repository intentionally contains no GitHub Actions workflows. Do not trigger Actions here.
- The designated test copy is `mahmoudfarhatwork-hub/Ved_Med`. GitHub Actions should run there against an exact copied source SHA. Only commits with reviewed, passing evidence should be transferred back to the primary repository.
- The secondary test workflow is configured in draft PR #8. Run [#48395241012](https://github.com/mahmoudfarhatwork-hub/Ved_Med/actions/runs/48395241012) on source mirror head `67d16a49df6b79425b0ab871e68f8abf821c26dd` failed before job steps started: all five Linux jobs report `runner_id = 0`, no steps and no downloadable logs; the Windows installer job was skipped.
- Earlier run [#47516063559](https://github.com/mahmoudfarhatwork-hub/Ved_Med/actions/runs/47516063559) on 5 December 2026 shows the same no-runner/empty-steps pattern. This is an Actions runner/account execution blocker; it is not evidence that the tests passed or that the source code caused the failures.
- No automated test case has executed on the current source head yet. Local code inspection is not a substitute for a test run.

## Current source/release state

- PR #23 (primary administrator and first-login password policy) is merged.
- PR #26 (Local V1 Windows setup, client join, local PostgreSQL 17 provisioning and invoice-to-inventory posting) was merged into `main` on 9 December 2026. Its merge does not itself prove clean-machine installation or commercial readiness.
- PR #29 (Local + Cloud + Hybrid integration) remains an open Draft and is not merged. Its description explicitly states that inbound Hybrid events are staged rather than applied, conflict handling and attachment synchronization are incomplete, and automatic Local↔Cloud failover is not implemented.
- `0.4.21` is a source candidate only. Do not publish it as a production release. The last published Windows installer remains `v0.4.20`.

## Security regression coverage

The source contains fixes and regression coverage for the previously reported findings, including audit permission filtering/redaction, session revalidation during audit streaming, protected visit deletion, SQLite write/audit serialization, bounded backup manifests, backup/file mutation coordination, and verified TLS for remote PostgreSQL backup/restore.

The maintenance update adds explicit tests for:
- Case-insensitive login throttling across username casing variants.
- Password rotation preserving the current session while revoking other sessions.
- Concurrent old-password login versus password rotation: an old-password session must never remain valid after rotation completes.

These tests are source changes only until a test runner executes them. Do not report them as passing before CI evidence exists.

## Required validation sequence

1. Run backend pytest with deprecation warnings treated as errors, Python compile checks and release-version consistency checks.
2. Run frontend npm clean install, TypeScript check and production build.
3. Run PostgreSQL 17 migrations, append-only database guards and finance/inventory concurrency acceptance.
4. Run encrypted PostgreSQL database + attachment backup/restore acceptance, including wrong-passphrase, integrity and rollback cases.
5. Build the Windows NSIS installer on a clean Windows Server 2022 runner.
6. Run install/launch/uninstall and FlaUI smoke tests, then first-run provisioning and employee-PC join on disposable Windows VMs.
7. Independently test Windows 10/11 installation and a real two-client LAN, then test printer/PDF, permissions, backup restore and financial/stock reconciliation.

## Known production blockers

- No complete green CI run has been verified for the current `main` source SHA.
- Clean Windows first-run provisioning, LocalMachine CA trust, client joining and install/upgrade still need exact-head acceptance.
- Real LAN operation with at least two independent clinic PCs remains to be demonstrated.
- A separate-destination restore drill must prove database relations, attachments, audit chain, stock and financial balances.
- Authenticode signing, SmartScreen publisher validation, privacy/retention review and clinic-owner acceptance remain release gates.
- Cloud backup/sync and Local↔Cloud failover are not accepted as production-ready. PR #29 is not merged and its Hybrid limitations remain.
- The Android remote manager is planned for V2, not part of this V1 acceptance.

## Release rule

A source commit is eligible for transfer from the secondary test repository only after its exact SHA has passing automated and Windows acceptance evidence, a review of all changed files, and a security rescan. Production release additionally requires the real-clinic acceptance gates above.
