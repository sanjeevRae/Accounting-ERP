# Moving a business to Khata

This is a balance-forward migration in NPR. Use a private staging company and synthetic or approved test data first. Keep the source system, original exports, backup and audit reports available for prior-period enquiries. A spreadsheet exported by another ERP can be mapped in the wizard. See [historical vouchers](#historical-vouchers) for the separate CSV workflow. Proprietary database files, native vendor invoice sequences and foreign-currency open items need separate work.

## Before the first import

1. Back up the installation. Install the pinned requirements, apply Django migrations through 0017 and deploy the updated static files together. Use the [VPS guide](vps.md) for production packaging.
2. Agree on a cutover date with the accountant. Prefer the day after an approved fiscal close. Keep the source read-only after the final export. Export the closing **balance sheet trial balance** including retained earnings, all banks, cash, VAT, TDS and control balances. Omit headers above the column titles, totals, zero lines, subtotals and closing income and expense lines. Do not drop a nonzero profit or loss. Close it in the source first.
3. Export outstanding bills, unused advances, stock by location at carrying value and the asset register. Keep supplier invoices and customer invoices separate from advances. Make a list of uncleared cheques and deposits and reconcile each bank. Opening cash and bank balances are ledger amounts. Outstanding instruments are not reconstructed automatically.
4. Create a new company for financial balances. A company with existing vouchers or period locks can still import new master records. Existing master records are never overwritten. Review the business name and account codes. Add a second accountant if the journal review policy is on.

## Using the wizard

Open **Finance desk → Opening balances → Import data** as owner, or **Settings → Import data**. Shared demo mode disables file imports. Select the source label for the receipt and an AD cutover date. Download the template for each relevant section. Import only new records. Existing contacts, SKUs and locations can be referenced without uploading them again.

Use UTF-8 CSV, tab-separated text, or one visible worksheet per XLSX. The heading row comes first. Use plain values, AD dates in YYYY-MM-DD and identifiers stored as text so leading zeros survive. Monetary amounts are in NPR with up to two decimal places. List quantities to three decimal places. Omit currency signs. Remove formulas, merged report headings, hidden rows, macros and extra sheets. Limits are 5,000 rows across files per request, 60 columns per file, 1.5 MB combined converted text, and 8 MB uncompressed per workbook. Split master records across requests if needed. Financial details and trial balance must fit together in a single request.

For Tally contacts, the wizard also reads well-formed ledger master XML with direct Sundry Debtors and Sundry Creditors parents. It uses the name, group, address and phone fields. Review the skipped ledger count. Subgroups, other ledgers, PAN, taxes, opening amounts and vouchers are excluded from this conversion. Use a spreadsheet for those supported fields. If the export contains unsupported XML, use CSV or XLSX instead.

| Section | Required columns | Rules |
| --- | --- | --- |
| Additional accounts | code, name, kind | New numeric codes only. Asset, Liability, Equity, Income or Expense. Optional book is cash or bank on assets. Optional group is a reporting label. |
| Contacts | name, kind | Customer or supplier. Optional pan, contact, address, limit. Credit limit is for customers only. Use distinct names for dual roles. |
| Items | sku, name, unit, price, stock, taxable | Selling price, yes/no for stock, yes/no/zero for VAT. Optional reorder in whole units. |
| Warehouses | name | Main already exists. |
| Bills | party, reference, due, amount | Exact contact name, original reference, original due date, positive remaining amount. Due dates can predate cutover. |
| Advances | party, reference, amount | Positive unused amount. Reference must be unique per party across bills and advances. |
| Stock | sku, warehouse, qty, value | One positive quantity and total carrying value per stocked SKU and location. No recalculation from selling price. |
| Assets | reference, name, acquired, cost, accumulated, residual, months | Original cost and date, previous book depreciation, residual, remaining life in months. Zero months requires no remaining depreciable basis. Next installment starts in the month after cutover. |
| Trial balance | code, debit, credit | Full balance sheet with one nonzero side per source ledger. Use **Match ledgers** to associate old numbers or names with Khata codes. Multiple same-side balances can share a target. Never map to 3300. |

Check suggested columns, explicitly confirm ignored columns and verify every ledger mapping. Uploaded rows are validated on the server. Review the sample rows, counts, warnings, totals and the full original files. The preview shows up to three sample rows per section. The ledger preview includes every target account balance. Correct any file errors and preview again. For a reviewed financial import, a separate accountant opens **Review import** in the same company with identical files, date, source and mappings, checks the receipt prefix against the owner’s preview, and selects **Approve import**. Share that code privately with the owner. The owner confirms the import. Review codes expire after 30 minutes.

## Example and reconciliation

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

## Interruption and correction

The wizard excludes files from saved drafts. Before confirming, keep your input files to reopen them if interrupted. A failed write rolls back the whole request. If the response is lost, retry the same confirmation or reload and inspect **Finance desk → Opening balances** for the receipt and the **Audit trail** before posting again. The latest 20 receipts are shown. An imported opening voucher carries the batch identifier. Reposting financial openings to a populated company is blocked.

There is no one-click rollback after commit. On a failed rehearsal, resolve mapping problems and repeat in a new clean staging company. For a live correction, have the owner review any necessary reversing entries with the accountant, reconcile 3300, and preserve the audit trail. Never restore an old database over newer postings. Do not run duplicate transactions in both systems after cutover.

## Historical vouchers

Use **Settings → Import voucher history** in a private company. Download the UTF-8 CSV template, retain the headings in order, and prepare 100 vouchers or fewer with at most 500 lines and 1.5 MB per batch. Match existing contacts by exact name and products by SKU. Keep source IDs unique across the company, including previous files. Import in chronological order, starting strictly after any financial opening. Never replay transactions already reflected in opening balances. Close open registers first. Normal stock, purchase approval, period and credit rules apply.

Use one row per line and repeat the first eleven columns for every line of the same voucher. Keep each voucher together. Use AD dates in YYYY-MM-DD, NPR amounts and a total including VAT. Enter zero VAT explicitly when applicable.

| Kind | Data |
| --- | --- |
| sale, purchase | Enter party, optional due date, warehouse, pricing (exclusive or inclusive), SKU, quantity, price and optional discount. Use the supplier bill reference as the purchase ID. Enter lot and purchase dates for tracked stock. |
| pos | Use the same item fields, a cash or bank ledger code and an optional customer. |
| receipt, payment | Enter party and cash or bank ledger code. Each allocation uses the source ID of a previously replayed bill in against and its amount in amount. |
| journal | Provide a memo and account code with either debit or credit on each line. Control accounts must use the relevant voucher instead. |

Review the original IDs, assigned numbers, VAT, totals and net ledger changes. Preview uses the posting service inside a rolled-back transaction. PostgreSQL internal sequence IDs may advance. With journal approval enabled, a different accountant previews the identical file and generates an approval code valid for 30 minutes. Only the owner can commit. The server replays and rechecks the file under a company lock. A mismatch rolls back the batch. Keep the original export and reconcile after each file. Corrections use owner reversals and distinct replacement IDs.

This template does not import native backups, cancellation history, vendor-specific audit records, attachments, TDS settlements, mixed tenders or foreign currencies. Verify each vendor export separately. Use an isolated rehearsal company and an independently verified backup for whole-migration rollback.

See [Import corrections](control-desk.md#import-corrections) for atomic reversals of newly imported history batches. Preserve a verified pre-import backup for opening imports.
