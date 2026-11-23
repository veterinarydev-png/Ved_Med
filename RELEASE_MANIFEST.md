# Vet med — Release manifest

- Version: 0.4.14
- Platform: Windows x64 / NSIS
- Installer: `Vet.med_0.4.14_x64-setup.exe`
- Release: https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.14
- Commit: `3e12cb007b0ea1a0311d7e3ffdd7ec8d1e84c77b`
- Actions: https://github.com/veterinarydev-png/Ved_Med/actions/runs/45122270536
- Recorded SHA-256: `225B332DF61DA0A9E1F3FBD38DF555D410892E85C5399FBBDEE0BF4D8BAD8314`

## Verified
53 backend tests; Python compile; version consistency; fresh SQLite migration through `0007_egyptian_pound_only`; 18 PowerShell scripts parsed; TypeScript; Vite 6.3.5 production build; Windows NSIS installer generation; Release asset upload.

## Limits
Development installer only; does not provision PostgreSQL or deploy FastAPI. Migration smoke test used SQLite, not PostgreSQL. Clean Windows install/launch, PostgreSQL 17, LAN multi-device operation and physical backup/restore are not tested. Code signing is not configured. Use dummy data until BUILD_STATUS.md acceptance gates pass.
