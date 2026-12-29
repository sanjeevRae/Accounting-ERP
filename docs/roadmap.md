# ERP delivery checklist

This checklist separates implemented pilot features from remaining engineering and external launch approvals. Evidence and limitations are in the [release audit](release.md). The [VPS runbook](vps.md) covers installation, monitoring and recovery.

## Financial review and operations

See the [workflow guide](financial-review.md) for posting rules and report scope.

- [x] Compare periods and monthly profit, save private financial schedules and model collections and reserves.
- [x] Track audit requests, findings, management responses, decisions, statement notes and related-party control movements. Export the correspondence and verify its event links.
- [x] Record paired NPR bank advances, full repayments and corrections. Eliminate internal balances when combining participating branches.
- [x] Add salary revisions, whole-day monthly leave accrual and sales commission settlement for locked periods.
- [x] Support several pending deliveries per order, warehouse material checks and paged voucher search.
- [ ] Reconcile the new reports and sample bank, pay and stock scenarios against real records in staging.

## Essential upgrades

- [x] Add project-scoped, read-only department ledgers, bounded pages, verification in batches and tests for revoked access.
- [x] Add CSV comparison of trial balances, VAT, TDS and salaries. Validate import rehearsals against external balances and voucher counts without committing.
- [x] Add mandatory MFA to new generated configurations, security deployment checks, a remote backup requirement for the nightly job and scheduled encrypted restore drills.
- [ ] Complete [independent reviews and live checks](essentials.md) before production.

## Period review and payroll

- [x] Add twelve closing checks, review indicators, samples, materiality, confirmations, independent sign-off and event-linked evidence.
- [x] Add typed schedules, monthly sum of digits depreciation, foreign invoice activity and tax movement reconciliation.
- [x] Support BS salary periods, dated contribution controls, register transfers, retained branch comparisons, journal approval limits and console recovery.
- [x] Exercise a BS year end and a synthetic review of 100,000 journals. See [workflows and limits](development-plan.md).

## Accounting and retail

- [x] Edit contacts and custom ledgers with stale-save protection. Review owner-authorized exceptions for individual direct credit invoices.
- [x] Allocate receipts and supplier payments by earliest due date and compare [a practice trading day](trading-example/README.md) to independent ledger and tax controls.

- [x] Edit items with revision checks, audit changes and post owner-only warehouse counts including batches and serials from Inventory.

- [x] Add auditor and cashier access, voucher verification, issue tracking and an optional closing control.
- [x] Export workpapers, save journal templates, split payments across ledgers and reconcile daily sales. See the [role guide](review-desk.md).

## Migration center

- [x] Import opening batches and serials, validate dates and quantities and reverse per lot.

- [x] Add source profiles, Tally XML voucher conversion, ledger suggestions and [practice files](import-examples/README.md). Match all eight source accounts in an isolated Compose rehearsal.
- [x] Preview historical transactions across batches, compare closing ledgers to an independent trial balance and block mismatches.
- [x] Add a resumable background worker, encrypted opening checkpoints, inspection of converted lines, owner and reviewer controls and guarded reversal of untouched financial openings.
- [ ] Rehearse redacted real exports by vendor, version, language and accounting configuration. Keep the source archive for unsupported records and obtain signed reconciliations.

## Closing and order workflows

See [the operating guide](closing.md) for calculation assumptions and limitations.

- [x] Review and post overdue interest, debt allowances and FX differences. Add optional daily customer interest and collections.
- [x] Record partial loan prepayments, revised repayment terms and principal refinancing. Support NPR invoice rounding and balanced elimination worksheets.
- [x] Add BS fiscal-year salary reconciliation and tax pool worksheets with user-entered rates.
- [x] Separate receipt and dispatch from invoicing, check purchase totals and VAT, and support partial reservations.
- [x] Limit requisition-only accounts to item lookup and their own requests. Add a queued mail worker, opt-in reminders, invoice copies and new-IP alerts.
- [x] Import bank CSV files with signed amounts or separate debit and credit columns.

## Control desk update

See [Control desk](control-desk.md) for role boundaries, calculation bases and setup instructions.

