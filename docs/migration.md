# Moving a business to Khata

Start with an NPR opening, voucher history, or both in sequence. Try the [practice files](import-examples/README.md) in a fresh company. Use a private staging company and synthetic or approved test data first. Keep the source system, original exports, backup and audit reports available for prior-period enquiries. A spreadsheet exported by another ERP can be mapped in the wizard. See [historical vouchers](#historical-vouchers) for the separate CSV workflow. Proprietary database files, native vendor invoice sequences and foreign-currency open items need separate work.

To test a redacted export against independent closing balances on an isolated staging database, follow the [rehearsal instructions](essentials.md#rehearse-migration).

## Before the first import

1. Back up the installation. Install the pinned requirements, apply Django migrations through 0022 and deploy the updated static files together. Use the [VPS guide](vps.md) for production packaging.
2. Agree on a cutover date with the accountant. Prefer the day after an approved fiscal close. Keep the source read-only after the final export. Export the closing **balance sheet trial balance** including retained earnings, all banks, cash, VAT, TDS and control balances. Omit headers above the column titles, totals, zero lines, subtotals and closing income and expense lines. Do not drop a nonzero profit or loss. Close it in the source first.
3. Export outstanding bills, unused advances, stock by location at carrying value and the asset register. Keep supplier invoices and customer invoices separate from advances. Make a list of uncleared cheques and deposits and reconcile each bank. Opening cash and bank balances are ledger amounts. Outstanding instruments are not reconstructed automatically.
4. Create a new company for financial balances. A company with existing vouchers or period locks can still import new master records. Existing master records are never overwritten. Review the business name and account codes. Add a second accountant if the journal review policy is on.

## Using the wizard

Open **Finance desk → Opening balances → Import data** as owner, or **Settings → Import data**. Shared demo mode disables file imports. Select the source profile before uploading files and an AD cutover date. Download the template for each relevant section. Import only new records. Existing contacts, SKUs and locations can be referenced without uploading them again.

Use UTF-8 CSV, tab-separated text, or one visible worksheet per XLSX. The heading row comes first. Use plain values, AD dates in YYYY-MM-DD and identifiers stored as text so leading zeros survive. Monetary amounts are in NPR with up to two decimal places. List quantities to three decimal places. Omit currency signs. Remove formulas, merged report headings, hidden rows, macros and extra sheets. Limits are 5,000 rows across files per request, 60 columns per file, 1.5 MB combined converted text, and 8 MB uncompressed per workbook. Split master records across requests if needed. Financial details and trial balance must fit together in a single request.

For Tally contacts, the wizard also reads well-formed ledger master XML with direct Sundry Debtors and Sundry Creditors parents. It uses the name, group, address and phone fields. Review the skipped ledger count. Subgroups, other ledgers, PAN, taxes, opening amounts and vouchers are excluded from this conversion. Use a spreadsheet for those supported fields. If the export contains unsupported XML, use CSV or XLSX instead.

| Section | Required columns | Rules |
| --- | --- | --- |
| Additional accounts | code, name, kind | New numeric codes only. Asset, Liability, Equity, Income or Expense. Optional book is cash or bank on assets. Optional group is a reporting label. |
| Contacts | name, kind | Customer or supplier. Optional pan, contact, address, limit. Credit limit is for customers only. Use distinct names for dual roles. |
| Items | sku, name, unit, price, stock, taxable | Selling price, yes/no for stock, yes/no/zero for VAT. Optional reorder in whole units. Optional tracking accepts none, batch or serial. |
| Warehouses | name | Main already exists. |
| Bills | party, reference, due, amount | Exact contact name, original reference, original due date, positive remaining amount. Due dates can predate cutover. |
| Advances | party, reference, amount | Positive unused amount. Reference must be unique per party across bills and advances. |
| Stock | sku, warehouse, qty, value | Enter positive quantity and total carrying value per SKU and location. For tracked items add lot and split by batch or serial. Optional manufactured and expiry dates use YYYY-MM-DD. |
| Assets | reference, name, acquired, cost, accumulated, residual, months | Original cost and date, previous book depreciation, residual, remaining life in months. Zero months requires no remaining depreciable basis. Next installment starts in the month after cutover. |
| Trial balance | code, debit, credit | Full balance sheet with one nonzero side per source ledger. Use **Match ledgers** to associate old numbers or names with Khata codes. Multiple same-side balances can share a target. Never map to 3300. |

Check suggested columns, explicitly confirm ignored columns and verify every ledger mapping. Uploaded rows are validated on the server. Review the sample rows, counts, warnings, totals and the full original files. The preview shows up to three sample rows per section. The ledger preview includes every target account balance. Correct any file errors and preview again. For a reviewed financial import, a separate accountant opens **Review import** in the same company with identical files, date, source and mappings, checks the receipt prefix against the owner’s preview, and selects **Approve import**. Share that code privately with the owner. The owner confirms the import. Review codes expire after 30 minutes.

## Example and reconciliation

For tracked stock, identify the SKU’s tracking type on the items sheet or use an existing tracked item. Use one row per batch per warehouse. Reuse the same dates for the same batch across locations. Use one unit per serial and list each serial once per SKU across all locations. Codes are uppercased. Leave lot and dates empty on untracked rows. Expired stock and future manufacture dates relative to the opening date are rejected. The values of all rows combined must match inventory account 1200. Reversing an untouched opening retains the lot records and offsets each lot’s quantity and value.

For example, if PAPER uses batch tracking and PHONE uses serial tracking, this stock sheet contributes NPR 50,300 to account 1200.

```csv
sku,warehouse,qty,value,lot,manufactured,expiry
PAPER,Main,2,200,A,,
PAPER,Main,1,100,B,,
PHONE,Main,1,50000,SN101,,
```

A business starts with NPR 1,000 in the bank, an NPR 200 customer invoice, NPR 300 in stock and an NPR 100 unpaid supplier bill. The equity credit is NPR 1,400. Use existing contacts and items or include them with the import. Check the totals against the source.

```csv
code,debit,credit
1010,1000,
1100,200,
1200,300,
2000,,100
3000,,1400
```

```csv
party,reference,due,amount
Retail customer,OLD-17,2025-07-20,200
Paper supplier,B-31,2025-07-22,100
```

```csv
sku,warehouse,qty,value
PAPER,Main,12,300
```

The importer checks customer dues against 1100, inventory against 1200, supplier advances against 1400, asset cost and prior depreciation against 1500 and 1510, supplier dues against 2000 and customer advances against 2400. It derives the opening offset entries, then checks the actual posted ledger against the preview before commit. Account 3300 must net to zero. Input VAT and TDS receivable use 1300 and 1310, output VAT and TDS payable use 2100 and 2200. Opening taxes carry balances forward without creating taxable turnover.

Compare **Reports → Trial balance**, **Reconciliation**, **Aging bands**, **Statements**, **Books & tax → VAT summary**, each bank, stock cards and **Payroll & assets → Assets** with signed source reports. Check each open item by original reference. Run `python manage.py verify_books` before recording live transactions. Test collection, payment, stock sale, depreciation, reversal and year-end on a separate rehearsal copy.

## Source profiles and supported data

Select **Finance desk → Opening balances → Migration center**. **Settings → Import voucher history** opens the same center. Choose **Opening balances & records** to import masters and opening amounts. Select your source before uploading. The mapping rules are deterministic. Each row below lists examples of headings the corresponding profile recognizes. Export names, formats and conventions vary by version.

| Source | Examples of suggested opening columns | Historical exports |
| --- | --- | --- |
| Tally 7.2, ERP 9 and Prime | Name of ledger, Parent, Part number, Godown name, Pending balance | Supported Tally XML subset or spreadsheets |
| BUSY | Account name, Acc group, Item alias, Material centre, Pending amt | Spreadsheet with voucher numbers, dates, type, tax, totals and details |
| Marg ERP 9 | Ledger, Ledger group, Product ID, Sale rate per unit, Balance qty | Spreadsheet |
| Swastik | Ledger description, Product short name, Godown description, PAN VAT no | Spreadsheet with AD dates |
| Tigg | Contact name, Contact type, Item SKU, Selling rate, Amount due | Spreadsheet |
| Other | Standard template headings or manual mapping | Standard template or mapped headings |

Use **Match ledgers** to check exact account codes, normalized names and common names such as Sundry Debtors. Inspect each suggestion. Unclear or conflicting mappings require correction. Confirm unused source columns explicitly. The source profile cannot certify the vendor format. Archive the original data separately, including information that cannot be represented in Khata.

## Interruption and correction

**Save checkpoint** stores the converted opening files and column selections encrypted under the installation key and your company membership. Wait for confirmation. Each save creates a separate snapshot. Open **Migration center → Resume → Resume opening** to continue. Check the cutover date and mappings again. Keep independent copies of the original files. Files selected since your last save must be selected again. Discard old snapshots once verified. Unfinished drafts, paused jobs, failed jobs and pending reviews are removed from the active list and their payloads purged by the worker after seven days of inactivity. Protect database backups, which may retain earlier copies. Completed jobs retain the comparison report, voucher references and event trail. No one should send raw books or credentials in chat.

Opening imports commit together. A failed write rolls back the request. If the response is lost, retry the same confirmation or inspect the latest 20 receipts under **Finance desk → Opening balances** and the audit trail before submitting again.

Select **Compare** on a recent financial receipt to see the original mapped balances, actual imported amounts, differences and current balances. Earlier releases may lack a source snapshot. The owner can **Reverse financial opening** after entering a reason and confirming only if the opening is the latest untouched event in an unlocked company. Khata creates compensating entries for every imported voucher at the opening date and checks that all account and stock balances return to zero. Original documents, audit history, contacts, accounts, products and warehouses remain. Correct the financial files and import only the financial sections again on the same or a later date. After further activity use reviewed corrections or a separate restore rehearsal. Never restore an old backup over newer postings.

## Historical vouchers

1. Finish master records first. Keep the source read-only during cutover. Close registers, pause automated postings and exclude concurrent data entry. Reconcile bank and inventory history first. Use transactions **strictly after** the opening date, in chronological order. If replaying all available history, begin with the prior balances needed to support it. Never count a voucher in both history and opening balances.
2. The owner selects a source and uploads chronological CSV, TSV, values-only XLSX or supported Tally voucher XML in **Migration center**. Use one file per job, up to 1.5 MB, 5,000 data lines, 100 lines per voucher and 3 MB after normalization. Split larger exports between complete vouchers. Review one job at a time. Unique source IDs must be grouped together and remain unique across files and types. Prefix overlapping series consistently, including settlement references.
3. Supply an independent **Source closing trial balance** in CSV or TSV for the end of that file. Include all nonzero balance sheet, income and expense accounts. Use `code,debit,credit`, one positive side per line, and match names or codes to the chart. Missing or extra amounts block posting. With no closing file, review every projection manually. The source closing balance report and voucher totals are different checks.
4. **Check history** sends the job to the worker. A trial replay uses the posting engine inside a rolled-back transaction. Database sequence IDs can advance. Review the comparison, references and **Inspect converted lines and ledger mappings** before accepting. Check payment terms, stock, discounts, VAT, withholding and cash accounts. Download the comparison for your records.
5. If journal review is required, a separate unrestricted accountant opens the same job, checks the figures and selects **Approve history**. The owner starts within 30 minutes. Approval and current roles are checked again before posting. If the source or books change, recheck before beginning.
6. The owner chooses **Post reviewed history**. The worker posts up to 50 vouchers per batch, never splitting a voucher. Each committed batch is saved with its checkpoint and source IDs. You may close the browser. Reopen **Migration center** to monitor progress or pause between batches. Restarting the worker continues after the last committed batch. A crash inside a transaction rolls back that batch.
7. If an error occurs, examine the batch count and message. Completed batches stay posted. Reconcile them before resuming or preparing the remaining source rows. An intervening change to the books blocks the old plan. Discarding files does not reverse postings. For a correction use **Control desk → Policies → Reverse import** on affected history batches, newest first, then use distinct replacement IDs. Always run `python manage.py verify_books` and check the trial balance, stock, tax ledgers, receivables and payables by original reference after each job.

For an installation without a worker, **Process next step** handles individual small checks and posting steps. The **Small CSV import** path is the earlier interactive preview and approval workflow for up to 100 vouchers and 500 lines per file. It retains its own template and approval code. Use the queue for the extended template and independent closing comparison.

### History template

The migration center suggests tabular headings such as Voucher No, Voucher Type, Date, Invoice Total and VAT Amount. Rename ambiguous or extra columns explicitly in a working copy. Keep the original export. Every voucher needs `id,day,kind,total,vat` including explicit zero VAT when applicable. Enter AD dates, positive amounts and NPR document totals including VAT. Repeat the header values on each detail row. Enter a memo for journals, expenses, treasury entries, assets, returns and adjustments. Use exact party names and item SKUs.

| Kind | Additional fields and meaning |
| --- | --- |
| sale, purchase | party, due, warehouse, pricing, sku, qty, price, discount. Optional lot, manufactured, expiry for tracked stock. For foreign invoices repeat currency and fx_rate in NPR per foreign unit. Price and discount are in the invoicing currency. The purchase ID is the bill reference. |
| pos | Item lines and cash ledger, optional customer. One tender only. |
| receipt, payment | party, cash, against and amount per allocation. Use source IDs or matching active opening references. Repeat total tds across allocations. Optional actual for a single foreign bill is net NPR transferred. |
| journal | One ledger account per row with debit or credit. Use dedicated vouchers for control accounts. |
| advance, apply | Enter party and total. For advance supply cash. For apply supply advance and against source IDs. |
| credit, debit | One returned SKU per note, qty, original ID in against, party, cash for refunds and lot if needed. |
| expense | account, cash, optional tds and pricing of none, inclusive or exclusive. |
| writeoff | party, against, account and reason in memo. |
| funds | cash, purpose and destination for Transfer. Also supports Capital, Drawings, Borrow and principal-only Repay. |
| tax_payment | cash and purpose of VAT, TDS or TDS recovery. Total includes any VAT credit offset. |
| asset, depreciation, disposal | For asset use cash, life in months and residual. Depreciation references the asset ID in against. Disposal uses against, cash, original cost in total and sale proceeds in amount. |
| transfer | sku, qty, source warehouse, destination warehouse and carrying cost in total. |

### Tally XML boundaries

Use separate master and voucher exports. Vouchers need plain NPR signed amounts with debits negative, dates in YYYYMMDD and distinct voucher numbers. The converter handles simple item sales and purchases, ledger journals, two-account contra entries, receipts and payments with explicit against-reference allocations. Use exact contact names, unique item names or SKUs and matching units. Confirm the mapped cash or bank ledger. Supply explicit due dates for credit terms. With no due date, the posting date is used. Check the preview before accepting.

Convert complex discounts, tracking details, additional charges and unsupported XML vouchers to supported spreadsheet rows only after reconciliation. Cancelled vouchers, prior audit changes, attachments, handwritten numbering, proprietary databases, historical payroll and detailed loan schedules cannot be recreated automatically. Preserve these in the original read-only system. Real customer exports, local reporting requirements and external signoff remain necessary before moving a live business.
