# Finance desk guide

Use sample data until the accountant, security and operational checks in [the roadmap](roadmap.md) are complete. On an existing installation, back up the database, run `python manage.py migrate` and restart the application with the matching static files. The new migration preserves existing entries. Manual journal review starts off and credit limits start blank.

## Opening balances

For a reconciled opening in a new company, follow the [guided import](migration.md). This accepts previous asset depreciation, open items, tax balances and stock together. The steps below describe the manual alternative. Do not repeat an imported opening manually.

1. Add customers, suppliers, items and any additional accounts. Agree on a cutover date and signed trial balance.
2. In **Finance desk → Opening balances**, record each outstanding invoice or bill with its original reference. Record initial stock at each location before further stock movements. Both workflows use account 3300 as an offset.
3. Use **Load opening journal** to paste the remaining balance sheet lines, including the exact amount needed to clear 3300. This example covers a business with only bank funds and capital.

```csv
code,debit,credit
1010,25000,
3000,,25000
```

Use plain amounts without currency symbols. The loader accepts up to 100 lines. It creates an editable journal for review. The CSV itself is transient. Confirm the journal date, amounts and memo before posting. The loader does not deduplicate two separately submitted journals. Check **Reports → Reconciliation**, **Trial balance** and the original records before continuing. Fixed assets with historical depreciation and other controlled balances require a separate migration review.

## Everyday posting

See [Books & tax](accounting-review.md) for additional bank accounts, book and statement comparisons, write-offs, tax-inclusive prices, withholding calculations and signed registers.

- **Treasury** records deposits, withdrawals, capital, drawings, borrowing and repayments. Loan principal uses one pooled liability account, 2300. For repayments, enter the principal and any interest separately. Choose the interest expense account. Review cash and bank balances independently, including overdrafts.
- **Tax settlement** records an already determined liability payment. For NPR 13 output VAT and NPR 5.20 eligible input VAT, enter 5.20 applied and 7.80 paid. TDS payable accepts payment only. Enter a reference in the description. The software does not determine tax eligibility, file returns, initiate payments or contact an authority.
- **Journals → Review policy** lets an owner require a second user for manual journals. Add an accountant first. Pending journals have no ledger impact. Another accountant or the owner can approve or reject them. Rejection requires a reason. Other vouchers and owner-managed schedules use separate controls.
- **Credit limits** applies to new credit invoices including VAT and order fulfillment. Blank allows unlimited credit. Zero blocks credit sales. Collect or apply advances before issuing another invoice if necessary. Opening invoices and reversals can change exposure independently.
- In a bill, quotation, sales invoice or POS form, scan an existing SKU with a keyboard scanner that sends Enter. A repeated scan adds one unit. Check the selling or purchase rate before posting.
- In **Operations → Orders**, choose **Fulfill** and enter the quantity in this delivery. Use zero for skipped items. Each delivery posts its own invoice or bill. Prices remain tied to the reviewed order. Reverse the latest delivery first. Returns use credit or debit notes and do not reopen order quantities.
- Owners can use **Payroll & assets → Run payroll** for up to 100 employees at a time. Choose the AD salary month first, select unpaid employees, review gross pay and manually calculated withholding, then post. A failure rolls back the whole batch. No bank transfer occurs. The batch selection and confirmation dialogs are not recoverable drafts.

## Accruals and deferrals

Use **Accounting → Add account** to create a prepaid asset or deferred revenue liability if needed. Record the original payment or receipt separately. For example, debit a prepaid asset and credit bank for NPR 12,000 of prepaid rent. Under **Schedules**, set 12 months, total 12,000, debit rent and credit the prepaid asset. For deferred income, debit the deferral liability and credit income as it is earned.

An owner posts each due installment manually. Dates follow the first AD posting date, capped to the last available day in shorter months. Rounding differences are distributed across installments. Stop ends all future postings. Correct the latest installment on its original date before stopping or locking its period.

## Bank deposits and cash planning

In **Operations → Bank matches**, use **Match** for one equal amount or **Group** for split payments and combined deposits. Select up to 100 rows per side. Statement lines must have the same bank, date and sign. Ledger entries must be uncleared on that bank, have the same sign and be dated by the statement date. The signed amounts must agree to the paisa. Every entry clears on the selected date. **Unmatch group** releases all linked records together while the date remains open. Record any associated bank fee separately before matching.

**Reports → Cash flow** nets internal transfers and shows operating receipts and payments, asset purchases and disposals under investing, and loan principal, capital and drawings under financing. Loan interest is operating. Reversals follow the original classification on the reversal date. Imported balances and manual journals are separate so the reviewer can reconcile movements to the cash and bank books. Review the classifications before using this management report in statutory statements.

**Reports → Cash forecast** starts with cash and bank book balances at the end of the selected date. Each of the following 13 weeks assumes full collection and payment of amounts still open on their due dates. Past-due and later obligations appear separately. The funding gap is the negative portion of the lowest projected week-end or starting balance. Review actual collection risk, current arrears, wages, tax, planned spending and financing separately.

## Review and close

1. Use **Statements** for net customer or supplier balances including advances. **Aging bands** shows open invoice balances only. **Account movements** shows opening balances, debits, credits and closing balances. **Monthly results** excludes year-end transfers. Select a report row to inspect supporting entries where available.
2. Reconcile imported bank lines to actual statements. A cheque issued before a lock may clear afterward. The clearance date determines whether that change is permitted. Review inventory, returns, taxes, payroll and adjustments with the accountant.
3. Resolve pending journals, due installments, open cash registers, unmatched statement lines and any opening offset through the closing date. Run `python manage.py verify_books` and preserve a verified backup.
4. **Lock period** freezes entries without transferring earnings. For year-end use **Review fiscal close** first. It selects the next unlocked Nepal fiscal year end after that year finishes. Review the exact date and all proposed entries. Prior locked periods with untransferred results will be included. Confirm only after accountant review.
5. The annual close zeros nominal balances against account 3100 and saves the closing trial balance in **Snapshots**. Historical profit reports exclude the closing voucher. The trial balance and ledger include it. Both lock actions are permanent in the application.

Annual closing covers book balances. Statutory appropriations, distributions, reserves, consolidation, foreign currency revaluation and government-approved billing remain outside this workflow.
