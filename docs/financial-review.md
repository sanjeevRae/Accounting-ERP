# Financial review and operations

Back up the database, apply migration 0022 and deploy matching web, static and import worker releases. Rerun the checklist and prepare unsigned periods again after upgrading. Older workbooks lack the two new sheets.

## Monthly review

Open **Financial review** as an owner, accountant or auditor. The dates support AD input and the existing BS date picker. Amounts are NPR. Use **Run** after changing dates. **CSV** exports the visible tables. **Workbook** exports the audit file for the selected reporting period.

| Tab | How to read it |
| --- | --- |
| Statements | Compare two non-overlapping periods. The default uses the same number of days immediately before the selected range. **Prior year** proposes the same AD dates a year earlier. Enter actual fiscal boundaries for BS year comparisons. |
| Monthly | Income, expenses and net profit by AD month for up to 36 months. The first and last months include only selected dates. |
| Forecast | Thirteen seven-day windows starting today. Week one includes overdue open sales, purchase bills and scheduled term loan dues. Change the collection percentage and reserve to stress test liquidity. |
| Workpapers | Requests, findings, responses, decisions, relationship declarations and statement notes for the exact period. **All open through end** includes earlier unresolved tasks. |
| Related parties | Latest relationship declaration per contact in the selected period and movement on customer, supplier and advance control accounts. Debit balances are positive in Excel. |

Income and expense activity exclude year-end journals. The balance sheet includes year-end postings and adds the unclosed net result to equity. Check that the balance difference is zero. Choose a ledger to inspect current period entries. The ledger includes actual closing journals.

**Design report** saves up to 20 private layouts per company membership. Enter one section per line. Each code may appear once. Use one account class in each section. For example

```text
Liquid funds = 1000, 1010
Receivables = 1100
Operating costs = 5300, 5400, 5500
```

Subtotals use each ledger's normal sign. Custom sections can cover part of a statement. Check the standard statements for the full balance. Removing a layout leaves the books unchanged.

The forecast applies the collection assumption to weekly receivables and deducts bills and loan payments at face value. It includes principal and interest from current schedules, with prepayments, refinancings and reversals reflected. A negative **Above reserve** figure shows a funding gap. Plan wages, taxes, new sales, pooled loans and other future movements separately. **Reports → Cash forecast** remains available for historical cutoffs with overdue amounts shown separately.

## Review evidence

1. An owner or auditor opens a request or finding with a deadline. Add a voucher number to link reviewable evidence. Keep sensitive salary, identity and bank details out of shared notes.
2. A different owner or accountant responds. An owner or auditor other than the respondent resolves the task or reopens it for another response. Concurrent decisions require a fresh version. Arrange separate logins before opening tasks.
3. Use **Statement note** to explain a ledger balance. A bookkeeper declares each related party under **Related parties**. Record corrections as additional entries. The related-party schedule covers control accounts, so review standalone journals and other disclosures separately.
4. Run **Period review**. Outstanding tasks through period end block sign-off. They also block locking when the existing resolve-before-close policy is enabled. The workbook includes **Workpapers** and **Related parties** for the exact period. Export earlier periods separately for their original correspondence.
5. Run `python manage.py verify_books` and retain the signed event archive and supporting files outside the application. The verifier checks workpaper fingerprints. A database administrator with access to signing secrets remains trusted.

## Bank advances between branches

In **Control desk → Branches**, use **New advance** for a bank movement that has already taken place. Select both banks, give the transfer a unique reference, and confirm the amount. Khata records the transaction in both books. It cannot instruct the bank to transfer money.

- The same login must own both companies. Both dates must be open. When either company requires journal review, paired advances and repayments are unavailable. Use the existing reviewed process with separate ledgers for those companies.
- The sending company debits BRREC and credits its bank. The receiving company debits its bank and credits BRPAY. Posting either completes in both companies or rolls back in both. A retry using the same request key reuses the original result.
- **Repay in full** records the opposite bank movement. For errors use **Reverse pair** with a new reference and reason. Reverse an active repayment before reversing its advance. Reconcile bank entries on each side.
- Comparing both branches automatically eliminates the paired control balances and movements, including earlier advances. Selecting just one retains its balance. Keep manual eliminations off BRREC and BRPAY. The combined report leaves each branch ledger unchanged.

This workflow covers NPR bank advances and full repayments. Intercompany trade invoices, FX, partial repayments and multi-stage approval of paired transfers require separate handling.

## Payroll, commission and stock

- **Payroll & assets → Employees → Revise salary** records the reason and effective month. The revision applies to the first full AD or BS month beginning on or after that date. Later paid periods and locked dates prevent backdating. Check the suggested gross pay, attendance, contributions and withholding before posting. Existing pay vouchers remain unchanged.
- **Control desk → Access** offers annual or monthly leave for an employee portal. Annual is the default. Monthly credits whole days at the start of each AD month using the annual allowance times elapsed months including this month, divided by 12 and rounded down. Pending and approved requests consume the balance. Rejected days are released. No carryover or borrowing from future years applies to monthly accrual.
- **Period review → Trading** estimates commission on positive operator sales excluding VAT and invoice rounding. Returns and reversals affect the original seller in the adjustment period. Owners can **Settle** a locked sales period on an open date. The server checks ledger 4000 and rejects overlapping settlements. Choose an eligible expense ledger, payment account and appropriate TDS. Check payroll and other expenses first to avoid paying twice. This separate payment does not update employee payroll.
- **Operations → Orders** allows multiple pending physical receipts or dispatches within approved quantities. Match invoices oldest first to preserve cumulative price and VAT rounding. Reverse newest first. Each match clears the temporary balance without repeating stock movement.
- **Inventory → Production → Production run** offers **Check materials** for a saved untracked recipe. Review scaled quantities, warehouse stock, active reservations, shortages, average or FIFO input costs and overhead. The preview reserves nothing. Production checks inputs again when posted.
- **Quick ledger → Find vouchers** searches numbers, contact names, voucher types and memos with 75 rows per page. A new search refreshes the cutoff. Private payroll, staff advances and their reversals are excluded. Department users retain their project-specific ledger only.

Use the [release checklist](roadmap.md) before deploying to live users.
