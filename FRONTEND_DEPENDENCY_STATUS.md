# Vet med — Desktop dependency and build reproducibility status

**Source candidate:** `0.4.21`  
**Latest published Windows installer:** `v0.4.20`

## JavaScript / frontend

- Node.js 22.x and npm 10.9.2 are the supported build toolchain.
- `apps/desktop/package-lock.json` is committed with lockfile version 3 and root package version `0.4.21`.
- `@tauri-apps/api` is pinned to `2.12.5`; `@tauri-apps/cli` is pinned to `2.12.6`.
- CI runs `npm ci` and `npm run build` in a dedicated Linux frontend-quality job before the Windows installer job.

## Rust / Tauri

- Tauri Rust runtime is pinned to the 2.12 line.
- `apps/desktop/src-tauri/Cargo.lock` is committed and the Windows build validates `cargo metadata --locked`.
- Desktop package, Tauri configuration, Rust package and FastAPI metadata are aligned to `0.4.21`; `scripts/check-release-version.py` enforces this.

## Windows build requirements

- Windows 10/11 x64
- Node.js 22.x and npm 10.9.2
- Rust stable with `x86_64-pc-windows-msvc`
- Microsoft C++ Build Tools (MSVC)
- Microsoft Edge WebView2 Runtime
- Internet access or an approved package mirror for initial dependency downloads

## Acceptance evidence and boundaries

- Test mirror Workflow #22 completed successfully with 7/7 jobs on 11 December 2026.
- Workflow #22 ran on mirror head `4c399cebea4ea1b6cc9711066ec2062a57f416212f45b6a292dd4b42bf7c134f`; the primary source commit is `53cbf68bb456688c1a9746b190d2de67b90bb4cf`. These are different SHAs. Do not claim the primary SHA itself has an exact-head CI run.
- [Workflow #22](https://github.com/inkstick339-spec/Test2_ved_med/actions/runs/48861265350).
- A Windows runner result is not a clinic-PC acceptance test. Actual LAN, TLS trust, printer, WebView2, restart/recovery and backup-media checks remain required.
- The installer is the desktop client only; clinic API and PostgreSQL are deployed separately.
- Latest published installer remains `v0.4.20`; `0.4.21` is unreleased and not production-approved.


## Authentication

Staff accounts are created by the clinic administrator and authenticate with username/password only. Phone/email login, OTP and Google OAuth are not part of this product. Phone/email values on owner and clinic profiles are contact information, not credentials.
