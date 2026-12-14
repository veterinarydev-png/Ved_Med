# V1 Validation Baseline

**Purpose:** record the exact source and CI evidence used for the Local V1 release decision. This file is a provenance record, not a production-readiness certificate.

## Authoritative source

- Primary repository: `veterinarydev-png/Ved_Med`
- Production source branch: `main`
- Primary source commit: `1c72be72a49ec9de3204d87f523fb50dbf1ef1e8`
- Commit message: `chore: adopt the 7/7 validated Vet_Med source snapshot`
- Parent snapshot commit: `6aeefe6f8e4b74d11091ee7a7d8ddabb0c1d238a`

The primary commit was created after the test-mirror validation run. The primary repository intentionally does not host the release workflow; automated Local V1 validation is run in the dedicated test mirror.

## Recorded CI evidence

- Test repository: `inkstick339-spec/Test2_ved_med`
- Tested branch: `main`
- Tested source commit: `c66141b30c02b9b22b5ab15d42ab8abf6071167de69ec4c4f5152f45d7840005`
- Workflow run: [49002792852](https://github.com/inkstick339-spec/Test2_ved_med/actions/runs/49002792852)
- Run result: **success — 7/7 jobs**
- Backend suite: **223 passed**
- Validation areas: desktop frontend typecheck/build, API tests, PostgreSQL 17 migrations and append-only guards, concurrent inventory/finance acceptance, encrypted PostgreSQL backup/restore, protected PostgreSQL installation, Windows NSIS install/launch/uninstall, and clean first-run server provisioning.

## Source comparison performed

The following production-critical files were fetched from both repositories and their file contents compared. The contents matched at the time of this review:

- `apps/server/app/main.py`
- `apps/server/app/models.py`
- `apps/server/app/database.py`
- `apps/server/app/security.py`
- `apps/server/app/backup_tool.py`
- `apps/desktop/src/App.tsx`
- `apps/desktop/src/api.ts`
- `apps/desktop/package.json`
- `apps/desktop/src-tauri/Cargo.toml`
- `apps/server/requirements.txt`
- `apps/server/migrations/versions/0015_restrict_anesthesia_visit_delete.py`
- `scripts/first-run-local-server.ps1`
- `scripts/install-api-task.ps1`

The test mirror also contains the GitHub Actions workflow files, while those workflow files are intentionally absent from the primary repository. Do not copy CI-only workflow files into the production source repository merely to make the trees look identical.

**Important boundary:** the available comparison confirms the listed source files, not every tracked file byte-for-byte. The successful run is therefore strong evidence for the tested implementation, but not proof that the entire primary commit was tested as an identical tree. Before publishing V1, compare all release-relevant tracked files or run the same workflow against a mirror synchronized from the exact primary commit.

## What this CI run does not prove

The Windows first-run job explicitly reported that it validates clean provisioning and service restart, **not** a full Windows OS reboot or a physical multi-PC clinic LAN. Those remain manual acceptance gates. A staging restore from separate physical backup media and end-to-end workflows on the actual clinic network are also required before real clinic data is used.

## Release rule

1. Keep `main` as the source of truth.
2. Prepare each fix in a dedicated branch and pull request.
3. Mirror the exact changed source into the test repository and run its Windows release workflow.
4. Record the tested commit and run URL in this file.
5. Do not tag or publish a release until the exact release candidate has passed CI and the remaining Windows/LAN/backup acceptance gates are signed off.
