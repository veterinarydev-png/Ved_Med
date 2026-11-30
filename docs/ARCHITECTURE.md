# Vet med — System Architecture

## 1. Deployment view

Vet med is a local-first, multi-PC veterinary clinic system. Desktop workstations communicate with one clinic API over the local network. The API is the only application component that connects to PostgreSQL and the shared file store.

```mermaid
flowchart LR
    subgraph PCs[Clinic workstations]
        A[Administrator PC\nWindows + Tauri 2\nReact / TypeScript]
        B[Staff PC\nWindows + Tauri 2\nReact / TypeScript]
    end

    subgraph LAN[Clinic LAN — HTTPS]
        API[FastAPI service\nAuthentication + validation]
        ACL[Permission checks\nper user / module / action]
        AUD[Append-only audit\nold → new / user / device]
    end

    subgraph SERVER[Clinic server]
        PG[(PostgreSQL\ncentral clinic database)]
        FILES[(Private file store\nphotos / attachments)]
        BK[Encrypted backup / restore\nUSB or approved local target]
    end

    A -->|HTTPS API| API
    B -->|HTTPS API| API
    API --> ACL
    ACL --> PG
    API --> FILES
    API --> AUD
    AUD --> PG
    PG --> BK
    FILES --> BK
```

**Boundary rule:** desktop PCs do not connect directly to PostgreSQL. Authentication, validation, permissions, audit logging and business rules are enforced by the API. Routine clinic operation is designed not to require Internet access; optional cloud sync is not part of the current implementation.

## 2. Application modules

```mermaid
flowchart TB
    LOGIN[Login / session]
    HOME[Dashboard]
    USERS[Users and granular permissions]
    CLINIC[Clinic identity and settings]
    OWNER[Owner directory]
    PET[Pet / patient file]
    VISIT[Visit and clinical timeline]
    CLINICAL[Vitals · history · diagnoses\nprescriptions · vaccinations\ndiagnostics · procedures · anesthesia\nhospitalization · follow-ups · attachments]
    FIN[Finance — EGP only\nInvoices · discounts · payments · refunds]
    REPORTS[Medical report / print]
    AUDIT[Audit log]
    BACKUP[Backup / restore]

    LOGIN --> HOME
    HOME --> USERS
    HOME --> CLINIC
    HOME --> OWNER
    OWNER --> PET
    PET --> VISIT
    VISIT --> CLINICAL
    VISIT --> FIN
    PET --> REPORTS
    FIN --> REPORTS
    USERS --> AUDIT
    CLINIC --> AUDIT
    CLINICAL --> AUDIT
    FIN --> AUDIT
    HOME --> BACKUP
```

## 3. Patient and finance workflow

```mermaid
flowchart LR
    O[Owner] --> P[Pet profile]
    P --> V[Visit]
    V --> C[Clinical records]
    C --> T[Patient timeline]
    T --> R[Medical report]
    V --> I[Invoice in EGP]
    I --> PAY[Payment / refund]
    PAY --> REC[Receipt]
    C --> LOG[Audit trail]
    I --> LOG
    PAY --> LOG
```

## 4. Main repository map

| Path | Responsibility |
|---|---|
| `apps/desktop` | Windows desktop UI, Arabic RTL, React/TypeScript, Tauri 2 |
| `apps/server/app` | FastAPI routes, SQLAlchemy models, permissions, validation, audit, backup support |
| `apps/server/migrations` | Ordered Alembic database migrations |
| `apps/server/tests` | API and schema regression tests |
| `scripts` | Windows build, server startup, LAN/TLS, backup and restore helpers |
| `docs` | User guide, security notes, architecture and acceptance status |
| `.github/workflows` | Automated backend verification and Windows release workflow |

## 5. Financial currency rule

All financial values are Egyptian Pound only: `EGP` in storage/API and `ج.م.` in the interface and receipts. The desktop has no currency selector, the API rejects other currency codes, and the database checks the currency on clinic profiles and invoice snapshots. Migration `0007_egyptian_pound_only` will not relabel historical foreign-currency invoice amounts; it stops and requires a documented reconciliation first.

## 6. Release and operational boundary

The repository contains the application source and release automation. A Windows desktop installer is not the same thing as the clinic server deployment. Production acceptance still requires real PostgreSQL migration/backup-restore checks, Windows service and ACL checks, LAN/TLS checks, multi-PC concurrency checks, and an end-to-end clinic workflow test. Do not use live patient data until the acceptance gates in `BUILD_STATUS.md` and `docs/SECURITY_NOTES.md` pass.


## 7. Interactive UI map (0.4.13)

The desktop shell exposes these role-filtered destinations: Overview, Owners, Medical Files, Audit, Users & Permissions, Finance, and Clinic Settings. On narrow screens the same permitted destinations are presented in a slide-in drawer; the active screen uses a short transition and the UI honors `prefers-reduced-motion`.

