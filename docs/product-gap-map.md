# Accounting capability review

Khata is a Nepal-focused accounting pilot. The comparison uses the requested products as workflow benchmarks. It is based on code, tests, and the accounting requirements, with no live vendor installations, version-specific feature audit, customer backups or vendor-certified export samples. A source label records provenance. It does not prove compatibility with that product's native database. IRD submission remains excluded by design.

See the [period and payroll guide](development-plan.md), [role guide](review-desk.md), [Control desk guide](control-desk.md) and [billing and trading guide](trading.md) for the latest workflows and deployment notes.

## What works today

| Area | Available workflows | Important boundary |
| --- | --- | --- |
| [Financial review](financial-review.md) | Comparative statements, monthly trends, report layouts, evidence requests, related-party schedules, cash scenarios and paired bank advances | Paired transfers cover bank advances and full repayment between companies owned by the same login. |
| Essential controls | Department access by allowed projects, Quick ledger, independent CSV checks, dry-run migration, security checks and encrypted restore automation | [Production readiness](essentials.md) requires independent approvals, customer data and VPS testing. |
| Period review | Trial and control accounts, tax movements, duplicate candidates, repeatable samples, material items, independent decisions, printable confirmations and Excel workpapers | Private payroll records need separate review. Signing does not lock postings. |
| Payroll | AD and BS salary periods, salary revisions, monthly leave accrual, attendance adjustments, dated fund rates, base caps, eligibility and pay runs | An accountant supplies applicable terms and validates statutory treatment. |
| Ledgers | Chart, manual and reviewed journals, contra transfers, day book, cash book, bank book, account ledger, group totals, balance sheet, trial balance, P&L and period locking | Hierarchical group totals and splits across two projects for expenses and journals. Financial reports in NPR |
| Selling and buying | Quotes, orders, approvals, partial fulfillment, credit and cash sales, POS, returns, advances, allocations, aging, statements, credit limits and write-offs | Pre-invoice notes and matching require an approved stock order and oldest-first matching across pending deliveries |
| Tax | Editable and dated VAT, inclusive and exclusive amounts, exempt and zero rating, VAT on expenses, TDS by amount or percentage, settlement, recovery and reconciliation | Configurable eligibility and tax bands require professional review. No filing or certification |
| Finance | Separate fixed-rate term loans, pooled borrowing, capital movements, scheduled journals, straight-line and accelerated depreciation, disposal, budgets, financial ratios, realized FX differences on single bills, cheque recording, full payoff, cash flow and 13-week forecast | [Closing](closing.md) supports receivable and payable FX adjustments, customer interest, provisions and saved branch elimination worksheets. Loan interest posts on payment |
| Inventory | Average or FIFO by warehouse, stock cards, pack units, MRP, free quantities, multiple lots and serials, reservations, freight allocation, recipe cost and shortage previews, overhead, work in progress, expiry and scanner entry | Tracked production supports one finished SKU per run. Opening imports accept one row per lot and location |
| Continuity and access | Owner, accountant, auditor, cashier and viewer permissions, optional or enforced MFA, draft recovery, retry protection, event trail and backup tooling | Recovery depends on confirmed saves. Database administrators can modify stored data |
| Migration | Vendor heading profiles, CSV, TSV, one-sheet XLSX, Tally contacts and six XML voucher types, reviewed opening reversal and comparison | Resumable replay supports 18 template types. Native backups need conversion |

## Comparison and acceptance targets

The rows identify workflows to prove in a side-by-side evaluation. Features and formats can vary by product version, country and licence.

| Benchmark | Start with these Khata workflows | Remaining acceptance tests |
| --- | --- | --- |
| Tally 7.2 | Ledger and voucher entry, bill references, opening trial balance and stock | Rehearse an actual legacy export, verify encoding, fiscal dates, group ancestry and historical voucher numbers |
| TallyPrime | Multiple banks, registers, reviewed journals, cost centres and outstanding bills | Validate native XML variants, split allocations, account hierarchies, post-dated instruments, interest and revaluation |
| BUSY Accounting | Mapped masters and balances, orders, inventory, taxation and bank reconciliation | Check price lists, alternate units, discount schemes, serial/batch ledgers and branch reporting |
| Marg ERP 9 | POS, SKU lookup, purchase returns, stock and expiry-sensitive migration review | Validate batch, expiry and near-expiry returns. Test MRP, free stock, pack conversions and distributor schemes before a pharmacy rollout |
| Swastik Accounting | Nepal fiscal years, AD input, BS voucher dates, PAN, VAT, TDS, trial balance and statements | Validate real Nepali exports, BS input, local tax schedules, print formats, withholding classes and auditor workpapers |
| Tigg | Web access, company switching, drafts, uploads, orders, inventory, POS, CRM and project reporting | Verify source export coverage, offline and restaurant POS requirements, approval routing, mobile workflows and integration needs |

## Implementation checklist

- [x] **Migration** — templates, column matching, explicit ignored columns, source ledger mapping, duplicate rejection, line errors, contacts, items, locations and accounts.
- [x] **Financial opening** — open invoices and bills, advances, stock carrying values, prior asset depreciation, tax balances, automatic offset reconciliation, review tickets and receipts. See the [migration guide](migration.md).
- [x] **Treasury** — grouped same-day matching, unmatch controls, classified cash flows, individual EMI and equal-principal loan schedules, protected ledgers and a 13-week forecast including scheduled loan installments. See the [finance guide](finance.md).
- [x] **Quality** — browser cutover, conditional reviewer separation, rollback, changed-file rejection, workbook and XML handling, group clearance and locking, 5,000-contact import and 10,000-voucher ledger tests.
- [ ] **Before any live cutover** — get anonymized exports and independent control reports for the exact product version. Reconcile each account, party, reference, warehouse, asset and tax period to zero difference. Rehearse a restore and parallel close. Secure accountant signoff on statutory formats and policies.
- [ ] **Migration coverage** — validate adapters against redacted customer exports by version. Add cancellation history, supporting attachments, foreign opening balances and source audit links. Prove replay equals the source trial balance and cannot duplicate an opening.
- [ ] **Core finance** — floating rates, accrued borrowing costs, bank-specific cheque printing, bank feeds, formal cash flow policy for journals, extended multi-project allocations and intercompany trade matching.
- [ ] **Trading and production** — offline cold start.
- [ ] **Security and scale** include finer payroll permissions, immutable off-host audit retention, live scanner verification, fully paged posting history and large exports, restore drills and concurrent load tests at customer size.
- [ ] **Release** — validate legal, privacy, deployment, support and monitoring requirements in the [release checklist](roadmap.md). Include payroll contributions, withholding rules, asset taxes and issue numbering in the statutory review.

## Verification evidence

The SQLite and PostgreSQL test runs each exercised 169 tests, including 126 posting and business workflow tests, 24 migration tests, 16 Chromium workflows and three performance checks. The annual review covered 100,000 synthetic journals and 200,000 entries. The concurrent writer exercise ran separately on both engines and included competing edits to the same item, requests for the same loan installment and a single POS reference. A 5,000-contact preview plus commit used 53 queries on SQLite and 27 queries on PostgreSQL in the local checks. These figures cover the service and database with synthetic data. They exclude upload, workbook conversion, page refresh and browser rendering. Quick ledger limits pages to 75 records. The full posting workspace loads history in batches. A benchmark result is not an uptime or capacity guarantee.
