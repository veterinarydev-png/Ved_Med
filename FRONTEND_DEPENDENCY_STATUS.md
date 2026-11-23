# Vet med — Frontend build status (0.4.14)

GitHub Actions run 45122270536 passed on 23 November 2026:
- Node.js 22 / npm 10 dependencies installed.
- TypeScript `npm run typecheck` passed.
- Vite 6.3.5 production build passed.
- Tauri generated `Vet med_0.4.14_x64-setup.exe`.
- Installer and SHA-256 manifest were published to Release `v0.4.14`.

This confirms compilation and packaging on GitHub's Windows runner. It does not confirm clean-machine installation, first launch, API connection, upgrade, uninstall, printing or clinic LAN operation.

## Reproducibility gap

No committed `apps/desktop/package-lock.json` exists. The build helper falls back to `npm install`, so later builds can resolve different transitive dependency versions.

On an Internet-connected Windows build machine run:

```powershell
.\scripts\refresh-desktop-lockfile.ps1
```

Then commit `apps/desktop/package-lock.json`. Future release builds should use `npm ci` and fail when the lockfile is missing.

Supported toolchain: Node.js 22.x, npm 10.9.2, Rust stable `x86_64-pc-windows-msvc`, Windows 10/11 x64, MSVC C++ Build Tools and WebView2.
