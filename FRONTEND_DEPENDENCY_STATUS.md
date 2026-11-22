# Frontend dependency installation status — Vet med 0.4.12

## Current result: blocked by build-environment network access

React/Vite packages were **not installed** in this environment. The TypeScript type-check and Vite production build therefore remain **not passed**.

### Verified environment and diagnostics

- Node.js: `v22.16.0` — satisfies `>=20.19 <23`.
- npm: `10.9.2` — satisfies `>=10 <11`.
- `npm install --no-audit --no-fund --fetch-retries=0 --fetch-timeout=8000` failed with `EAI_AGAIN registry.npmjs.org`.
- `npm view react@19.1.0 version --fetch-retries=0 --fetch-timeout=8000` failed with the same DNS error.
- A direct HTTPS connection to a currently published npm registry IP, while preserving the `registry.npmjs.org` hostname for TLS/SNI, failed immediately with `curl: (7) Could not connect ... port 443`. This confirms outbound connectivity from this execution environment is blocked, not just a transient DNS lookup issue.
- Offline lock generation failed with `ENOTCACHED`; no required React/Vite package metadata or tarballs are cached.
- `npm run typecheck` exited `2`: TypeScript cannot resolve `react`, `react/jsx-runtime`, or React JSX declarations because the dependencies are absent. JSX/implicit-any errors after those missing-module errors are not a valid assessment of application typing.
- `npm run build` exited `2` at its TypeScript step; Vite was not invoked.
- Independently parsed all 9 `.ts`/`.tsx` source files using the installed TypeScript compiler: zero syntactic diagnostics and zero missing relative imports. This validates syntax/import paths only, not semantic typing or bundling.
- No `package-lock.json` was generated and no production `dist/` bundle exists from this attempt.

## Changes in 0.4.12

- Added `npm run typecheck` (`tsc --noEmit`).
- `npm run build` now explicitly runs the type-check before `vite build`.
- Added `scripts/install-desktop-deps.ps1`. It checks Node/npm versions, uses `npm ci` if a lockfile exists (otherwise `npm install` creates it), then runs the type-check and production build.
- The setup script accepts an approved npm mirror using `-Registry`.
- The Windows Tauri build script now calls the same setup/build gate before packaging.
- A Windows GitHub Actions workflow now runs the backend test/migration job and invokes the same installer build script. The workflow has been authored but has not been observed running successfully yet.
- The installer build creates a narrow Tauri CSP override for the exact API origin, so the configured clinic DNS name or LAN IP is allowed by the WebView.

## Required action on a network-enabled Windows build workstation

From the project root in PowerShell, run the full build command (or only install/check dependencies with the script below):

```powershell
.\BUILD_VET_MED_ONE_CLICK.ps1 -ApiBaseUrl https://vetmed.local:8765
```

Dependency gate only:

```powershell
.\scripts\install-desktop-deps.ps1
```

Or with an organization-approved npm mirror:

```powershell
.\scripts\install-desktop-deps.ps1 -Registry https://<approved-npm-mirror>/
```

The install should create `apps/desktop/package-lock.json`. Keep that lockfile under version control. The script will then run both `npm run typecheck` and `npm run build` and will stop on the first failure.

Only mark this gate passed after:

1. dependency installation exits `0`;
2. TypeScript type-check exits `0`;
3. Vite production build exits `0`;
4. `apps/desktop/dist/` contains the production output.

This package does **not** claim this gate passed in the current environment.


## Currency rule in 0.4.12

The clinic financial currency is now fixed to Egyptian Pound (`EGP` / `ج.م.`). The settings UI has no currency selector, the API rejects other currency codes, and database check constraints enforce EGP. The full React/Vite type-check remains unverified here because npm package installation was blocked by network access; TypeScript syntax transpilation passed.
