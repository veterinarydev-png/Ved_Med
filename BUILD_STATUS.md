# Vet med — Build & Acceptance Status

Source: 0.4.15 candidate | Snapshot: 23 November 2026
Feature branch: `phase-1/expenses-cashbook`
Pull request: https://github.com/veterinarydev-png/Ved_Med/pull/2

## Verified for the 0.4.15 feature code
- 58 backend/API tests passed (one upstream Starlette/httpx deprecation warning).
- Python compile passed.
- Fresh SQLite Alembic migration reached `0008_expenses_cashbook`.
- New coverage includes expense/cashbook posting, payment/refund linkage, one-time opening balance, permission boundaries, audit visibility and append-only enforcement.
- The pre-existing 0.4.14 Windows installer smoke test passed install, launch and uninstall on a GitHub-hosted Windows runner.
- The 0.4.15 Windows frontend/NSIS rebuild and installer smoke test are still CI acceptance gates; a passing 0.4.14 installer test is not a substitute.

The 0.4.14 installer remains the latest published Release. The 0.4.15 source candidate is not published yet.

## Implemented in 0.4.15 candidate
- EGP-only expense records with category, amount, payment method, vendor, reference, notes and creator attribution.
- Append-only cashbook movements for invoice payments, invoice refunds and clinic expenses.
- Backfill of historical payments/refunds in Alembic 0008 and idempotent backfill for legacy local SQLite data.
- One-time opening cash balance, excluded from operating income while included in the current cash balance.
- Arabic desktop cashbook summary, ledger view, expense entry and opening-balance form.
- Independent expense permissions and audit visibility checks.

## Not yet accepted for production
- Fresh Windows 0.4.15 build, clean install, launch, API connection, restart, upgrade and uninstall on a clean clinic PC.
- PostgreSQL 17 migration/backfill, trigger behavior, constraints, locks and concurrent multi-client writes; CI migration smoke test is SQLite-only.
- Real LAN DNS/TLS/CA/firewall and offline/restart testing.
- Full role-based clinical/finance workflow E2E.
- PostgreSQL plus attachment backup/restore drill on a separate staging server.
- Full negative-permission security review and clinician workflow approval.
- Commit `apps/desktop/package-lock.json`; none is currently present.
- Code signing and clean-install SmartScreen assessment.

## Not implemented yet
Inventory/stock, stock batches and FEFO; Google sign-in; phone OTP; cloud sync; in-app backup/restore; in-app server/LAN setup wizard; expense reversals/adjustments; daily cash reconciliation.

## Decision
The 0.4.15 candidate is a development increment, not a production-certified clinic system. Do not use live clinic financial data until the Windows, PostgreSQL, LAN, permissions, backup/recovery and clinic-pilot gates pass.

## Pipeline
Phase 0 baseline -> Wave A Expenses/Cashbook -> Wave A Inventory/Stock -> Auth/RBAC hardening -> Backup/Restore -> PostgreSQL 17 -> LAN/TLS -> Cloud Sync -> E2E/Security/Performance -> Clinic pilot -> Release candidate.
