# Finance desk guide

## Contacts, ledgers and credit exceptions

- **Contacts → Edit contact** lets owners correct a name, PAN, contact details and address. The customer or supplier classification stays fixed. Invoices retain the original printed identity. A phone or email change cancels unsent messages and disables reminders. Verify the new recipient and consent before enabling reminders again.
- Select a contact for its statement, invoice or bill, and payment or receipt options. Where purchase orders are mandatory, create an order instead of a direct bill.
- **Accounting → Accounts** lets owners rename custom numeric ledgers and edit reporting groups. Built-in names, codes, classes and cash or bank designations stay fixed. Labels and reporting groups affect reports for all periods. The voucher amounts remain unchanged.
- **Sales → New invoice** shows current exposure and remaining credit when the selected customer has a limit. An owner posting a direct credit invoice above the limit must enter a reason and confirm the amount. The server rechecks the customer, balance, limit and gross invoice amount. Other invoices and order fulfillment still use the standing limit. Review exceptions in **Finance desk → Credit limits**. Only owners see the reasons.
- For a receipt or payment, enter the gross amount before withholding, then select **Apply oldest first**. Review the proposed allocations before posting. This covers up to 100 open NPR invoices or bills in earliest due date order, then invoice date and voucher ID. Settle foreign invoices separately. Use the advance workflow for money that exceeds the open balance.

## Setup and workflows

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

- **Treasury** records deposits, withdrawals, capital, drawings and pooled borrowing. Its borrowing and repayment actions continue to use liability account 2300. For pooled repayments, enter principal and interest separately. Use the Loans tab for new fixed-rate loans with individual schedules. Enter each borrowing once.
- **Tax settlement** records an already determined liability payment. For NPR 13 output VAT and NPR 5.20 eligible input VAT, enter 5.20 applied and 7.80 paid. TDS payable accepts payment only. Enter a reference in the description. The software does not determine tax eligibility, file returns, initiate payments or contact an authority.
- **Journals → Review policy** lets an owner require a second user for manual journals. Add an accountant first. To require two independent approvals for larger manual journals, set an NPR threshold and provide two eligible reviewers besides the author. Pending journals have no ledger impact. Another accountant or the owner can approve or reject them. Rejection requires a reason. Other vouchers and owner-managed schedules use separate controls.
- **Credit limits** applies to new credit invoices including VAT and order fulfillment. Blank allows unlimited credit. Zero blocks credit sales without an explicit exception. Collect or apply advances before issuing another invoice if necessary. Opening invoices and reversals can change exposure independently.
- In a bill, quotation, sales invoice or POS form, scan an existing SKU with a keyboard scanner that sends Enter. A repeated scan adds one unit. Check the selling or purchase rate before posting.
- In **Operations → Orders**, choose **Fulfill** and enter the quantity in this delivery. Use zero for skipped items. Each delivery posts its own invoice or bill. Prices remain tied to the reviewed order. Reverse the latest delivery first. Returns use credit or debit notes and do not reopen order quantities.
- Owners can use **Payroll & assets → Run payroll** for up to 100 employees at a time. Choose the AD or BS salary month first, select unpaid employees, review gross pay and manually calculated withholding, then post. A failure rolls back the whole batch. No bank transfer occurs. Review the [contribution and calendar rules](development-plan.md) first. Batch selection and confirmation dialogs do not support draft recovery.

## Individual term loans

1. In **Finance desk → Loans → Receive term loan**, enter the lender, a company-wide unique agreement reference, date received, bank or cash account, amount, annual rate, number of months, first due date, repayment method and description. Choose a first payment after receipt and within one calendar month.
2. Use **Preview schedule** to compare all installments with the signed agreement before posting. An EMI keeps the payment constant except for the last rounding adjustment. Equal principal divides principal evenly and interest declines with the outstanding balance. A zero rate is supported. Terms can run from 1 to 360 months.
3. After receiving funds, post once. The transaction debits the selected cash or bank account and credits a new liability ledger such as LN00001. Existing pooled borrowings stay in 2300. Manual journals and journal schedules cannot post to LN ledgers.
4. Open **Schedule** for due dates, paid vouchers, interest, principal and remaining debt. Export CSV if needed. Record an actual installment on or after its due date, choosing the payment account and interest expense. Each payment debits principal and interest expense and credits the selected cash or bank account. No external bank transfer occurs.
5. To correct a posting, reverse installments from newest to oldest. A cleared entry must first be uncleared and any related match undone. Period locks still apply. A reversed loan retains its ledger and audit history.

