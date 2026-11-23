# Vet med — Frontend build status (0.4.14)

## Latest verified baseline: 0.4.12

The Codespaces run on 23 November 2026 completed the frontend production checks for the 0.4.12 baseline:

- Node.js was `v24.22.2` and npm was `11.19.1`.
- The package declares Node `>=20.19 <23` and npm `>=10 <11`; therefore npm emitted an engine compatibility warning in Codespaces.
- `npm install --no-audit --no-fund --no-package-lock` succeeded and installed 70 packages.
- `npm run typecheck` passed.
- `npm run build` passed: Vite transformed 35 modules and produced the production `dist/` output.

The Windows Release workflow uses Node 22, which is inside the declared support range. The Node 24 Codespaces engine warning is not evidence of a frontend source failure, but the runtime mismatch should be corrected in the Codespaces configuration.

## Version 0.4.14 UI changes

The 0.4.14 changes add the patient timeline, anesthesia observation actions, mobile navigation, audit verification controls, loading/refresh states and transitions. These changes are **not yet considered build-verified** until the new GitHub Actions run for the 0.4.14 commit passes TypeScript, Vite and Windows NSIS packaging.

## Reproduction commands

From the repository root in Codespaces:

```bash
cd apps/desktop
npm install --no-audit --no-fund --no-package-lock
npm run typecheck
npm run build
```

For the Windows release, the workflow installs Node 22 and runs the shared PowerShell build script. Do not use the Codespaces Node 24 warning to override the supported Node range in package.json.


## 0.4.14 changes

The invoice composer now supports multiple line items and a live EGP preview; the visit form creates full SOAP fields; clinic settings fails closed when the stored profile cannot be read; dialogs support Escape-close. Re-run type-check and production build for this version.
