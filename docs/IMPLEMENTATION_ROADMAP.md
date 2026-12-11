# Vet med — Implementation Roadmap

This roadmap closes remaining gaps in small, independently tested phases. Do not start a dependent phase until its predecessor is merged and its acceptance checks are green.

## Phase 0 — Release and identity baseline

- Version all desktop/API manifests consistently as 0.4.21.
- Verify administrator-provisioned username/password authentication only; no public registration, phone/email sign-in, OTP or Google OAuth.
- Add a separate Linux frontend typecheck/build CI gate.
- Publish production assets only from a matching version tag.
- Keep owner/clinic phone and email fields as contact information.

PR #19 completed the source baseline and CI-gate work. PR #23 separately adds primary-admin protection and first-login password enforcement; it remains Draft pending a workflow run that visibly executes and passes all required checks. Keep the 0.4.21 production tag blocked until PR #23 is validated and every release gate passes.

## Phase 1 — Inventory units and package conversions

**Status: complete — merged in PR #21.**

The merged implementation provides versioned conversion definitions, server-side receipt conversion, immutable batch snapshots, 8-decimal base-unit cost precision, cumulative supplier-return rounding and an Arabic manager UI. Migration 0012 preserves legacy batch meaning and costs.

Design and implement:
- A canonical base stock unit for every inventory item.
- Explicit sale/purchase units and conversion factors (for example, one box = N tablets).
- Validation against zero/negative factors, incompatible dimensions and fractional quantities that the item cannot physically represent.
- Historical receipt, batch and stock-movement quantities remain interpretable after later catalogue edits.
- Arabic UI for choosing units and viewing the base-unit equivalent.

Required tests: conversion math, rounding/precision, invalid units, historical records, expiry/FEFO across converted quantities, and migration/rollback.

## Phase 2 — Invoice-to-inventory posting

After Phase 1:
- Persist the selected inventory item ID on each invoice line; do not infer the item later from description text.
- Define the stock-posting event with the clinic (invoice finalization vs. another explicit posting action). Draft previews must never change stock.
- Post invoice and stock movements atomically with row locking and idempotency.
- Reject insufficient stock; prevent duplicate posts under retries/concurrent requests.
- Handle voids/refunds through audited compensating movements, never by editing old movements.
- Enforce finance and inventory permissions independently.

Required tests: single/multi-line invoices, mixed manual/catalogue lines, concurrent oversell, retries, rollback on failure, void/refund reconciliation, and PostgreSQL 17 acceptance.

## Phase 3 — Cloud backup and cloud continuity design

Supabase and Cloudflare R2 are not currently implemented as a completed integration. Design separately:
- Encrypted off-site backup/restore first, including key ownership, retention, integrity manifests and deletion policy.
- Then, only if required, record-level synchronization with conflict/version handling and audit preservation.
- Define what “switch to cloud” means operationally. A storage bucket alone is not a live failover database.
- Never expose the encryption passphrase or private keys to the desktop client or repository.
- Test offline operation, interrupted transfers, duplicate uploads, recovery-point and recovery-time objectives, and full restore to an isolated environment.

No claim of live failover until a tested replicated database/API deployment and cutover procedure exist.

## Phase 4 — Duplicate owner/pet reconciliation

- Safe duplicate detection and review; never merge automatically based on name alone.
- Preview every record and attachment reassignment before commit.
- Preserve original identifiers in an immutable merge/audit event.
- Add reversible operational recovery where feasible.

Required tests: conflicting owners, duplicate microchips, linked visits/invoices/attachments, permissions and audit-chain verification.

## Phase 5 — Consent and emergency workflows

- Clinic-approved consent templates and captured authorization metadata.
- Emergency contact and escalation workflow.
- Timestamp, responsible staff member, document version and audit history.
- No automatic clinical consent assumption.

Required tests: access boundaries, missing/withdrawn consent, amendment history and print/export.

## Phase 6 — Species-specific clinical support

- Collect requirements from the clinic's veterinarians before implementation.
- Keep clinical reference content sourced, versioned and reviewed by a qualified clinician.
- Show warnings and reference ranges as decision support, not autonomous diagnosis or treatment.
- Test species/age/unit boundaries and missing-data behavior.

## Phase 7 — Clinic documents and localization

- Branded A4 medical report, invoice, receipt and export templates.
- Print preview, page breaks, RTL/Arabic glyphs and totals.
- English/LTR only after all core workflows have stable translation keys.

Required tests: rendering snapshots, long names, multi-page records, Arabic fonts, totals and printer acceptance.

## Production acceptance — separate from feature completion

A release is not production-certified until the clinic records successful tests for:
- Real LAN with at least two client PCs and server restart/network recovery.
- Windows service account, HTTPS trust, firewall and filesystem ACLs.
- Staff role matrix using real roles but dummy patient/financial data.
- Physical backup-media restore on isolated staging.
- Printer/PDF review and clinic-owner approval.
- Retention/privacy review, code signing and SmartScreen handling.

Use dummy data until all production gates are signed off.


## Current status override — 11 December 2026

This dated section supersedes older PR-state statements elsewhere in this roadmap:

- Source candidate remains 0.4.21; latest published installer remains v0.4.20.
- Primary Local V1 source commit reviewed: `53cbf68bb456688c1a9746b190d2de67b90bb4cf`.
- Test mirror Workflow #22 passed 7/7 jobs on a different copied-source SHA. Exact-primary-SHA CI evidence is still required.
- Real two-PC LAN, Windows reboot/recovery, separate-destination restore, signing and clinic acceptance remain open.
- PR #29 Local/Cloud/Hybrid remains Draft and is not production-ready.
- See [BUILD_STATUS.md](../BUILD_STATUS.md) for authoritative release gates.
