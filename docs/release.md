# Release audit

**Use synthetic data in supervised staging. Commercial go-live is pending.** See [the full checklist](roadmap.md) for what is included and what remains.

The [operating guide](closing.md) covers migration 0017, new financial controls and optional mail delivery. A fresh Compose rehearsal applied all migrations through 0017 to PostgreSQL 17. Both health checks passed and the packaged image contained the worksheet script. Deployment checks retained the two opt-in HSTS warnings. The mail tests use an in-memory backend. Live SMTP credentials and customer recipients were not used. A Docker Compose rehearsal initialized PostgreSQL 17, posted a test expense, created a signed event export and dump, restored both in a separate project and verified the ledger and event records. The database readiness probe now verifies that the application role can execute a query. Production storage, the host scanner, off-site delivery and provider recovery still require live checks.

## Contact, ledger and settlement update

Back up the database, apply migrations through 0024 and deploy matching web, static and worker versions. Existing contacts and accounts start at revision 1. Reload any open forms after upgrading. Review [master data, credit and settlement controls](finance.md#contacts-ledgers-and-credit-exceptions) and repeat the [trading day exercise](trading-example/README.md) on a disposable company. Existing posted amounts are unchanged.

## Inventory update

Apply migration 0023 and deploy the matching web, static and worker code together. Existing items start at revision 1. The [inventory guide](trading.md#edit-an-item-and-count-stock) covers owner edits, warehouse counts and historical restrictions.

### Upgrade and recovery evidence

A rehearsal upgraded a synthetic company from 0022 to 0023 on SQLite and PostgreSQL 16.2. PostgreSQL used a fixture exported from the previous SQLite demo. The books reconciled before upgrade, after upgrade and after restoring a fresh backup into a separate database. Each restored company had 214 reconciled documents and 228 verified archived events. The PostgreSQL accounting exports matched byte for byte. The SQLite recovery check also compares full accounting exports and reconciliation results on each run.

### Checks to repeat on a staging copy

Use the [delivery checklist](roadmap.md) for the remaining work. Run the [automated checks](../README.md#validate-changes) before these acceptance checks. Keep production credentials and actual customer messages out of the rehearsal.

| Area | Automated coverage | Evidence to obtain before launch |
| --- | --- | --- |
| Item records and pricing | Owner edits, competing saves, SKU conflicts, VAT changes and preserved invoice lines | Scan replaced labels and compare invoiced prices against approved retail and customer price lists. |
| Warehouses and manufacturing | Counts, reservations, lot expiry, serial uniqueness, FIFO, average cost, direct and staged production, overhead and reversals | Count a sample at each location. Tie quantity and carrying value to stock cards and account 1200. |
| Purchases, sales and cashiers | Partial deliveries, returns, discounts, split tenders, register counts, duplicate prevention and recovery | Match supplier invoices, receipts and drawer totals to a signed day-end report. |
| General ledger, loans and banking | Balanced journals, approval separation, matching, cheque reversals, repayments, FX and period locks | Reconcile statements, loan schedules and accruals against independent records. |
| Tax, payroll and assets | VAT and TDS movements, salary batches, attendance, contributions, depreciation and disposals | Obtain accountant approval of Nepal-specific rates, statutory outputs, forms and fiscal closing entries. |
| Migration and closing | Opening controls, tracked imports, undo and corrected reimport, history replay, cross-period checks and sign-off | Prove zero differences against original exports for each supported source and version. |
| Access and continuity | Role boundaries, session recovery, concurrent writes, signed archives and isolated restore | Test the intended deployment, alert delivery, scanner, off-site backup, recovery targets and actual user permissions. |

## Financial review release

Migration 0022 adds private report layouts, workpaper history, salary revisions and the monthly leave option. Apply the migration and deploy matching web, static and imports releases together. Re-prepare outstanding period reports to include the new audit task check. Read the [workflow guide](financial-review.md) for controls, scope and limits.

A disposable PostgreSQL 17 Compose project ran migration 0021, then 0022. The web health check passed and the imports worker started. The rehearsal posted an expense, a branch advance and a repayment, reconciled both companies and checked the statement note in the eleven-sheet workbook. Deployment checks retained W005 and W021 pending confirmation of HTTPS across the domain.

All 214 demo documents reconciled after migration. Both comparative balance sheets balanced, monthly results agreed with the period profit and all twelve period checks passed. A separate in-memory rehearsal used the example opening, sale and receipt with each of the seven source profiles. Each matched the closing trial, controls and NPR 100 net income. These checks used synthetic records.

## Essential upgrades

See [production readiness](essentials.md) for operating instructions. This earlier release used migration 0021. The current release requires 0024. Deploy matching static assets and backend code. Replace the installed backup service and install the recovery service and timer from this release.

The synthetic migration exercise used a sale, receipt and product heading from each of seven supported profiles. Each rehearsal rolled back. Separate replay matched eight closing ledger balances and thirteen VAT, TDS and payroll totals. An additional case with salary and capped contribution tests checked nonzero deductions. An intentionally balanced trial with two incorrect accounts produced two differences.

A PostgreSQL 17 rehearsal backed up an expense and two events to a local encrypted restic 0.18 repository. A separate Compose project restored both files, reconciled the ledger and verified the signed events. Missing snapshots and incomplete backups were rejected. The strict backup service setting rejected local-only storage. The security report identified the deliberately unenrolled staging user and absent scanner. This exercise did not test a live remote repository, host timer execution or external disaster recovery.

## Period review release

Migrations 0020 and 0021 add approval stages, period records, balance confirmations and retained branch worksheets. Read the [month-end guide](development-plan.md) before choosing the sample and approval policy. Upgrade both services together. Review does not change the posting lock.

An isolated Compose project upgraded PostgreSQL 17 from migration 0019 through 0021, started web and imports, recorded an independently reviewed expense and generated a balanced nine-sheet workbook. The sample and voucher IDs matched. A second project restored the database dump, reconciled the document and verified all six archived events. The deployment check raised W005 and W021. Enable HSTS for subdomains and preload only after reviewing the domain's HTTPS coverage.

The demo company's twelve period checks returned zero differences. A synthetic BS 2080/81 fiscal year closed into retained earnings. Additional arithmetic checks covered 880 depreciation schedules through 1,200 months and 480 consecutive salary months in each calendar. The drawer test reloaded a saved transfer and verified the register balance after posting. The final image includes the checkpoint correction.

## Review and retail release

Migration 0019 adds voucher reviews, review history and journal templates. Deploy matching static files. Existing permissions and posting policies remain in effect. [Role setup and limits](review-desk.md) cover the new controls.

## Migration center release

Migration 0018 adds queued history imports and encrypted opening checkpoints. On a fresh PostgreSQL 17 Compose project, web and the imports worker processed the practice files. All eight closing balances matched the source, eight units of stock remained at NPR 400, and the verifier reconciled all five documents. Deployment checks reported the two opt-in HSTS warnings. The [migration guide](migration.md) lists supported file layouts and exclusions. Synthetic tests cover XML conversion, workbook replay, balanced and mismatched closing reports, recovery from an interrupted transaction, retries, reviewer revocation, reimport after opening reversal and cross-batch settlements. Browser checks exercise resuming an opening, posting, comparing, reversing and inspecting converted history. Verify representative real customer exports with an accountant before a production cutover.

## What was exercised

Read the [operating guide](trading.md) for the new billing workspace and its limits. The test suite covers offline reconnection in an already open tab, browser print content, logo isolation, partial receipts on replay, stock traceability, payroll contributions and a full loan payoff. Printer hardware and native vendor databases require separate validation.

The latest [capability review](product-gap-map.md) includes the migration and grouped bank reconciliation release. The table also retains earlier operational checks. Re-run those checks against the target installation before launch.

| Check | Observed evidence |
| --- | --- |
| Functional tests | 158 tests per database engine on SQLite and PostgreSQL, including 15 Chromium workflows and benchmarks for 10,000 vouchers, 5,000 contacts and a 100,000-journal annual review. See the [accounting review](accounting-review.md). |
| Annual review | A 365-day synthetic population with 100,000 journals and 200,000 entries produced a 40-voucher sample and zero differences. The review took 2.04 seconds on SQLite and 4.73 seconds on PostgreSQL in the final local suite. Timings exclude loading and browser rendering. |
| Quick ledger | On the same 100,000 journals, the account summary and first 75 entries took 0.59 seconds on SQLite and 0.49 seconds on PostgreSQL. Combined JSON was 3,829 bytes. These local measurements exclude browser startup and network time. |
| Comparison and search | On the same dataset, two-period statements and the first matching voucher page together took 0.46 seconds on SQLite and 0.65 seconds on PostgreSQL. These local measurements exclude rendering and network time. |
| Voucher review | Tested independent verification, stale decisions, changed evidence, reversal handling, protected exports and optional period controls. A PostgreSQL 17 Compose rehearsal upgraded through migration 0019, started web and imports, and exported a balanced six-sheet workbook. |
| Retail | Tested restricted cashier access, split payments, held sales, delayed receipts, register differences and price controls. |
| Term loans | Exercised fixed-payment and equal-principal schedules, date rounding, zero rates, controlled ledgers, concurrent settlement, reversals, isolation and projected cash flow. The browser also verifies that bank match confirmations are excluded from saved drafts. |
| Migration and treasury | Tested conversion of synthetic Excel and Tally contact XML, preview, approval, rollback, retry, opening offsets, asset disposal, tax carry-forward, grouped matching, finance reports and mobile cutover. Real vendor exports need separate verification. |
| Account books | Tested account isolation, running balances spanning pages, multiple banks, clearance by date, inclusive tax and notes, rate dates, fractional delivery rounding, write-offs and withholding recovery. The demo day book balanced and the VAT reconciliation difference was zero. |
| Accounting | Verified profit and loss transfers, subsequent fiscal years, stale close rejection, manual journal review, month-end schedules, customer limits, VAT and TDS settlement, delayed clearance, batch payroll rollback and split fulfillment. |
| Frontend | Tested opening journal validation, SKU entry, salary selection, treasury, schedules, credit limits, statements and reconciliation. Checked a 390 px mobile viewport for horizontal page overflow and compressed tabs. |
| Abrupt interruption | The test killed an isolated Chromium process after a confirmed server save. A new browser with empty storage signed back in and resumed the same page and expense. |
| Lost response | The server committed the expense and the browser received a network failure. Reload confirmed the existing voucher and exactly one database posting. |
| Concurrent writes | Four independent workers tested unique numbering, competing settlement, retries with a shared key, credit limits, POS payment references, schedule posting, competing provisions, opposite-direction branch transfers and simultaneous full repayment attempts on both database engines. |
| Reconciliation | The upgraded demo reconciled 214 documents. A separate PostgreSQL backup with a sample voucher was restored and reconciled. |
| Privacy and access | Tested viewer restrictions, membership boundaries, evidence downloads, MFA replay rejection, throttling, approval separation, draft isolation and discard. |
| VPS tooling | A non-root Gunicorn service and PostgreSQL started under Docker Compose. Verified the database health route and static files. Caddy accepted the configuration, and the local backup script produced an archive. |
| Dependency checks | The directly pinned Python runtime packages had no known advisories in the audit response at the time of testing. The scan excludes transitive packages, vendored assets, images and application logic. Repeat before release. |

## Earlier efficiency observations

The following measurements predate the Finance desk. The current release adds schedule and review records to the workspace response. Repeat these measurements before sizing a production server.

In an earlier build with 214 sample documents, an unchanged state refresh dropped from 187,937 bytes to 16,107 bytes. The median of six local Django test-client requests dropped from 109.1 ms to 16.9 ms. A full first request still returned 176,665 bytes. These observations exclude network delay, browser rendering and production load.

In a short idle sample, the Gunicorn processes used about 150 MiB of summed RSS and the PostgreSQL processes about 74 MiB. Shared pages can appear multiple times. Each service used one CPU tick during its three-second interval. These are startup/idle observations on an empty deployment. They are insufficient for sizing a live customer workload.

The Compose configuration specifies 512 MiB each for web and PostgreSQL and 384 MiB for the import worker. This cloud Docker daemon reported the requested limit in container configuration, but its shared cgroup exposed the machine-wide limit. Verify enforcement on the target VPS. Run peak-load tests, especially on first login, posting, reporting, uploads and backups. Quick ledger fetches bounded pages. The full posting workspace loads the complete company history in batches of 250 vouchers and retains it in memory. Audit activity loads 100 rows at a time. Company row locks serialize posting within each company.

## Release risks and boundaries

- **Statutory compliance.** The 13% example VAT rate is configurable. Users supply TDS amounts or a rate and applicable base. Payroll contributions use supplied rates. Statutory salary tax and eligibility require manual review. A printed voucher has no implied tax authority approval. No external tax service was contacted.
- **Financial controls.** The period snapshot captures balanced ledger totals. Fiscal closing transfers unclosed nominal balances to retained earnings. Accountant validation, statutory appropriations and matching of trade invoices across companies remain open. Owners can change the purchase-order and manual journal policies. The application audit trail can be changed by a database administrator.
- **Privacy.** Unrestricted company members can see financial entries, including salary expense amounts. Owners have access to individual employee data. Use a dedicated, private instance and train users to avoid personal data in unrestricted memos. MFA enrollment is optional by default and can be required on the server. Untrusted attachments require malware scanning before use.
- **Recovery.** Wait for the save confirmation. Encryption protects stored drafts, not compromised devices or authenticated sessions. A private key backup is essential. Unsaved keystrokes, simultaneous edits in multiple tabs, physical disk failure and a disaster recovery event have different recovery guarantees.
- **Operations.** No live domain, production TLS certificate, off-site repository, alerting service or VPS was configured. The systemd schedule parsed, but this cloud environment lacks a system Docker service for exercising the timer. Test it on the actual host. HSTS subdomain and preload warnings remain intentional until the deployment domain is reviewed.
- **Scope.** This is an application-level review and local verification. Independent penetration testing, legal and accounting review, recovery drills at customer scale and enterprise acceptance are outstanding. External tax submission is outside this release.
