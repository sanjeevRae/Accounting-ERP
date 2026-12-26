# Khata development checklist

This release targets a supervised pilot. Use a separate company with synthetic records and individual logins. AI and IRD submission stay excluded.

| Phase | Delivered | Further acceptance |
| --- | --- | --- |
| Accounting | Twelve reconciliation checks, warnings, typed schedules, straight-line and accelerated depreciation, customer and supplier confirmations, foreign invoice movements | Accountant-approved year end, asset tax pools and separate foreign currency ledgers |
| Audit | Repeatable samples, materiality, duplicate indicators, findings, independent period decisions and linked workpapers | Independent review of sampling, privacy, retention and assurance procedures |
| Nepal | VAT and TDS movement checks, withholding slips, BS or AD salary periods, dated SSF, PF and CIT terms | Local professional validation of tax treatments, contribution rules and statutory outputs |
| Operations | Reconciled drawer transfers, operator sales and commission settlement, supplier activity and saved branch eliminations | Live printers, barcode hardware, bank and payment connections, offline cold start and intercompany matching |
| Usability | Period shortcut, restored filters, drill-down, monthly and fiscal ranges, CSV and Excel | Timed user trials and full posting workspace pagination beyond Quick ledger |
| Security | Per-accountant restrictions, threshold approvals, event-linked evidence and console MFA recovery | Independent security review, off-site retention, live monitoring and disaster recovery |
| Validation | Synthetic fiscal year, database, browser, concurrency, upgrade, backup and volume exercises | Customer exports, parallel close, failover and VPS resource tests |

See [production readiness](essentials.md), the [release evidence](release.md), [remaining engineering work](roadmap.md) and [deployment runbook](vps.md).

## Month end

1. Open **Period review** and choose a range through today. Use **Last month** for the previous AD calendar month or enter BS dates. Enter the sample size, a reference and the NPR threshold. Select **Run checks**.
2. On **Checklist**, resolve trial balance differences, opening offsets, control accounts and taxes. Review negative day-end cash, unusual signs and suspense balances. Clear pending journals, due schedules, statement matches, open registers and review issues through the end date.
3. Under **Balances**, select a contact and print the statement. It nets advances with outstanding balances. Log the request, retain evidence externally and record the actual response using the company's debit or credit convention. Investigate differences manually. A recorded reply represents staff input.
4. On **Audit sample**, inspect the supporting documents. Use **Review desk** to flag, respond and verify. Review all items meeting the threshold and every sampled item. The threshold is inclusive. Zero turns the materiality filter off.
5. An owner or authorized accountant selects **Prepare period** and enters a reference. An independent Auditor opens the same range, selects **Use prepared sample**, reviews the work and signs or returns it. The signer cannot be the preparer or a posting participant in that period. Further company events other than period decisions invalidate the prepared version. Repeat the checks and prepare again.
6. Export **Workbook**. Match file IDs between Sign-off and Samples, then voucher IDs between Samples and Vouchers. Preserve exports independently. Signing records a review. The owner separately controls permanent period locks and fiscal closing.

The review sample covers posted vouchers except quotes, salary, staff advances and reversals of private payroll items. Ledger checks still include all postings. The same company, dates, reference and population produce the same ranking. Sample size is limited to 100. Each indicator shows at most 100 examples. A signature requires at least one selected voucher. Duplicate candidates match on type, day, party, total, tax and memo for selected voucher types. Repeated POS tickets are excluded. Indicators and confirmation differences require judgment. Record unresolved items as findings to block sign-off.

## Settings and calculations

- **Finance → Journals → Review policy** can require two other authorized approvers for manual journals at or above a threshold. Zero retains single approval when review is enabled. The policy applies on submission. Scheduled entries have their own authorization.
- **Finance → Schedules** supports prepaid expenses, deferred income and accrued income or expense. Record the underlying payment or receipt separately. New assets default to straight-line depreciation. Sum of digits allocates the depreciable value using declining monthly weights over the useful life. Both preserve the residual.
- **Control desk → Staff** sets employee eligibility and optional contribution policies by payment date. Fixed rates are checked when the fund is used. Set eligibility to Required for mandatory deductions. A zero cap leaves the base uncapped. New rules cannot cover posted salary payments. Pay runs use gross salary as the base before any cap. Individual vouchers can specify a lower base. Resolve overlapping AD and BS periods before switching calendars.
- **Period review → Tax** compares ledger movements against voucher amounts including returns, settlements, opening imports and reversals. Manual TDS payable journals are disclosed separately. Withholding slips are internal records. The tax tab does not file returns.
- **Period review → Trading** shows net sales excluding VAT and rounding. Returns reduce the original operator's sales. The entered commission percentage applies to positive net sales per operator. An owner can settle a locked period as a [commission expense](financial-review.md). Foreign invoice balances are NPR carrying values grouped by currency. Positive realized differences denote gains.
- **Billing → Day close** allows cash to bank transfers and the reverse for an open register. The owner may manage any open drawer. Authorized accountants may manage their own. State the transfer reason.
- **Control desk → Branches** combines aligned NPR charts. Enter balanced eliminations using debit code, credit code, amount and reason. Include the active company to save a comparison. Saved reports are private to the creator and require current access to every branch. Open a snapshot to reuse its inputs, then compare again for live figures. These adjustments only change the worksheet.

## Recovery

For a lost authenticator, verify the user's identity and recovery ticket first. On an authorized private, unrecorded console run `docker compose run --rm --no-deps web python manage.py rotate_authenticator USERNAME --reason TICKET`. The user enters their current password, enrolls the displayed key and verifies a new code. Failure leaves the old factor in place. Success revokes devices, replaces the factor and records the ticket for each membership. Do not send keys or codes through chat or store them in tickets.

Run `python manage.py verify_books` after restores. It checks the retained records against fingerprints in their events. Verify the signed archive against a separately protected copy. Database administrators with access to signing secrets remain trusted.
