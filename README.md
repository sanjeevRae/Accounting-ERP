# Khata ERP

Khata is a working development edition of Accounting-ERP for small businesses in Nepal. It uses Django 5.2, SQLite, and a responsive browser interface. The accounting code is original. See [the release checklist](docs/release.md) before using real financial data.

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

## Try a complete workflow

1. In **Contacts**, add a supplier and customer. In **Inventory**, add a stock item with a selling price. For services, disable inventory tracking.
2. Under **Purchases**, enter a supplier bill with an external reference and the quantity received. This creates a payable and updates moving average cost. Use **Payment** to settle it.
3. Under **Sales**, create a quotation and convert it to an invoice, or issue a sales invoice directly. For an immediate cash or bank transaction, use **New transaction → POS sale**. Open a posted document to inspect entries or print it.
4. On a credit invoice, select **Record receipt**. Enter full or partial amounts across open invoices. Allocations are gross amounts. Any TDS entered reduces the cash transfer. Clear bank lines manually using the statement date in **Banking**.
5. Use **Reports** to check balances, earnings, cash movements, aging and VAT/TDS movements. The dashboard compares whole calendar-month windows including the current partial month. Receivables is the ending balance. Reports default to the current Nepali fiscal year. Dates are entered in AD and vouchers also show BS.
6. In **Payroll & assets**, register employees, pay salaries, record assets, post monthly depreciation and set expense budgets. For duplicate month protection, use the employee's **Pay salary** action. Standalone salary vouchers are general disbursements.
7. In **Settings**, grant access by existing username, set the default VAT percentage, or close a reconciled period. A lock is permanent in this edition. Owners administer the company. Accountants post, reverse, and clear entries. Viewers can see financial and payroll data and export reports. Company switching is in the sidebar.

## Bookkeeping conventions

- One currency, NPR. Enter prices before VAT and discounts as absolute amounts per line. Money is stored as integer paisa. Quantity precision is 0.001. Line values and VAT round half up. The 13% starting rate is editable. Confirm applicability with a qualified accountant.
- The posting service writes all entries, movements, allocations and audit events in one transaction. Replaying the same request key and payload returns the original result. Entries use positive debit and negative credit. Custom journals cannot write to receivables, payables, inventory, VAT, TDS receivable or cost of goods sold.
- Posted vouchers are corrected using **Reverse**, with a reason and an open posting date. Reverse linked settlements and subsequent stock transactions first. Stock events use chronological order and prohibit negative inventory.
- Depreciation is straight-line from the month following acquisition. Each click posts one eligible installment. Residual value stays on the books. Fiscal budgets are set for the current BS year. Cash flow is a cash and bank movement summary.
- Opening capital can be entered as a journal debiting bank or cash and crediting owner's capital. Opening stock and outstanding invoices require separate migration planning.

## Import, reconciliation and backup

Run `python manage.py verify_books` for company IDs and journal, tax, stock and settlement checks. For CSV import, use UTF-8 with one of these headers in the listed order.

| Type | Header | Values |
| --- | --- | --- |
| party | `name,kind,pan,contact,address` | kind is customer or supplier |
| product | `name,sku,unit,price,stock,taxable,reorder` | stock and taxable are yes or no, reorder is a whole number |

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
python manage.py test books.tests books.browser
python -m books.concurrency
ruff check .
```

The browser suite also works with Chromium on PATH. It creates a temporary database and exercises desktop and mobile workflows. The concurrency check uses its own temporary database. The backend is in [books/engine.py](books/engine.py), browser code in [static](static), and the request boundary in [books/views.py](books/views.py).

## Developer

ERP developer: Sanjeev Rai