- [x] Add FIFO, stock policy editing, variants by SKU, pack conversion, minimum price, MRP, free quantities, freight allocation and multiple lots per bill.
- [x] Support reservations, damage and expiry write-offs, staged work in progress, purchase requisitions and printable stock movement documents.
- [x] Add automatic scheduled posting, journal series, spreadsheet paste, duplicate journals, ledger pins and cheque bounce reversals.
- [x] Combine aligned branch charts, compare periods, estimate growth, break-even, cash runway, overdue interest, provisions, commission and FX changes.
- [x] Add effective-dated salary and withholding formulas, contribution eligibility, salary budgets, staff balances, leave decisions and dedicated portal logins.
- [x] Add a read-only voucher API, Excel register, history batch reversals, login inventory, session expiry, optional ClamAV, signed event exports and an isolated restore drill.

## Trading and operations update

- [x] Track batches and serials on direct and staged production jobs, check expiry and reconcile costs and physical counts.

See the [operator guide](trading.md) for usage and limits.

- [x] Dedicated billing workspace, invoice and line discounts, two payment accounts, price suggestions, print layouts, barcode labels and hold/resume.
- [x] Automatic POS retry when the open browser reconnects, including changed-register checks.
- [x] Batch and serial movements, expiry checks, supplier comparisons, reorder suggestions and versioned recipes with overhead.
- [x] Cheque register, exact bank matches, full loan payoff, nested reporting groups and two-project splits on expenses and journals.
- [x] Daily attendance, leave status, overtime, allowances, contributions at supplied rates and payslips.
- [x] Reviewed CSV history replay for 18 voucher kinds, enforceable authenticator policy and password rotation.

## Accounting work plan

See the [comparison, formula examples and verification notes](accounting-review.md).

The [product gap map](product-gap-map.md) tracks Tally 7.2, TallyPrime, BUSY, Marg ERP 9, Swastik and Tigg evaluation scenarios. Use the [migration guide](migration.md) to rehearse an opening import.

Local books include PAN, VAT and TDS records. External tax submission is outside the product scope. No tax authority credentials are needed to run the application.

- [x] Review opening journal data, post opening balances, require independent manual journal review, record cash transfers and borrowing.
- [x] Customer credit limits, statements including advances and aging bands.
- [x] Monthly journal schedules with manual or scheduled posting for prepayments and deferred income.
- [x] Local VAT and TDS settlement, financial reporting and fiscal close to retained earnings.
- [x] Verify posting, permission boundaries, retries, recovery and browser workflows on test data.
- [x] Post salary batches with manual TDS and support SKU scanners that send Enter.
- [x] Post partial deliveries and track the remaining approved order quantities.
- [x] Add date-filtered day, bank, cash and account books, separate bank references, multiple cash and bank accounts, groups, transfers and balance comparisons.
- [x] Support local dated VAT rates, tax-inclusive and exclusive billing, zero-rated products, input VAT on expenses, TDS by percentage, TDS recovery and balance write-offs.
- [x] Report VAT against the ledger, purchases, sales, withholding, project results, financial ratios and stock movements by location.
- [x] Map Excel and delimited exports, convert a subset of Tally contact XML, verify supporting balances, apply reviewer policy and post an atomic opening with receipt.
- [x] Match multiple same-day bank statement lines and ledger entries, classify cash movements and show a 13-week due-date forecast.
- [x] Track fixed-rate loans individually, preview EMI and equal-principal schedules, split payments into interest and principal and forecast upcoming installments.
- [ ] Support indexed floating-rate loans, partial arrears settlements and accrued borrowing costs.

## Implemented in the pilot

