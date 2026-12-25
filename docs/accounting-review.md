# Accounting requirements and test plan

Scope is Nepal-focused bookkeeping in NPR, with local tax records. External submission is excluded. The comparison below maps workflows, without claiming certification or feature equivalence. Direct access to TallyHelp was unavailable. The [TallyPrime integration inventory](https://github.com/vaijaaaaa/Tally-MCP-Server) is a secondary source for voucher, day book, group, stock, cost centre and outstanding reports. Other references include [ERPNext ledger processing](https://github.com/frappe/erpnext/blob/develop/erpnext/accounts/report/general_ledger/general_ledger.py), [Odoo reporting](https://github.com/odoo/documentation/blob/18.0/content/applications/finance/accounting/reporting.rst) and [Odoo tax calculation](https://github.com/odoo/documentation/blob/18.0/content/applications/finance/accounting/taxes.rst). Tax examples from other jurisdictions do not set the rules for this installation.

| Area | Existing behavior | Required improvement and acceptance check |
| --- | --- | --- |
| Ledger and day book | Journal, account movements, trial balance and general ledger | Chronological voucher register, drill-through and printable, exportable account books with exact opening and running balances |
| Banking | Single cash and bank account, manual clearance and CSV matching | Separate registers, inter-account transfers, per-bank references and protection against cross-bank matching |
| Billing | Discount before tax, mixed taxable and exempt sales, purchases, notes | Inclusive pricing, separate zero rating, effective dates, consistent preview, returns and reversal treatment |
| Withholding | Manually entered amounts and payable settlement | Explicit percentage and base, capped deductions, separate payable and receivable movement |
| Financial reporting | Balance sheet, cash movements, profit and loss, aging, project and inventory records | Sales and purchase registers, VAT reconciliation, stock card, cost centre results and ratio analysis |
| Reliability | Company locks, idempotent postings, draft recovery, audit | Verify both databases, multiple users, date boundaries, query count, browser flow, malformed data and rollback |

## Work queue

- [x] Implement account and tax data changes, migrations and validation.
- [x] Connect the new transactions and reporting screens.
- [x] Exercise sample ledger cases, identify mismatches and iterate.
- [x] Re-run reconciliation, concurrency, regression and browser checks.
- [x] Document limits and update the remaining [product backlog](roadmap.md).

## Working with the books

Back up an existing installation and run `python manage.py migrate` before starting the new version. Migration 0007 classifies asset codes 1000 and 1010 as cash and bank, preserves the old statement references on bank 1010 and keeps existing exempt items exempt. Migration 0008 adds a ledger index. Test the upgrade on a copy of large databases and plan time for the index build.

1. In **Accounting → Add account**, create each additional till or bank as an asset with its own book. Enter a reporting group if desired. This is a flat grouping. Legacy custom assets remain general accounts. Existing registrations are permanent in this version.
2. In **Finance desk → Treasury**, use **Transfer between accounts** to choose both endpoints. The deposit and withdrawal shortcuts use the original main cash and bank accounts. Transfers shift balances without adding operating income or expense.
3. Select the correct bank during CSV import. References are unique per company and bank. Match a line with an uncleared transaction on that bank. Use **Books & tax → Bank book** to compare the statement closing amount to entries cleared through the selected date. Confirm that opening balances are cleared when appropriate. **Cash book** compares a count to the book balance and flags negative running balances. These comparisons are temporary and do not post adjustments.
4. Use **Day book** to trace posted vouchers. Debit and credit totals show journal movements, including cost and tax entries. Use the sales and purchase registers for billed amounts. Returns and reversals have the opposite sign on their own dates. Opening invoices are excluded from new turnover. Click a voucher row to inspect it. CSV and the in-app Print action use the whole selected range.
5. An owner can write off an outstanding balance from an invoice or bill. Enter the actual reason and select an expense or income account. This is a non-cash settlement. Use a credit or debit note for a return. Write-offs do not change VAT or inventory. Reverse them before changing the original invoice.
6. **Cost centres** uses one project per tagged voucher and reports unassigned activity separately. **Ratios** uses the built-in sales and cost-of-goods accounts for gross margin. Net result includes other income and expenses. Verify classification before relying on the ratios.

## Local calculation policy

- The company VAT setting is the fallback rate. **Settings → Schedule VAT** records an effective date and percentage. The most recent applicable dated rate takes precedence. Choose an effective date after existing invoice and expense activity. An order spanning a rate change needs review and a fresh approval if the rate no longer matches.
- For each line, multiply quantity by unit price, round to the currency's hundredth, subtract the discount, then convert to NPR. With exclusive pricing, VAT is the rounded product of taxable net and rate. With inclusive pricing, extract VAT as gross × rate ÷ (100 + rate), with rate in percent, rounded half up to one paisa. Subtract VAT to get net. At 13%, NPR 113 inclusive yields NPR 100 net and NPR 13 VAT. Exempt and zero-rated lines have separate register columns. Split orders and partial returns apportion rounding cumulatively.
- For an immediately paid expense, select the VAT basis and supply the bill reference if claiming input VAT. Confirm eligibility externally. For a supplier invoice with a payable, use Purchases. Avoid recording the same bill in both places.
- Use a manual TDS value or a rate. For receipts and payments the default base is the amount allocated, including VAT. For VAT-bearing expenses the default base excludes VAT. Enter an explicit lower base when required. At 1.5% of NPR 100, the withholding is NPR 1.50, leaving NPR 111.50 to transfer on a gross NPR 113 expense. Batch salary withholding remains manual. **Tax settlement → TDS receivable recovered** records money actually received.
- VAT summary reconciles opening output less input, plus period net VAT, less cash settlements, to the closing ledger. Applying an input credit reduces both accounts equally. A zero difference demonstrates internal consistency. Tax eligibility, legal rates, periodic returns, payroll taxes and official invoice authorization require independent review.

## Verification and scope

The [capability review](product-gap-map.md) covers subsequent migration, bank matching and cash reporting work. [Finance desk](finance.md) explains the cash flow classifications and forecast exclusions.

After bulk imports PostgreSQL can temporarily underestimate the number of ledger rows. The benchmark now runs ANALYZE on the empty test tables before inserting the synthetic entries. A previous query plan selected a nested loop and repeatedly scanned the same company's vouchers. The PostgreSQL account book now looks up a voucher date via the voucher primary key and only returns that date for the selected company. On a local run with stale statistics, the first and deep pages took median times of 162.3 ms and 381.1 ms. These observations use a different setup from the earlier figures below. Repeat both routine and post-import workloads on the target host.

The repeatable test in `books.benchmark` uses 10,000 synthetic vouchers and 20,000 ledger lines. It measures the query and JSON serialization only. In a local trial, the PostgreSQL median at offset 9,900 fell from 5,666.6 ms to 41.2 ms after adding an account/document index and reading near-end pages from the end. The equivalent SQLite observation fell from 48.2 to 28.8 ms. A 75-row deep page fell from 7,646 bytes to 4,390 bytes. Timing varies with database statistics, host load and table sizes. These are local measurements from the optimization pass, before the cleared-balance display was added.

The application uses the server to page cash, bank and individual account books. Quick ledger uses server-side balance queries and 75-row pages. The full posting workspace still downloads all posted history in batches. Other registers, exports and printing depend on browser memory. Large-company acceptance testing, advanced allocations beyond two projects, bank feeds, cheque printing, withholding classifications and thresholds, separate foreign currency ledgers, formal cash flow classifications, cross-branch automation and the remaining roadmap are open.

## Period validation

Run `python manage.py test books.tests books.test_migration books.browser books.benchmark` with the development requirements, then `python -m books.concurrency` against a local test database server. Use both SQLite and PostgreSQL. The test runner creates disposable databases. Repeat the [month-end procedure](development-plan.md) with independently approved amounts and compare the workbook to the source trial balance before live use.

The annual volume test creates 100,000 journals and 200,000 entries across 365 days. It checks debit totals, the review population, a repeatable 40-item sample, control differences and the serialized response size. It times the review query and calculations after loading. The fixture does not measure full browser startup, attachment traffic or sustained posting throughput.
