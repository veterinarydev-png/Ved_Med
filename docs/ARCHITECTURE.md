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