- [x] Double-entry journals, general ledger, stock and tax controls, reversals and idempotent posting.
- [x] Sales invoices, quotations, purchases, cash POS, partial payments, TDS values and VAT movements.
- [x] Partial debit and credit notes, refunds, customer and supplier advances, application to specific invoices and opening invoices.
- [x] Foreign-currency conversion at invoice entry and realized exchange differences on single-document settlements.
- [x] Bank CSV import and matching, permanent period locks with trial balance snapshots, and company comparisons.
- [x] Warehouse transfers, average cost by location, physical counts, opening stock, and component-to-finished-item production runs.
- [x] Sales and purchase orders with separate preparer and reviewer, optional purchase-order enforcement and partial or full fulfillment.
- [x] Employee records, salary vouchers, asset depreciation, disposal, expense budgets, project tagging and cost reports.
- [x] CRM pipeline, conversion to customer, POS drawer shifts, document evidence and role-based download access.
- [x] Authenticator enrollment, replay checks, password throttling, private user provisioning, salary identity restrictions and audit history.
- [x] Encrypted draft recovery, workspace restoration, discard, and confirmation after interrupted posting.
- [x] PostgreSQL locking, incremental voucher refresh, bounded history requests, paged audit logs and company-level aggregation.
- [x] Docker packaging, Caddy template, health endpoint, PostgreSQL dump and restore test, backup timer templates and CI definition.

## Engineering still open

### Launch priority

- [ ] Nepal statutory invoice templates, jurisdiction-specific tax category rules, payroll deductions and reporting. Verify permitted billing methods before issuing official invoices.
- [ ] Rehearse migration of existing customers, outstanding invoices, assets and stock with real references and an approved opening journal. Resolve migration conflicts in reserved account codes.
- [ ] Verify annual closing, retained earnings, VAT filings, TDS categories, return numbering, tax on asset disposals, stock write-downs and backdated adjustments against accountant-approved cases.
- [ ] Complete privacy design for payroll totals and staff duties. Validate console recovery procedures and add external audit retention, live scanner verification, data retention controls and independent testing.
- [ ] Profile large books with the intended number of active users. Move remaining client-side rollups, exports and searches to server-side pagination. Test high availability, transaction recovery, failover and key rotation.

### Extended workflows

- [ ] GS1 labels and supplier invoice line import.
- [ ] Intercompany trading, partial repayments and paired approvals, separate foreign currency ledgers, bank feeds and cross-date or mixed-direction settlement batches.
- [ ] Leave carryover, final settlement, arrears and statutory payroll, fixed-asset tax books, approval thresholds outside journals and configurable approval chains.
- [ ] Capacity and multi-stage production planning, automatic labor absorption, offline cold start, and physical printer and scanner validation.
- [ ] Advanced CRM activities, documents and OCR, project budgets and time tracking, integrations and full operating scenarios. AI and IRD submission remain excluded.

### Commercial launch

- [ ] Hosted tenant provisioning, tenant quotas, subscriptions, billing gateway, plan enforcement, monitoring and support tools.
- [ ] Signed self-hosted packages, licensing and upgrades, customer installation testing, service agreements and commercial release approval.

## Decisions and external prerequisites

- [ ] Confirm the legal entity, product name, approved roles, tax registration, actual tax treatments and invoice series. Have a Nepal CA validate statutory output.
- [ ] Select a VPS, domain, DNS and protected backup destination. Agree on recovery point, recovery time, availability and retention objectives.
- [ ] Complete security, third-party license, privacy, distribution and support review. Conduct a supervised parallel accounting period before switching over.

## Remaining requests from the expanded scope

The pilot delivers selected workflows across the requested modules. These acceptance targets remain open beyond the launch tasks above.

| Area | What still needs to be delivered or verified |
| --- | --- |
| Billing | Live QR collection, provider confirmation, live email delivery verification, flexible page design and offline cold start with device conflict handling |
| Ledger | Templates for non-journal vouchers, group consolidation across different charts, trade eliminations and cross-branch trading |
| Nepal and HR | Accountant review of tax and contribution rules, statutory caps, statutory salary and pool adjustments, return forms, full bilingual layouts and leave carryover |
| Stock | Date-specific lots within a single purchase line |
| Banking | Bank-specific cheque forms and feeds, live wallet APIs, floating rates, direct debits and credit scoring |
| Migration | Rehearsals with actual Tally 7.2, ERP 9, Prime, BUSY, Marg, Swastik and Tigg exports, proprietary formats, advanced voucher types, original audit history and correction of openings with later activity |
| Analysis | Cost classification beyond COGS for break-even, operating-only cash burn and comparisons across heterogeneous charts |
| Security | Department-specific posting approvals, live login alert verification, production monitoring, off-site and point-in-time recovery, failover, independent security and capacity reviews |
