# Accounting and retail

## Setup

Back up before migrating through 0021. Deploy matching static files. In **Settings → Manage access**, assign a separate login to each person.

| Role | Scope |
| --- | --- |
| Owner | Settings, staff, posting, review and period locks |
| Accountant | Permitted postings, journal templates, issues, replies, period preparation and workpapers |
| Auditor | Read books, review vouchers, record confirmation replies, sign or return prepared periods and export |
| Cashier | Own register, walk-in sales, held bills and recent receipts |
| Viewer | Read books without private review discussions |

Payroll amounts remain visible in the books. Payroll identities, attachments and employee profiles are restricted to owners. Keep personal information out of comments.

## Daily use

- **Review desk** filters posted vouchers by date, party, user or number. Open includes issues, replies and changed verifications. Missing files checks active purchases, assets and expenses. Uncleared uses the period end.
- **Verify independently** requires an owner or auditor who neither prepared nor posted the voucher. New evidence or a reversal marks a verification changed. Recheck the original and its reversal separately. Verification covers the voucher and evidence at review time. It does not certify later bank matches or payments.
- **Period workbook** exports the whole date range, including reversals. Trial balance and entries use posting dates. Review and evidence status are current at export. See the [month-end guide](development-plan.md) for sample links, sign-off and balance confirmations. Protect downloaded copies.
- **Finance desk → Journals → Review policy** can block closing while issues remain open through the lock date. This is off by default. Independent manual journal approval is a separate option.
- **Accounting → posted journal → Save template** stores a named reference. **Templates → Use** starts an editable draft with the current date, original lines, memo and cost centres. Check the series before submitting.
- **Cashier** requires an open register and uses retail prices in NPR before VAT. The counter shows up to 50 recent receipts. Managers handle discounts, returns, credit sales and corrections. Close the register before reassigning access.
- **Billing → Day close** compares billed totals, POS payments, refunds and register differences by date and cashier. Reversals use their posting date and original cashier. Register figures cover each full shift. Reconcile bank deposits separately.

## Delivery checklist

- [x] Separate cashier and reviewer access. Test denials, cross-company access and price changes.
- [x] Retain review history and detect stale decisions, missing history and changed evidence.
- [x] Reconcile split payments, shift counts and workbook balances.
- [x] Test templates, held sales, approval controls and browser workflows.
- [ ] Validate real data, printers, role assignments and recovery on the target VPS before live use.

## Workflow references

[Odoo closing](https://github.com/odoo/documentation/blob/18.0/content/applications/sales/point_of_sale.rst) · [Odoo reports](https://github.com/odoo/documentation/blob/18.0/content/applications/finance/accounting/reporting.rst) · [ERPNext templates](https://github.com/frappe/erpnext/blob/develop/erpnext/accounts/doctype/journal_entry_template/journal_entry_template.json) · [OWASP authorization](https://github.com/OWASP/CheatSheetSeries/blob/master/cheatsheets/Authorization_Cheat_Sheet.md)
