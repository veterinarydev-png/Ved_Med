# Vet med — Build & Acceptance Status

**Snapshot:** 11 December 2026  
**Primary source:** `veterinarydev-png/Ved_Med`, branch `main`  
**Source version:** `0.4.21` candidate (not released)  
**Latest published Windows installer:** `v0.4.20`  
**Production decision:** NOT APPROVED — controlled dummy-data testing only.

## Source and CI evidence

- Primary source-of-truth commit reviewed: `53cbf68bb456688c1a9746b190d2de67b90bb4cf`.
- The latest maintenance commit includes backup, TLS, service-preflight and Windows first-run/acceptance-script changes. It also removes obsolete GitLab CI and the primary repository's Actions workflow files by design.
- Designated test mirror: `inkstick339-spec/Test2_ved_med`. Its Windows release Workflow run #22 completed successfully with **7/7 jobs** on 11 December 2026. The mirror run head is `4c399cebea4ea1b6cc9711066ec2062a57f416212f45b6a292dd4b42bf7c134f`, which is not the same SHA as the primary source commit; treat it as validation evidence for the copied source snapshot, not proof that the primary SHA itself ran in CI.
- [Workflow #22 result](https://github.com/inkstick339-spec/Test2_ved_med/actions/runs/48861265350).
- Do not trigger GitHub Actions in the primary repository. CI remains in the designated test mirror.

## Current implementation and release state

- Local V1 source changes, including Windows first-run/server preparation, client joining and invoice-to-inventory posting, are present in primary `main`.
- `0.4.21` is still an unreleased source candidate. `v0.4.20` remains the latest published Windows installer.
- The NSIS installer is the Windows desktop client. PostgreSQL 17 and the FastAPI clinic service are deployed separately on the clinic server.
- Local + Cloud + Hybrid PR #29 remains a Draft and is not part of accepted Local V1. Hybrid inbound event application, conflict resolution, attachment synchronization and automatic Local↔Cloud failover are not complete.

## Remaining acceptance gates

1. Run the complete automated workflow against the exact primary source SHA after synchronizing it to the test mirror; verify the artifact and manifest.
2. Validate clean Windows 10/11 server and client installation, first-run provisioning, CA trust, firewall and client joining.
3. Demonstrate a real LAN with at least two independent PCs, concurrent operations and recovery after Windows/server restart.
4. Restore an encrypted PostgreSQL database plus attachments to a separate destination; verify medical records, stock, cashbook, financial balances and audit chain.
5. Complete printer/PDF, role-isolation, backup-media and clinic-owner acceptance.
6. Complete Authenticode signing/SmartScreen review, privacy/retention review and security rescan for the exact release candidate.

## Release rule

Do not publish `v0.4.21`, use real clinic data, or describe the system as commercially production-ready until the exact source SHA passes automated and Windows acceptance and all manual clinic gates above are documented.