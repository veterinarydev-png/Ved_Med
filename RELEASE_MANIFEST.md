# Vet med — Release manifest status

- Latest published Windows version: `0.4.20`
- Current source candidate: `0.4.21`
- Latest published release: https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.20
- Current installer filename when 0.4.21 is released: `Vet.med_0.4.21_x64-setup.exe`

A production release is created only from a matching Git tag (for example `v0.4.21`). A push to `main` runs validation/build jobs but must not overwrite release assets. The Windows workflow verifies package/Tauri/Rust/FastAPI version consistency, builds the NSIS installer, and uploads the installer with its SHA-256 manifest only on a version-tag run.

SHA-256 verifies that a downloaded file matches the published manifest; it does not establish publisher identity. The current pipeline does not code-sign the installer.
