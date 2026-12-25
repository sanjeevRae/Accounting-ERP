# Production readiness

Use a staging copy and a separate login for each reviewer. Keep signed source totals, exceptions, reviewer names, the commit and final decisions outside the application.

| Essential | Available now | Required before live use |
| --- | --- | --- |
| Accounting | Closing balance comparison, period controls and independent posting checks | Accountant reconciles a complete parallel period and signs off |
| Nepal | VAT, TDS and salary controls in NPR | Nepal CA validates applicable rates, exemptions, payroll rules, invoices and returns |
| Recovery | Encrypted backup and scheduled restore verification | Configure independent storage, alerts, retention and recovery time targets on the VPS |
| Security | Deployment checks, mandatory MFA for new generated configurations, restricted department access | Independent assessment of the actual deployment, privacy and operating procedures |
| Migration | Rollback rehearsal with a required trial balance and voucher count | Test representative redacted exports for each supported vendor and version |
| Scale | Quick ledger and batched verification | Load test the target host with realistic posting, attachment and concurrency levels |
| Departments | Project-restricted ledger and requisitions | Approve project assignments and test with each role |

## Compare a closing period

Choose **Period review → Tax → Compare external figures** as owner. Use both CSV templates. Supply independently prepared figures from the source accounts. Check the company and date range. Export and investigate any differences. This comparison reads posted data and does not change the books.

- [Trial balance](../static/trial.csv) uses one row per nonzero closing ledger, including prior balances. Map ledger codes to the Khata chart. Enter a debit or a credit, in NPR with up to two decimal places, without thousands separators.
- [Controls](../static/controls.csv) covers activity in the date range. Fill every metric, including zero values. Use a negative amount for a net reversal. Returns reduce VAT and reversals use the date of reversal. Output and input exclude settlements and opening carry-forwards. Input includes VAT on expenses.
- TDS withheld includes supplier payments, expenses, assets and salary. TDS received covers customer receipts. Salary TDS is a subset of withholding. Salary gross excludes employer contributions. Net deducts employee contributions and salary TDS. Split employee and employer contributions by fund. Use payment dates.

To keep machine-readable evidence, use the same inputs on an authorized system. Replace the example company ID and dates. Output amounts are integer paisa. A difference causes a nonzero exit. Store the output privately.

```sh
umask 077
python manage.py verify_books --company 1
python manage.py compare_close 1 2025-01-01 2025-01-31 trial.csv controls.csv > comparison.json
```

Also reconcile individual customers, suppliers, advances, bank statements, inventory quantities, asset schedules, cutoffs and retained earnings. Matching totals can hide errors that offset each other. These reports provide evidence for review. They do not certify statutory compliance or submit anything to IRD.

## Rehearse migration

Use an isolated private staging copy with opening entries, customers, items and account mappings already in place. Use consistent pseudonyms across files. Remove personal identifiers and preserve source IDs, dates and financial relationships. Work on a copy because even rolled-back PostgreSQL inserts can advance sequences. The command refuses production and shared demo modes.

```sh
python manage.py rehearse_migration 1 "TallyPrime" history.csv closing.csv --count 2
```

Choose Tally 7.2, Tally ERP 9, TallyPrime, BUSY, Marg ERP 9, Swastik or Tigg. Use supported CSV, TSV, XLSX or Tally XML history and a separate closing trial CSV. Supply the number of distinct vouchers. [Practice files](import-examples/README.md) and [format limits](migration.md) apply. The rehearsal requires a matching trial and count and rolls back the import job and postings. Retain output hashes and compare source stock, open invoices and taxes independently. Use the existing migration center for reviewed posting.

## Department and large-book access

1. In **Settings → Manage access** choose **Department** to start a new login with purchase requests only. Existing accountants keep their current access until you restrict it.
2. In **Control desk → Access**, edit that login, select **Department ledger & requisitions**, name the department and allow its projects. Check the assignment using the restricted login. The department name alone grants no ledger visibility.
3. Staff see the catalog for purchase requests and a read-only ledger covering vouchers fully assigned to those projects. Unassigned records, private payroll, staff advances and mixed unauthorized project splits are excluded. Keep confidential text out of ledger names and document numbers. Full journal entry and full-company reporting require separate privileges. Review access after transfers.

**Dashboard → Quick ledger** loads balances and voucher lines in pages of 75. Each page respects the initial posting cutoff. Refresh to include later entries. A new default browser session opens this view above 5,000 vouchers when no server drafts are pending. **Full workspace** remains available to authorized book users for posting and draft recovery. It still loads history in batches. CSV in Quick ledger exports the visible page only.

## Security and recovery

Follow the [VPS instructions](vps.md) to enable MFA, the attachment scanner and backup jobs. Run `docker compose exec -T web python manage.py security_review` after enrollment. It reports configuration, pending migrations, membership enrollment, active owners and scanner availability. A failed requirement exits nonzero. Use `--report-only` during setup. Arrange an independent review before launch.
