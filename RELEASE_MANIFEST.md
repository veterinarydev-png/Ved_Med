# Vet med — Latest published release manifest

- Latest published version: `0.4.19`
- Platform: Windows x64 / NSIS
- Installer: `Vet.med_0.4.19_x64-setup.exe`
- Release: https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.19
- Source commit: `cc61886ac9e80e3a786ec37dea162ecd85f4fd56`
- Release workflow: https://github.com/veterinarydev-png/Ved_Med/actions/runs/45356296796
- Installer size: 1,990,700 bytes
- Installer SHA-256 (GitHub Release asset digest): `0BF4B98004C710C6C0B3896C0A74B02CC24DB5225C2190BBBB2B13101C794EC2`
- Published manifest asset SHA-256: `DC2AFE99174D6826E9A628491258D970AA2123D8194FE0E24EFF21E8FB0EBAAE`

## Release scope and limits

`v0.4.19` is the latest published Windows desktop client. The `0.4.20` supplier-credit-settlement candidate is still in PR #12 and has not been published. Its latest PR head `bc8f022ad72e0d6db6f0f9dd58d92cea341a15f2` passed all five CI gates in [workflow #125](https://github.com/veterinarydev-png/Ved_Med/actions/runs/45559094733), but a PR build is not a release asset.

The NSIS installer is the Windows desktop client only; it does not provision PostgreSQL or deploy the FastAPI clinic server. Code signing is not configured. SHA-256 confirms file identity, not publisher identity or that the software is free of vulnerabilities. Use dummy data until the clinic-specific LAN, permissions, printing, backup-media and restore acceptance gates in `BUILD_STATUS.md` pass.
