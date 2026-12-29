# Khata ERP

**[Open the illustrated Khata ERP user manual (PDF)](docs/Khata-ERP-User-Manual.pdf)**
Follow 200 tasks with numbered screenshots and examples from a practice company. Use the clickable contents on page 2 or choose your role on page 219. For a migration rehearsal, start on page 40 with the [practice exports](docs/import-examples/README.md).

Khata is a Nepal-focused accounting and operations pilot. It uses Django 5.2, SQLite for local development and PostgreSQL for the VPS deployment. Start with the [delivery checklist](docs/roadmap.md), [VPS runbook](docs/vps.md) and [release audit](docs/release.md). Use sample data until the go-live checks are complete.

Use **Period review** for reconciliations, audit samples, balance confirmations, tax checks and independent sign-off. Follow the [month-end guide](docs/development-plan.md) for setup, review and recovery.

For large books, open **Dashboard → Quick ledger**. For department access, source balance comparisons, migration rehearsals and deployment checks see [Production readiness](docs/essentials.md).

Open **Review desk** to check vouchers and export Excel workpapers. Use **Settings → Manage access** for Auditor and Cashier roles. See the [role guide](docs/review-desk.md).

Try a [complete trading day](docs/trading-example/README.md) with expected balances and two CSV comparison files. Use [Contacts and ledger controls](docs/finance.md#contacts-ledgers-and-credit-exceptions) to correct names, approve an individual invoice and allocate payments.

In **Inventory → Items**, owners can use **Edit item** to update selling prices and details, or **Adjust stock** to post a warehouse count. See the [inventory guide](docs/trading.md#edit-an-item-and-count-stock) for tracked stock, history and locked fields.

Open **Billing** for POS, credit invoices, price lists, cheque processing, expiry and reorder reports. See the [billing, inventory, payroll and finance guide](docs/trading.md) and [historical import instructions](docs/migration.md#historical-vouchers).

Open **Control desk** for FIFO and packs, reservations, production jobs, purchasing requests, employee advances, leave, portal logins, branch comparisons and access controls. Read the [operator guide](docs/control-desk.md) before enabling unattended schedules, tax rules or staff access.

## Run locally

Use Python 3.12 in the repository root. On Linux or macOS run

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 127.0.0.1:3000
```

Open port 3000 in a local browser. Select **Create an account** to register an owner and the first company. Private development data lives in `books.sqlite3`. The default development server allows registration and should stay on loopback.

For a populated demo, stop that server and use the following commands in the same virtual environment.

```sh
KHATA_DEMO=1 python manage.py migrate
KHATA_DEMO=1 python manage.py seed_demo
KHATA_DEMO=1 python manage.py runserver 127.0.0.1:3000
```

Demo mode uses `demo.sqlite3`, automatically signs visitors into one shared sample account and saves changes. Never expose it publicly or enter confidential data. Repeating the seed command preserves the existing demo. Run each management command with the same mode as the target database.

## Accounting workflows

See the [product comparison and remaining work](docs/product-gap-map.md). The [migration guide](docs/migration.md) covers export profiles for Tally, BUSY, Marg, Swastik and Tigg, Tally XML conversion, opening checkpoints and reversals, and reviewed history jobs. Open **Finance desk → Opening balances → Migration center** and try the [practice migration](docs/import-examples/README.md). Upgrade through migration 0024, deploy matching static files and start the imports worker. For local use, run `python manage.py process_imports --watch` in a second terminal using the same environment as web.

Open [Financial review](docs/financial-review.md) for comparative statements, private schedules, cash scenarios, evidence requests and related-party reporting. The guide also covers paired branch advances, salary revisions, multiple deliveries and production checks.

Open **Books & tax** to select a day book, cash or bank book, ledger, register, stock card, VAT reconciliation, withholding, group balances, cost centres or ratios. See the [accounting review and test plan](docs/accounting-review.md) for comparisons, examples and limitations.

See the [period close and operating guide](docs/closing.md) for overdue interest, allowances, FX revaluation, branch eliminations, BS tax worksheets, goods matching, refinancing and optional email.

Use the [Finance desk guide](docs/finance.md) for opening balances, credit control, journal approval, payroll batches, settlements, schedules, reports and year-end closing. Tax records stay local. There is no online tax filing or invoice submission.

## Try a complete workflow

1. In **Contacts**, add a supplier and customer. In **Inventory**, add a stock item with a selling price. For services, disable inventory tracking.
2. Under **Purchases**, enter a supplier bill with an external reference and the quantity received. This creates a payable and updates moving average cost. Use **Payment** to settle it.
3. Under **Sales**, create a quotation and convert it to an invoice, or issue a sales invoice directly. For an immediate cash or bank transaction, use **New transaction → POS sale**. Open a posted document to inspect entries or print it.
4. On a credit invoice, select **Record receipt**. Enter full or partial amounts across open invoices. Allocations are gross amounts. Any TDS entered reduces the cash transfer. Clear bank lines manually using the statement date in **Banking**.
5. Use **Reports** to check balances, earnings, cash movements, aging and VAT/TDS movements. The dashboard compares whole calendar-month windows including the current partial month. Receivables is the ending balance. Reports default to the current Nepali fiscal year. Dates are entered in AD and vouchers also show BS.
6. In **Payroll & assets**, register employees, pay salaries, record assets, post monthly depreciation and set expense budgets. For duplicate month protection, use the employee's **Pay salary** action. Standalone salary vouchers are general disbursements.
7. In **Settings**, grant access by existing username, set the default VAT percentage, or close a reconciled period. A lock is permanent in this edition. Owners administer the company. Accountants post, reverse, and clear entries. Auditors review vouchers. Cashiers handle walk-in sales. Viewers see accounting amounts including salary expenses and can export reports. Employee records, identifying payroll notes and payslip attachments are restricted to owners. Company switching is in the sidebar.

## Bookkeeping conventions

- NPR is the base currency. Sales and purchase invoices accept NPR, USD, INR, EUR, GBP, AUD and CNY. Enter NPR per one unit of foreign currency. For a single foreign bill, enter the actual NPR transfer to recognize a settlement difference under other income or expenses. Allocations, tax and financial reports use NPR. Select VAT-inclusive or exclusive prices and enter discounts as absolute amounts per line in the same pricing basis. Money is stored as integer paisa. Quantity precision is 0.001. Line values and VAT round half up. The 13% starting rate is editable. Confirm applicability with a qualified accountant.
- The posting service writes all entries, movements, allocations and audit events in one transaction. Replaying the same request key and payload returns the original result. Entries use positive debit and negative credit. Custom journals cannot write to receivables, payables, inventory, VAT, TDS receivable or cost of goods sold.
- Posted vouchers are corrected using **Reverse**, with a reason and an open posting date. Reverse linked settlements and subsequent stock transactions first. Stock events use chronological order and prohibit negative inventory.
- Depreciation starts in the month following acquisition or opening cutover. Straight-line is the default. New assets can also use sum of digits. Each click posts one eligible installment. Residual value stays on the books. Fiscal budgets are set for the current BS year. Cash flow separates operating, investing, financing, imported balances and journals needing review. The 13-week forecast uses open bills, invoices and scheduled term loan payments. See [Finance desk → Loans](docs/finance.md#individual-term-loans) for fixed-rate schedules.
- Opening capital can be entered as a journal debiting bank or cash and crediting owner's capital. Enter opening quantities under **Operations → Warehouses → Count stock** and outstanding bills under **Operations → Advances → Opening balance**. Reconcile the offset in account 3300 against the opening journal before closing. Verify migrated totals with an accountant.

## Recover interrupted work

While editing a supported form, wait for **Draft saved** to confirm that the server has a copy. A draft never posts automatically. Sign back in with the same user, reopen the company and use **Drafts → Resume**. Check the items, amounts and dates before submitting. Use **Discard** to delete an unfinished draft. Closing a dialog keeps a saved draft.

The app saves the selected page, report filters and supported financial forms. It stores up to 25 encrypted drafts per company membership and an encrypted browser copy when local storage and Web Crypto are available. If a request was interrupted after it reached the server, the app checks its request ID and reports the existing posting. Reuse the draft or check the register before creating another transaction. The demo account is shared. Never put real data into it.

A shutdown before the save confirmation can lose the most recent keystrokes. Loan setup is recoverable. Passwords, authenticator setup, file uploads, bank match decisions, loan payment confirmations, approvals and irreversible settings changes must be entered again. Check the schedule or voucher register for an existing posting first. Avoid editing the same draft on two devices simultaneously. Draft recovery does not replace backups.

## Operations

- Open a posted invoice or bill for a credit or debit note. Choose one original line per note. The program applies the original tax and reduces the open balance first. Confirm the cash or bank refund for excess credit. Use **Attach evidence** for PDF or image files up to 2 MB.
- **Orders** supports sales and purchase orders. A different owner or accountant reviews submitted quantities and prices. Choose immediate billing or post a goods note first and match the invoice later. Partial quantities are supported. Enable the purchase approval policy to require approved orders for purchase bills.
- **Warehouses** tracks moving average cost by location. Transfer stock, enter opening counts and production runs, or record adjustments. Production transfers component value into finished stock.
- **Advances** applies customer deposits and supplier prepayments to matching open documents. **Bank matches** accepts uploaded or pasted CSV with signed amounts or separate debit and credit columns.
- **Projects** shows tagged income, expenses and budget remaining. **CRM** tracks opportunities and converts won leads into customers. **Registers** tracks cashier shifts and cash variances. Review historical cash refunds separately from the drawer count.
- **Reports → Companies** compares all companies you may access, before intercompany eliminations. **Period closes** displays trial balances saved at lock time. The lock checks unmatched statement rows, open shifts, trial balance and opening offset. Review bank entries and tax reconciliations separately.

## Import, reconciliation and backup

For a guided import, use **Finance desk → Opening balances → Import data** on a private installation. See [Moving a business to Khata](docs/migration.md). The older command below handles contacts and items only.

Run `python manage.py verify_books` for company IDs and journal, tax, stock and settlement checks. For CSV import, use UTF-8 with one of these headers in the listed order.

| Type | Header | Values |
| --- | --- | --- |
| party | `name,kind,pan,contact,address` | kind is customer or supplier |
| product | `name,sku,unit,price,stock,taxable,reorder` | stock accepts yes or no, taxable accepts yes, no or zero, reorder is a whole number |

```sh
python manage.py import_records 1 party contacts.csv --dry-run
python manage.py import_records 1 party contacts.csv
python manage.py verify_books
python manage.py backup_books
```

Replace 1 with the intended company ID. Imports run with the company's owner identity and roll back as a unit on error. Only trusted operators should have shell access.

Backups include all companies, user records and sessions for that database. Copy the integrity-checked snapshot from `backups/` to encrypted off-host storage. Protect the secret key separately. For a restore drill, use a separate directory with the same code revision, no running server, and no existing database. Copy the snapshot under the original database name, run `verify_books` and compare balances, counts and recent documents before any cutover. Preserve the current database before replacing anything.

## Validate changes

```sh
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test books.tests books.test_migration books.browser
python manage.py test books.benchmark
python -m books.concurrency
bash deploy/check-demo-recovery.sh
ruff check .
```

The recovery check creates disposable SQLite books, exports the audit archive, restores a fresh backup and compares all accounting records. The ERP checks workflow runs on pushes and pull requests. Once the workflow reaches the default branch it also supports manual runs and a weekly run on Mondays at 03:17 UTC. These checks use synthetic data and never deploy changes.

The browser suite also works with Chromium on PATH. It creates a temporary database and exercises desktop and mobile workflows. The concurrency check uses its own temporary database. The backend is in [books/engine.py](books/engine.py), browser code in [static](static), and the request boundary in [books/views.py](books/views.py).

## Developer

ERP developer: Sanjeev Rai