Each installment represents a full month, even for a short first period. The monthly rate equals the nominal annual rate divided by 12. Interest rounds half up to paisa on opening principal. The final installment clears any remaining principal. For NPR 1,200 over 12 months at 12% with equal principal, the first payment is NPR 112 and the second is NPR 111. Dates are anchored to the first due day, capped to the end of shorter months. Interest is recorded on payment. Use **Pay off loan** to close the entire remaining balance with lender-confirmed interest. Select **Partial prepayment** to record actual principal and interest and agree a revised schedule, or **Refinance** for a principal transfer to a new agreement. See the [operating guide](closing.md). Daily loan interest accruals, floating rates, overdue partial installments and arrears fees require separate treatment. Do not use this schedule when the agreement uses a different basis.

## Accruals and deferrals

Use **Accounting → Add account** to create a prepaid asset or deferred revenue liability if needed. Record the original payment or receipt separately. For example, debit a prepaid asset and credit bank for NPR 12,000 of prepaid rent. Under **Schedules**, set 12 months, total 12,000, debit rent and credit the prepaid asset. For deferred income, debit the deferral liability and credit income as it is earned.

By default an owner posts each due installment manually. The optional [maintenance timer](vps.md#control-desk-deployment) processes schedules explicitly marked Auto. Reversing an installment restores manual mode. Dates follow the first AD posting date, capped to the last available day in shorter months. Rounding differences are distributed across installments. Stop ends all future postings. Correct the latest installment on its original date before stopping or locking its period.

## Bank deposits and cash planning

For statement uploads and column conventions see [the operating guide](closing.md#before-locking-the-books). In **Operations → Bank matches**, use **Match** for one equal amount or **Group** for split payments and combined deposits. Select up to 100 rows per side. Statement lines must have the same bank, date and sign. Ledger entries must be uncleared on that bank, have the same sign and be dated by the statement date. The signed amounts must agree to the paisa. Every entry clears on the selected date. **Unmatch group** releases all linked records together while the date remains open. Record any associated bank fee separately before matching.

**Reports → Cash flow** nets internal transfers and shows operating receipts and payments, asset purchases and disposals under investing, and loan principal, capital and drawings under financing. Loan interest is operating. Reversals follow the original classification on the reversal date. Imported balances and manual journals are separate so the reviewer can reconcile movements to the cash and bank books. Review the classifications before using this management report in statutory statements.

**Reports → Cash forecast** starts with cash and bank book balances at the end of the selected date. Each of the following 13 weeks assumes full settlement of outstanding invoices, supplier bills and scheduled term loan installments on their due dates. Payments due through the selected date and after week 13 appear separately. The funding gap is the negative portion of the lowest projected week-end or starting balance. Review actual collection risk, current arrears, wages, tax, planned spending and pooled loans separately.

## Review and close

1. Use **Statements** for net customer or supplier balances including advances. **Aging bands** shows open invoice balances only. **Account movements** shows opening balances, debits, credits and closing balances. **Monthly results** excludes year-end transfers. Select a report row to inspect supporting entries where available.
2. Reconcile imported bank lines to actual statements. A cheque issued before a lock may clear afterward. The clearance date determines whether that change is permitted. Review inventory, returns, taxes, payroll and adjustments with the accountant.
3. Resolve pending journals, due installments, open cash registers, unmatched statement lines and any opening offset through the closing date. Run `python manage.py verify_books` and preserve a verified backup.
4. **Lock period** freezes entries without transferring earnings. For year-end use **Review fiscal close** first. It selects the next unlocked Nepal fiscal year end after that year finishes. Review the exact date and all proposed entries. Prior locked periods with untransferred results will be included. Confirm only after accountant review.
5. The annual close zeros nominal balances against account 3100 and saves the closing trial balance in **Snapshots**. Historical profit reports exclude the closing voucher. The trial balance and ledger include it. Both lock actions are permanent in the application.

Annual closing covers book balances. Statutory appropriations, distributions, reserves, consolidation, foreign currency revaluation and government-approved billing remain outside this workflow.
