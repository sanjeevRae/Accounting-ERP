# ERP delivery checklist

This checklist separates implemented pilot features from remaining engineering and external launch approvals. Evidence and limitations are in the [release audit](release.md). The [VPS runbook](vps.md) covers installation, monitoring and recovery.

## Trading and operations update

See the [operator guide](trading.md) for usage and limits.

- [x] Dedicated billing workspace, invoice and line discounts, two payment accounts, price suggestions, print layouts, barcode labels and hold/resume.
- [x] Automatic POS retry when the open browser reconnects, including changed-register checks.
- [x] Batch and serial movements, expiry checks, supplier comparisons, reorder suggestions and versioned recipes with overhead.
- [x] Cheque register, exact bank matches, full loan payoff, nested reporting groups and two-project splits on expenses and journals.
- [x] Daily attendance, leave status, overtime, allowances, contributions at supplied rates and payslips.
- [x] Reviewed CSV history replay for six voucher kinds, enforceable authenticator policy and password rotation.

## Accounting work plan

See the [comparison, formula examples and verification notes](accounting-review.md).

The [product gap map](product-gap-map.md) tracks Tally 7.2, TallyPrime, BUSY, Marg ERP 9, Swastik and Tigg evaluation scenarios. Use the [migration guide](migration.md) to rehearse an opening import.

Local books include PAN, VAT and TDS records. External tax submission is outside the product scope. No tax authority credentials are needed to run the application.

- [x] Review opening journal data, post opening balances, require independent manual journal review, record cash transfers and borrowing.
- [x] Customer credit limits, statements including advances and aging bands.
- [x] Monthly journal schedules with manual confirmation for prepayments and deferred income.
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
- [ ] Support variable-rate loans, partial prepayment, partial settlement, interest accruals and refinancing.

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
- [ ] Complete privacy design for payroll totals and staff duties. Add secure administrative recovery, tamper-resistant audit retention, attachment scanning, data retention controls and independent testing.
- [ ] Profile large books with the intended number of active users. Move remaining client-side rollups, exports and searches to server-side pagination. Test high availability, transaction recovery, failover and key rotation.

### Extended workflows

- [ ] Separate delivery notes and receipt documents, credit overrides, multiple lots per SKU line, tracked stock counts and manufacturing, landed costs, stock reservations, GS1 labels and three-way purchase matching.
- [ ] Branch accounting and eliminations, separate foreign currency ledgers, period-end FX revaluation, bank feeds and cross-date or mixed-direction settlement batches.
- [ ] Unattended recurring posting, leave and statutory payroll, fixed-asset tax books, approval thresholds and configurable approval chains.
- [ ] Production planning, automatic labor absorption, work in progress, offline cold start, and physical printer and scanner validation.
- [ ] Advanced CRM activities, documents and OCR, project budgets and time tracking, integrations, optional forecasting and reviewed AI assistance.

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
| Billing | QR collection and provider confirmation, share-by-link or email, flexible page designer, promotions, more than two tender accounts, and independent offline startup with device conflict resolution |
| Ledger and reporting | Custom voucher types, configurable interest on outstanding accounts, multi-period comparisons, general accrual automation, allowance for doubtful accounts, split allocations beyond expenses and journals, branch consolidation |
| Nepal and HR | Reviewed payroll tax slabs, withholding classes, SSF/PF/CIT eligibility and limits, automatic remittances, asset tax schedules, return forms, bilingual statutory layouts, BS payroll months and report filters, leave accrual/approvals, staff advances, attendance devices and employee access |
| Stock and production | FIFO, units and pack conversions, MRP controls, variants, tracked opening balances and production, multi-lot lines, damaged stock classification, automated reservations, landed cost and work in progress |
| Banking and finance | Cheque printing and post-deposit bounce workflow, feeds, wallet APIs, partial prepayment, refinancing, floating rates, formal interest accruals, automated reminders and credit scoring |
| History and procurement | Rehearsals against real Tally 7.2, ERP 9, Prime, BUSY, Marg, Swastik and Tigg exports, native formats, reversals, FX, evidence, multi-tender settlements, original audit history, purchase requisitions, receipt and dispatch documents, three-way matching |
| Business analysis | Break-even and cash runway with approved cost classification, growth comparisons and consolidated owner metrics |
| Security and deployment | Department-level permissions, individual device inventory and revocation, anomaly alerts, monitored off-site backups and point-in-time recovery on the actual VPS, failover exercises, capacity and security reviews |
