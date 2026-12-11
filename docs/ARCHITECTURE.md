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


## Source and acceptance status — 11 December 2026

This architecture describes the Local V1 source design, not proof of production deployment. The reviewed primary source commit is `53cbf68bb456688c1a9746b190d2de67b90bb4cf`; `0.4.21` remains unreleased and `v0.4.20` is the latest published installer. A successful test-mirror workflow does not establish real two-PC LAN, Windows restart/recovery or backup-restore acceptance. See [BUILD_STATUS.md](../BUILD_STATUS.md) for current release gates.
