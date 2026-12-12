# Vet med — Release manifest status

- Latest published Windows version: `0.4.20`
- Current source candidate: `0.4.21` (unreleased; not production-approved)
- Latest published release: https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.20
- Expected installer filename for a future 0.4.21 release: `Vet.med_0.4.21_x64-setup.exe`
- Primary source commit reviewed on 11 December 2026: `53cbf68bb456688c1a9746b190d2de67b90bb4cf`
- Test mirror Workflow #22 passed 7/7 jobs on mirror SHA `4c399cebea4ea1b6cc9711066ec2062a57f416212f45b6a292dd4b42bf7c134f`; this is not an exact SHA match to primary `main`.

A production release may be created only from a matching version tag after exact-source automated validation and all Windows/clinic acceptance gates pass. A push to `main` must not overwrite release assets. The primary repository intentionally has no Actions workflow; CI runs in the designated test mirror.

SHA-256 verifies file identity, not publisher identity. The current pipeline does not code-sign the installer. Authenticode signing, SmartScreen publisher validation, real two-PC LAN, reboot/recovery, separate-destination backup restore and clinic-owner approval remain release gates.
