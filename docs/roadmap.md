# ERP delivery checklist

This checklist separates implemented pilot features from remaining engineering and external launch approvals. Evidence and limitations are in the [release audit](release.md). The [VPS runbook](vps.md) covers installation, monitoring and recovery.

## Implemented in the pilot

- [x] Double-entry journals, general ledger, stock and tax controls, reversals and idempotent posting.
- [x] Sales invoices, quotations, purchases, cash POS, partial payments, TDS values and VAT movements.
- [x] Partial debit and credit notes, refunds, customer and supplier advances, application to specific invoices and opening invoices.
- [x] Foreign-currency conversion at invoice entry and realized exchange differences on single-document settlements.
- [x] Bank CSV import and matching, permanent period locks with trial balance snapshots, and company comparisons.
- [x] Warehouse transfers, average cost by location, physical counts, opening stock, and component-to-finished-item production runs.
- [x] Sales and purchase orders with separate preparer and reviewer, optional purchase-order enforcement and full-order fulfillment.
- [x] Employee records, salary vouchers, asset depreciation, disposal, expense budgets, project tagging and cost reports.
- [x] CRM pipeline, conversion to customer, POS drawer shifts, document evidence and role-based download access.
- [x] Authenticator enrollment, replay checks, password throttling, private user provisioning, salary identity restrictions and audit history.
- [x] Encrypted draft recovery, workspace restoration, discard, and confirmation after interrupted posting.
- [x] PostgreSQL locking, incremental voucher refresh, bounded history requests, paged audit logs and company-level aggregation.
- [x] Docker packaging, Caddy template, health endpoint, PostgreSQL dump and restore test, backup timer templates and CI definition.

## Engineering still open

### Launch priority

- [ ] Nepal statutory invoice templates, effective-dated tax rules, payroll deductions and reporting, IRD/CBMS integration, retries, reconciliation and certification where required.
- [ ] Rehearse migration of existing customers, outstanding invoices, assets and stock with real references and an approved opening journal. Resolve migration conflicts in reserved account codes.
- [ ] Verify annual closing, retained earnings, VAT filings, TDS categories, return numbering, tax on asset disposals, stock write-downs and backdated adjustments against accountant-approved cases.
- [ ] Complete privacy design for payroll totals and staff duties. Add enforceable MFA policy, secure administrative recovery, tamper-resistant audit retention, attachment scanning, data retention controls and independent testing.
- [ ] Profile large books with the intended number of active users. Move remaining client-side rollups, exports and searches to server-side pagination. Test high availability, transaction recovery, failover and key rotation.

### Extended workflows

- [ ] Partial order shipments and receipt tracking, credit limits and overrides, serial/batch/expiry control, landed costs, stock reservations, barcode workflows and purchase matching.
- [ ] Branch accounting and eliminations, separate foreign currency ledgers, period-end FX revaluation, bank feeds and many-to-many statement matching.
- [ ] Recurring entries and deferred revenue schedules, leave and full payroll runs, fixed-asset tax books, approval thresholds and configurable approval chains.
- [ ] Versioned bills of materials, production planning, labor and overhead allocation, work in progress, returns against closed POS shifts, offline POS and receipt printers.
- [ ] Advanced CRM activities, documents and OCR, project budgets and time tracking, integrations, optional forecasting and reviewed AI assistance.

### Commercial launch

- [ ] Hosted tenant provisioning, tenant quotas, subscriptions, billing gateway, plan enforcement, monitoring and support tools.
- [ ] Signed self-hosted packages, licensing and upgrades, customer installation testing, service agreements and commercial release approval.

## Decisions and external prerequisites

- [ ] Confirm the legal entity, product name, approved roles, tax registration, actual tax treatments and invoice series. Have a Nepal CA validate statutory output.
- [ ] Select a VPS, domain, DNS and protected backup destination. Agree on recovery point, recovery time, availability and retention objectives.
- [ ] Obtain any required integration approval and sandbox credentials through secure environment settings. Verify the production endpoint with the authority before enabling real submissions.
- [ ] Complete security, third-party license, privacy, distribution and support review. Conduct a supervised parallel accounting period before switching over.
