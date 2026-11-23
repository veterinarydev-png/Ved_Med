# Vet med — Build & Acceptance Status

Source: 0.4.14 | Verified: 23 November 2026
Commit: 3e12cb007b0ea1a0311d7e3ffdd7ec8d1e84c77b
Release: https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.14
CI run: https://github.com/veterinarydev-png/Ved_Med/actions/runs/45122270536

## Verified
- 53 backend/API tests passed (one warning); Python compile passed.
- Fresh SQLite Alembic smoke test reached 0007_egyptian_pound_only.
- 18 PowerShell scripts passed syntax parsing.
- TypeScript `tsc --noEmit`, Vite 6.3.5 production bundle, and Windows x64 NSIS build passed.
- Installer and SHA-256 manifest were published as v0.4.14 Release assets.
- Installer: Vet.med_0.4.14_x64-setup.exe
- Recorded SHA-256: 225B332DF61DA0A9E1F3FBD38DF555D410892E85C5399FBBDEE0BF4D8BAD8314

This is a desktop client installer only, not a clinic server installer.

## Not yet accepted
- Clean Windows install, first launch, API connection, restart, upgrade and uninstall.
- PostgreSQL 17 migrations, constraints, locks and concurrent multi-client writes; CI migration test is SQLite-only.
- Real LAN DNS/TLS/CA/firewall and offline/restart testing.
- Full role-based clinical/finance workflow E2E.
- PostgreSQL plus attachment backup/restore drill on separate staging server.
- Full negative-permission security review and clinician workflow approval.
- Commit apps/desktop/package-lock.json; none is currently present.
- Code signing and clean-install SmartScreen assessment.

## Not implemented in this baseline
Expenses/cashbook; inventory/stock; Google sign-in; phone OTP; cloud sync; in-app backup/restore; in-app server/LAN setup wizard.

## Decision
0.4.14 is a successfully built development installer, not a production-certified clinic system. Use dummy data only until Windows, PostgreSQL, LAN, permissions and recovery gates pass.

## Pipeline
Phase 0 stabilization -> Phase 1 Windows acceptance -> Phase 2 PostgreSQL 17 -> Phase 3 LAN/TLS -> Phase 4 workflow E2E -> Phase 5 backup/restore -> Phase 6 controlled pilot 0.5.0.
