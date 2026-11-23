# Vet med 0.4.14 — Windows desktop build and install

## Published installer

Download `Vet.med_0.4.14_x64-setup.exe` from:
https://github.com/veterinarydev-png/Ved_Med/releases/tag/v0.4.14

Compare the SHA-256 with `Vet-med-release-manifest.txt` before distribution.

This installer is the desktop client only. It does not install PostgreSQL, the FastAPI clinic server, TLS certificates or the LAN firewall rule.

## Build from source

On Windows 10/11 x64, double-click `START_VET_MED_BUILD.cmd`, or run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\BUILD_VET_MED_ONE_CLICK.ps1 -ApiBaseUrl https://vetmed.local:8765
```

The bootstrap checks/installs Node.js 22, npm 10, Rust MSVC, Microsoft C++ Build Tools and WebView2. The build runs TypeScript/Vite, creates the Tauri NSIS installer and writes a SHA-256 manifest.

Output: `apps\desktop\src-tauri\target\release\bundle\nsis\`

## npm lockfile

The repository has no committed `apps/desktop/package-lock.json` yet. On an Internet-connected Windows build PC:

```powershell
.\scripts\refresh-desktop-lockfile.ps1
git add apps/desktop/package-lock.json
git commit -m "build: lock desktop npm dependencies"
gut push
```

The lockfile must be committed so future builds use `npm ci`.

## Separate server deployment

The clinic server must be set up separately: PostgreSQL 17 (5432 loopback-only), FastAPI runtime, Alembic migrations, protected data/uploads, clinic TLS CA/certificate, Windows ACLs, scheduled API startup, local-subnet firewall and first-admin bootstrap.

Follow `README.md` and `docs/USER_GUIDE_AR.md``; confirm `/health/ready` from each client. Do not enter real patient data before PostgreSQL, permissions, LAN/TLS and backup/restore acceptance.

## 0.4.14 CI evidence

Workflow 45122270536: 53 backend tests, Python compile, SQLite migration smoke test, TypeScript, Vite, PowerShell syntax, Windows NSIS build and Release upload all passed. This does not replace clean Windows installation or PostgreSQL/LAN/recovery acceptance.
