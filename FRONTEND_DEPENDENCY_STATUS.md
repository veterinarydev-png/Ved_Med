# Vet med — Desktop dependency and build reproducibility status

**Source candidate:** `0.4.20` — PR #12 (open, not merged)  
**Latest published Windows installer:** `v0.4.19`

## JavaScript / frontend dependencies

- `apps/desktop/package-lock.json` is committed with lockfile version 3 and desktop package version `0.4.20`.
- `@tauri-apps/api` is pinned to `2.12.5`; `@tauri-apps/cli` is pinned to `2.12.6`.
- The Tauri JavaScript dependencies were upgraded from `2.8.0` after the Windows CI correctly detected that Rust `tauri 2.12.7` and JavaScript API `2.8.0` were on different minor versions.
- The npm lockfile generator workflow completed successfully on 26 November 2026 (run `45832640814`). It ran `npm ci`, TypeScript type-checking and the Vite production build, then committed the regenerated lockfile.
- The supported Node toolchain is Node.js 22.x and npm 10.x; `package.json` pins npm `10.9.2`.
- `scripts/install-desktop-deps.ps1` uses `npm ci` when the lockfile exists and does not rewrite the committed lock during an ordinary build.

## Rust / Tauri dependencies

- `apps/desktop/src-tauri/Cargo.lock` is committed and validated by the Rust lockfile workflow (run `45831571900`).
- The locked Rust runtime is `tauri 2.12.7`; the current `@tauri-apps/api 2.12.5` is on the same 2.12 minor line, as required by Tauri's compatibility guidance.
- `scripts/build-desktop-windows.ps1` runs `cargo metadata --locked` before packaging. Missing or inconsistent lock state stops the release build.

## Windows build requirements

- Windows 10/11 x64
- Node.js 22.x and npm 10.9.2
- Rust stable with `x86_64-pc-windows-msvc`
- Microsoft C++ Build Tools (MSVC)
- Microsoft Edge WebView2 Runtime
- Internet access or an approved package mirror for initial dependency downloads

## Current acceptance evidence

- Workflow #125 passed the supplier-credit application baseline with 86 backend tests, PostgreSQL 17 acceptance, concurrent FEFO/supplier-credit settlement, encrypted backup/restore, and Windows NSIS install/launch/uninstall.
- Workflow #131 passed the four Linux/PostgreSQL jobs, including the new customer invoice concurrency race, but the Windows build correctly stopped because the JS/Rust Tauri minor versions were mismatched.
- That version mismatch has now been fixed and the npm lockfile regenerated. The latest PR head is `d7589624e0c21fa8e8d1bafb13ba181d7868eaa3`; a fresh complete Windows release workflow on this head is required before merge.
- Latest published installer remains [v0.4.19](https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.19). The `0.4.20` candidate is not yet published.

## Limits

A successful Windows runner build is not a substitute for installing on actual clinic PCs, testing desktop-to-API HTTPS, checking WebView2 on clean machines, testing printing, or rehearsing backup/restore on separate clinic media. The desktop EXE is the client only; PostgreSQL and FastAPI are deployed separately on the clinic server.
