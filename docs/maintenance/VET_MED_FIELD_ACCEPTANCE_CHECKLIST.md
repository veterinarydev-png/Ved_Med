# Vet_Med V1 — Field Acceptance Checklist

**Revision date:** 20 December 2026  
**Purpose:** Complete the real-device and clinic-workflow checks that GitHub Actions cannot prove.  
**Current rule:** Automated success is not permission to replace the clinic's existing system. Keep the existing system as the source of truth until the clinic owner signs off.

## 1. Before taking the installer to the clinic

- [ ] Confirm the candidate installer came from the successful V1 acceptance workflow artifact.
- [ ] Verify the installer SHA-256 against its manifest.
- [ ] Record the Windows edition/build and hardware of the intended server PC.
- [ ] Confirm the server PC has sufficient free disk space for PostgreSQL, attachments, and backups.
- [ ] Confirm the LAN is private and stable.
- [ ] Confirm first-run setup can reach the official Python/PostgreSQL installer sources, or pre-stage the installers and verify their publisher signatures/checksums. Offline first-run provisioning has not yet been field-tested.
- [ ] Confirm the API/database are not exposed directly to the public internet.
- [ ] Prepare a physically separate external backup destination.
- [ ] Agree who holds the backup passphrase and who is authorized to restore.
- [ ] Use dummy records for all checks in Sections 2–4.

## 2. Single-PC installation and restart

- [ ] Install on a clean Windows device.
- [ ] Confirm PostgreSQL 17 provisioning completes without overwriting an unrelated PostgreSQL installation.
- [ ] Confirm the local server starts after installation.
- [ ] Restart Windows and confirm the server starts automatically.
- [ ] Launch the desktop app and authenticate.
- [ ] Create an owner and patient using dummy data.
- [ ] Create a visit, medical history entry, diagnosis, prescription, and vaccination.
- [ ] Add an attachment and verify it opens/downloads correctly.
- [ ] Record a service/payment and verify the totals.
- [ ] Add an inventory item and verify stock movement.
- [ ] Confirm the audit trail records the expected actions.
- [ ] Close and reopen the app; verify records remain intact.

**Pass condition:** installation, first launch, restart, and all core workflows succeed without manual database repair or data loss.

## 3. Two-PC LAN acceptance

- [ ] Designate one PC as the server and a second PC as a client.
- [ ] Join the client using the documented LAN onboarding process.
- [ ] Confirm the client connects using HTTPS and trusts the clinic certificate.
- [ ] Sign in from both PCs with the intended separate accounts.
- [ ] Verify permissions prevent the wrong account from accessing restricted functions.
- [ ] Create and update records from both PCs.
- [ ] Test simultaneous updates to inventory and financial records.
- [ ] Confirm no duplicate records, lost updates, or inconsistent totals.
- [ ] Disconnect the client from the LAN, reconnect it, and verify recovery.
- [ ] Restart the server PC and verify the client reconnects.

**Pass condition:** both PCs use the same data safely, and interruption/recovery does not corrupt or duplicate records.

## 4. Backup and restore on separate hardware

- [ ] Create an encrypted backup from the server PC.
- [ ] Copy it to the separate external backup destination.
- [ ] Confirm the backup is not stored only on the server's system disk.
- [ ] Restore to a separate clean device or isolated test environment.
- [ ] Verify owner/patient records, visits, histories, prescriptions, finance, inventory, and audit history.
- [ ] Verify attachments are restored and match the originals.
- [ ] Verify the audit hash chain after restore.
- [ ] Record restore duration and any manual steps.

**Pass condition:** the clinic can restore the full usable dataset, including attachments, without relying on the original PC.

## 5. Controlled clinic workflow trial

Start only after Sections 1–4 pass.

- [ ] Doctor reviews the workflow for registration, visits, histories, diagnoses, prescriptions, vaccinations, and follow-ups.
- [ ] Reception workflow is checked if reception access is part of the clinic setup.
- [ ] Finance totals and payment records are reconciled against test transactions.
- [ ] Inventory batches, expiry/FEFO behavior, and stock movement are reconciled.
- [ ] Printing and every required peripheral are tested on the actual clinic devices.
- [ ] Staff know how to stop using the app and preserve the existing records if a failure occurs.
- [ ] Daily encrypted backups are made and their completion is checked.
- [ ] The existing system remains the source of truth during the parallel period.
- [ ] Any mismatch, missing record, unexpected permission, or failed restore is logged and blocks sign-off.

## 6. Approval to use V1 as the clinic's primary system

- [ ] All previous sections pass.
- [ ] No unresolved critical/high security or data-integrity defect remains.
- [ ] The clinic owner/doctor accepts the workflow.
- [ ] The restore procedure and backup responsibility are documented.
- [ ] The clinic explicitly approves the change from parallel use to primary use.

**Do not sign off** based only on green GitHub Actions. CI cannot verify the clinic's physical LAN, real Windows hardware, printer/peripheral compatibility, staff workflow, or external-media restore.

## Evidence record

For each test, record: date/time, device name, Windows build, tester, test case, expected result, actual result, pass/fail, and evidence link. Do not place real patient-identifying information in this checklist or in GitHub issues.

| Test area | Date | Tester | Result | Evidence / notes |
|---|---|---|---|---|
| Clean installation and first launch |  |  |  |  |
| Restart and service recovery |  |  |  |  |
| Two-PC LAN |  |  |  |  |
| Concurrent finance/inventory |  |  |  |  |
| External backup and restore |  |  |  |  |
| Printing/peripherals |  |  |  |  |
| Doctor/clinic owner acceptance |  |  |  |  |
| Approval for primary use |  |  |  |  |
