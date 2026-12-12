# Vet med — UI Interaction Audit (0.4.21 source candidate; reviewed 11 December 2026)

## Scope and rule

This audit maps visible desktop actions to a real state change, API request, navigation action, system output or intentional external link. Actions are permission-gated in the client and protected again in the API where they mutate or disclose protected records. A button hidden from a user without permission is an expected security behavior, not a missing feature.

## Navigation and shell

| Area | Visible action | Expected behavior |
|---|---|---|
| Overview | Sidebar navigation | Opens the selected section; mobile drawer closes after navigation |
| Mobile | Menu button / backdrop | Opens and closes the slide-in drawer; shows all sections allowed for the signed-in role |
| Overview | Add owner / view all / refresh owners | Opens owner-create form, owner directory, or reloads the list |
| Owner directory | Search / refresh / open row | Filters records, reloads the result set, opens the chosen owner; row open is keyboard-accessible |
| Patient file | Select pet / create pet | Loads pet information, medical report and permission-aware timeline; after a new pet is saved, its profile opens automatically |

## Clinical record actions

| Feature | Action surface | Permission |
|---|---|---|
| Medical history | Update history form | `medical_history.edit` and `medical_history.view` |
| Vitals | Add / edit / delete | `vitals.create/edit/delete` |
| Diagnoses | Add / edit / delete | `diagnoses.create/edit/delete` |
| Prescriptions | Add / edit / delete; optionally dispense medication from FEFO stock | `prescriptions.create/edit/delete`; stock issue also requires `inventory.view` and `inventory.create` |
| Diagnostic tests | Add / edit / delete | `diagnostics.create/edit/delete` |
| Procedures | Add / edit / delete | `procedures.create/edit/delete` |
| Anesthesia records | Create / edit / delete | `anesthesia.create/edit/delete` |
| Anesthesia observations | Add subsequent reading / edit / delete | `anesthesia.create/edit/delete` |
| Vaccinations | Add / edit / delete; optionally dispense one vaccine dose from a single FEFO batch | `vaccinations.create/edit/delete`; stock issue also requires `inventory.view` and `inventory.create` |
| Follow-ups | Schedule / edit / delete | `followups.create/edit/delete` |
| Hospitalization | Admit / discharge | `hospitalization.create/edit` |
| Attachments | Upload / download / delete | `attachments.create/view/delete` |
| Medical report | Print / PDF | `reports.print` |

The patient timeline has filters for all visible events, visits, vaccinations and follow-ups; it refreshes after clinical create/edit/delete operations. Event categories are shown only when the user has the corresponding view permission.

## Other sections

| Section | Actions |
|---|---|
| Users & permissions | Refresh users, select user, create user, upload/delete profile photo, set granular permission switches, save permissions, reset password, disable user |
| Finance | Refresh invoices, create multi-item invoice with live EGP calculation, open invoice detail, add payment, add refund, print receipt |
| Inventory | Search active/inactive SKUs; view item quantities, expiry status, receipts and stock movements; create/edit/deactivate items; receive batches; settle unpaid receipts; post documented batch adjustments; record physical batch stocktakes with stale-count protection; issue supplier returns and credit notes | `inventory.view/create/manage`; paying a receipt also requires `finance.create` |
| Backups | View configured backup destination and files; create encrypted database + attachment backup; verify selected backup with its passphrase | `backups.view`, `backups.create`, `backups.verify` |
| Audit | Refresh events and verify the audit hash chain; show the verification result |
| Clinic settings | Edit clinic identity and save; financial currency is fixed to EGP |
| WhatsApp | Opens the owner's WhatsApp destination in an external browser when a valid normalized phone number is available |

## Interaction and accessibility

- Section changes, modal entry/exit, button hover/pressed states and mobile drawer motion use CSS transitions.
- `prefers-reduced-motion: reduce` suppresses non-essential animation and smooth scrolling.
- Keyboard focus is visible on buttons, links, form controls and interactive owner rows.
- Mobile navigation has a dedicated menu control and backdrop close control.
- Owner, user, finance, timeline and audit surfaces show loading, empty and error feedback where data is fetched.

## Explicitly not presented as completed in-app functionality

The following operations still use documented Windows operator scripts instead of an in-app screen: server install/configuration, LAN certificate/firewall setup and destructive restore. Backup listing, encrypted backup creation and backup verification are now available in the permission-gated desktop backup workspace. Restore remains offline-only and requires stopping the API before replacing the database and attachments. Finance covers invoices, discounts, payments, refunds, expense entry, opening balance and append-only cashbook review. Inventory covers SKU setup/edit/deactivation, batch receiving, expiry-aware stock, FEFO medication/vaccine issues, documented adjustments and physical batch stocktake reconciliation. Package-unit conversions and automatic invoice line creation from stock sale prices are not implemented yet. Login currently uses the configured username/password flow and one-time local administrator bootstrap; phone OTP, Google sign-in and cloud sync are not implemented. PostgreSQL/LAN concurrency, Windows service operation and a physical backup/restore drill remain manual acceptance work.

This is a source/interaction map. It does not replace testing the built application with real test accounts and a staging PostgreSQL server.


## 0.4.16 interaction refinements

- Invoice creation has add/remove line-item controls and continuously recalculates subtotal, capped discount and estimated final total in EGP. The server remains the authoritative calculator.
- New visits include complaint, history, Subjective, Objective, Assessment and Plan fields.
- After adding a pet, the new pet profile is selected and loaded automatically.
- Clinic settings now fail closed: if the current profile cannot be fetched, the edit form is not shown; the administrator must retry loading before changing values.
- Shared, clinical, user and finance dialogs close with Escape when no save is in progress and expose dialog semantics to assistive technology.


## 0.4.18 candidate interaction refinements

- Inventory items can be edited or deactivated while retaining historical receipts, batches and movements; the API prevents changing category or stock unit after batch history exists.
- Physical stocktake is a separate permission-gated action at batch level. It compares the live balance with the snapshot shown when the count form opened, rejects stale submissions, and records all differences through stock movements and the audit trail. Expired stock can be counted physically but remains unavailable to FEFO dispensing.


## 0.4.19 candidate interaction refinements

- Supplier-return action is available to users with `inventory.manage` on each stocked batch with a positive remaining quantity.
- Return creation verifies the supplier against the original receipt, locks the batch, prevents over-return, reduces on-hand quantity through an adjustment movement, and creates an immutable credit-note document plus audit event.
- The supplier credit amount is estimated from the original batch unit cost. Issuing a credit note does not create cashbook income; cash is recorded only when a supplier refund is actually received.


## 0.4.20 supplier credit settlement

- Inventory users with `inventory.manage` can issue supplier returns against the original supplier receipt and batch. Supplier-return events are visible to users with `audit.view` plus `inventory.view`.
- Finance users with `finance.create` can record an actual supplier refund against an issued credit note, in one or multiple instalments. The form shows the original credit, collected amount and outstanding balance; it rejects overcollection and prevents paying a fully settled note again.
- Each received instalment creates an immutable supplier-credit settlement record and a cashbook income row in the same database transaction. Issuing the credit note alone creates no cashbook entry. Settlement history requires `finance.view`.
- Supplier-return header snapshot fields and return-line snapshots are protected against ordinary UPDATE/DELETE. Settlement status can move only from issued to partially settled/settled, or partially settled to settled; the original supplier, credit-note reference, reason and amount remain fixed.
