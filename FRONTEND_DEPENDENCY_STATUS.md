# Vet med — Desktop dependency and build reproducibility status

**Source candidate:** `0.4.20` — PR #12 (open, not merged)  
**Latest published Windows installer:** `v0.4.19`

## JavaScript / frontend dependencies

- The repository contains `apps/desktop/package-lock.json` with lockfile version 3, aligned to desktop package version `0.4.20`.
- The supported toolchain is Node.js 22.x and npm 10.x; the package pins npm `10.9.2`.
- `scripts/install-desktop-deps.ps1` uses `npm ci` when the lockfile exists. It does not regenerate or silently rewrite the committed lockfile during a normal build.
- The Windows release workflow performs TypeScript type-checking and a Vite production build before packaging Tauri.

## Rust / Tauri dependencies

- `apps/desktop/src-tauri/Cargo.lock` is now committed for the Tauri application.
- The lockfile was generated and validated by the **Generate desktop Rust lockfile** workflow (run `45831571900`).
- `scripts/build-desktop-windows.ps1` checks the committed lockfile with `cargo metadata --locked` before packaging. A missing or inconsistent lockfile stops the release build.
- When `Cargo.toml` changes, the Rust lockfile workflow regenerates and validates the lockfile on the selected branch. Review the lockfile diff as a dependency change, not as routine generated noise.

## Windows build requirements

- Windows 10/11 x64
- Node.js 22.x, npm 10.x
- Rust stable with `x86_64-pc-windows-msvc`
- Microsoft C++ Build Tools (MSVC)
- Microsoft Edge WebView2 Runtime
- Internet access or an approved package mirror for initial dependency downloads

## Current acceptance evidence

- Workflow #125 passed on code/test head `bc8f022ad72e0d6db6f0f9dd58d92cea341a15f2`, including 86 backend tests, PostgreSQL 17 acceptance, concurrent FEFO/supplier-credit settlement, encrypted backup/restore, and Windows NSIS install/launch/uninstall.
- Workflow #128 passed on documentation-updated head `7372440f80d18adeb49cf7903e64048f1b939475`.
- The current PR head adds concurrent invoice-payment acceptance and requires the committed Cargo lockfile. A fresh complete CI run for that head is required before merge.
- The latest published installer remains [v0.4.19](https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.19). PR #12's `0.4.20` candidate is not yet a published release.

## Limits

A successful Windows runner build is not a substitute for installing on the actual clinic PCs, testing the desktop-to-API HTTPS connection, verifying WebView2 on clean machines, testing printing, or rehearsing backup/restore on separate clinic media. The desktop EXE is the client only; PostgreSQL and FastAPI are deployed separately on the clinic server.
