"""Reviewable mappings for tabular exports. Never infer tax treatment or prices."""

from collections import defaultdict

from .import_files import normalized

TALLY = dict(
    kind=["Parent", "Parent group"],
    name=["Name of ledger", "Stock item name"],
    sku=["Part number"],
    warehouse=["Godown name"],
    code=["Name of ledger"],
    qty=["Closing quantity"],
    reference=["Bill reference"],
    amount=["Pending balance"],
)
PROFILES = {
    "Tally 7.2": TALLY,
    "Tally ERP 9": TALLY,
    "TallyPrime": TALLY,
    "BUSY": dict(
        name=["Account name", "Item description"],
        kind=["Account group", "Acc group"],
        code=["Acc name", "Acc code"],
        sku=["Item alias", "Item master code"],
        qty=["Closing stock qty"],
        warehouse=["Material centre", "Material center"],
        reference=["Vch no"],
        amount=["Pending amt"],
        price=["Sales price"],
    ),
    "Marg ERP 9": dict(
        name=["Ledger", "Product description"],
        kind=["Ledger group"],
        sku=["Product ID", "Item ID"],
        code=["Ledger ID"],
        price=["Sale rate per unit"],
        qty=["Balance qty"],
        reference=["Bill number"],
        amount=["Balance amt"],
        contact=["Phone no"],
    ),
    "Swastik": dict(
        name=["Ledger description", "Product description"],
        kind=["Ledger group", "Account group"],
        sku=["Product short name", "Product short code"],
        code=["Ledger short name", "Ledger description"],
        warehouse=["Godown description"],
        pan=["PAN VAT no"],
        reference=["Voucher number"],
        qty=["Bal qty"],
        value=["Bal amount"],
        amount=["Due amount"],
    ),
    "Tigg": dict(
        name=["Contact name", "Item / service name"],
        kind=["Contact type"],
        sku=["Item SKU", "Item / service code"],
        code=["Chart of account", "Account title"],
        contact=["Contact number"],
        pan=["PAN VAT number"],
        price=["Selling rate"],
        warehouse=["Warehouse name"],
        reference=["Invoice number"],
        amount=["Amount due"],
        qty=["Available quantity"],
    ),
}
LEDGERS = {
    "1000": ["cash", "cash in hand"],
    "1100": ["sundry debtors", "trade debtors", "debtors", "trade receivables"],
    "1200": ["stock in hand", "closing stock"],
    "1300": ["vat input", "input vat credit"],
    "1400": ["advance to suppliers"],
    "1500": ["fixed assets at cost"],
    "2000": ["sundry creditors", "creditors", "trade payables", "trade creditors"],
    "2100": ["vat output"],
    "2200": ["tds payable"],
    "2400": ["advance from customers"],
    "3000": ["capital account", "owner capital"],
    "3100": ["profit and loss account"],
    "4000": ["sales account"],
    "5300": ["rent expense"],
}


def ledger_matches(company, opening=False):
    options = defaultdict(set)
    codes = set()
    for account in company.account_set.all():
        if opening and (account.kind in ("Income", "Expense") or account.code == "3300"):
            continue
        codes.add(account.code)
        for name in [account.name, *LEDGERS.get(account.code, [])]:
            options[normalized(name)].add(account.code)

    def match(raw):
        if raw in codes:
            return raw
        if raw.isdigit():
            return ""
        values = options.get(normalized(raw), set())
        return next(iter(values)) if len(values) == 1 else ""

    return match