```mermaid
flowchart TB
    SHELL[Desktop shell / role-aware navigation]
    OVERVIEW[Overview / refresh / add owner]
    OWNERS[Owner directory / search / refresh / open]
    FILE[Patient file]
    TIMELINE[Visit · vaccination · follow-up timeline]
    CLINICAL[Clinical entry actions]
    MANAGE[Clinical record edit / delete]
    MONITOR[Anesthesia monitoring observations]
    FINANCE[Invoices · payments · refunds · receipts]
    AUDIT[Audit events · refresh · chain verification]
    TEAM[Users · photos · password reset · permissions]
    SETTINGS[Clinic identity · EGP]

    SHELL --> OVERVIEW
    SHELL --> OWNERS
    OWNERS --> FILE
    FILE --> TIMELINE
    FILE --> CLINICAL
    FILE --> MANAGE
    MANAGE --> MONITOR
    SHELL --> FINANCE
    SHELL --> AUDIT
    SHELL --> TEAM
    SHELL --> SETTINGS
```

Buttons that mutate medical or financial data are rendered only when the current account has the matching create/edit/delete/print permission; the API repeats the permission check. The patient timeline only displays event families the caller may view. Audit-chain verification is an explicit action and its result is shown to the authorized operator.

The following operational tools are still script-led rather than in-app buttons: Windows server deployment, USB backup, backup verification and destructive restore. They require a real Windows/PostgreSQL recovery drill before production acceptance.
## 8. Local, Cloud and Hybrid deployment boundaries

The three modes are separate deployment choices, not three labels for the same database.

| Mode | Database | File storage | API location | Current status |
|---|---|---|---|---|
| Local | PostgreSQL on the clinic server | Local protected data directory | FastAPI on the clinic server; clients connect over clinic LAN/HTTPS | Core local API and LAN scripts exist. The new `scripts/install-local-server.ps1` entry point can provision PostgreSQL 17 with Docker Compose or use an existing PostgreSQL server, then register the API with Windows Task Scheduler. It is script-led and not a separate signed server EXE; the Windows desktop installer remains the client only. |
| Cloud | Supabase PostgreSQL | Private Supabase Storage buckets | FastAPI web service on Render | Supabase schema/buckets exist; the Cloud base branch adds the storage adapter, guarded bootstrap and schema-adoption validation; `work/cloud-readiness-2026-11-30` adds HTTPS enforcement, desktop server selection and a corrected Render migration startup command. These commits are still untested and unmerged. No Render API service or end-to-end deployment has been accepted. |
| Hybrid | Local PostgreSQL as the local-first operational store, with a separately managed cloud counterpart | Local files plus private cloud objects | Local API remains available; cloud API handles remote access/sync | Not implemented. No record-sync engine, conflict-resolution workflow, or source-switch control exists yet. |

### Cloud foundation currently prepared

- Supabase contains 37 public application tables; RLS is enabled on all 37, with a deny policy for direct `anon`/`authenticated` table access.
- The required append-only/immutability trigger events are installed and checked by the adoption validator.
- The three application Storage buckets are private and have explicit file-size/MIME limits.
- The Cloud feature branch validates bucket privacy/limits, PostgreSQL driver selection, schema compatibility, RLS, direct table grants and trigger-function bindings before it stamps the existing schema at Alembic revision `0013_primary_admin_password_policy`.
- The adoption check is designed to validate the existing schema before stamping; it must not replay historical migrations over the pre-created Supabase schema.
- Cloud backup endpoints remain disabled until one encrypted backup/restore package contains both the PostgreSQL database and every referenced private Storage object.

### Required source-switch and reconciliation procedure

A Local↔Cloud switch must never be implemented as changing one connection string and immediately writing to the other database.

1. Pause writes or put the source into a consistent maintenance snapshot window.
2. Create a recoverable snapshot of the source database, private/local files, configuration, schema revision, timestamps, and source identity. Include a manifest with record/object counts and SHA-256 checksums.
3. Inspect both source and destination without modifying either. Compare stable record IDs, relationships, append-only ledgers, file metadata and file content hashes.
4. Classify differences as `source-only`, `destination-only`, `modified-on-one-side`, `modified-on-both-sides`, `deleted`, or `orphaned-file`.
5. Produce a dry-run import/merge plan. Add missing records only when relationships and unique constraints validate. Never overwrite a changed record or delete a destination record silently.
6. Present every two-sided change, deletion, and integrity mismatch for an authorized manager decision. Preserve the original values and audit history for each approved resolution.
7. Apply the approved plan inside a transaction or staged import, then verify foreign keys, business invariants, record counts, attachment checksums, and audit-chain integrity.
8. Switch the active source only after verification succeeds. Keep the previous source unchanged and recoverable until the manager accepts the new source.
9. If the manager chooses a source without synchronizing, record that explicit decision and show a persistent warning that the other source may now be stale. Do not claim the two databases are synchronized.

### Data-model work required before Hybrid implementation

The current schema is an application database, not a replicated database. Before implementing Hybrid, add and migrate a durable change/outbox model with stable event IDs, source IDs, per-record revisions, tombstones for deletions, idempotency keys, parent/child ordering, retry state, and conflict records. Synchronization must preserve append-only financial/inventory/audit history and must not treat a hash-chained audit log as a blind replay queue. Attachments require their own object manifest and checksum-based transfer state.

A manager-only source selector, sync status dashboard, conflict review screen, and rollback workflow are required. Until these exist and pass interrupted-sync, duplicate-delivery, concurrent-edit, restore, and source-switch tests, Hybrid must remain marked unavailable.
