"""Fail-closed Tally day-book conversion for simple NPR vouchers."""

import re
from datetime import datetime
from decimal import Decimal
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from .engine import amount, require
from .import_files import normalized
from .profiles import ledger_matches


def value(node, name):
    return (node.findtext(name) or "").strip()


def rupees(paisa):
    return f"{abs(paisa) // 100}.{abs(paisa) % 100:02d}"


def signed(text):
    require(re.fullmatch(r"-?\d+(?:\.\d{1,2})?", text), "Use plain signed NPR ledger amounts.")
    return amount(text.lstrip("-")) * (-1 if text.startswith("-") else 1)


def ad(raw):
    require(re.fullmatch("[0-9]{8}", raw), "Expected an AD date in YYYYMMDD.")
    return datetime.strptime(raw, "%Y%m%d").date().isoformat()


def convert_voucher(v, match, items, books):
    kind = {
        "sales": "sale",
        "purchase": "purchase",
        "journal": "journal",
        "payment": "payment",
        "receipt": "receipt",
        "contra": "funds",
    }.get((value(v, "VOUCHERTYPENAME") or v.get("VCHTYPE", "")).lower())
    require(kind, "Unsupported Tally voucher type. Export supported transactions separately.")
    require(
        all(
            value(v, k).lower() in ("", "no", "false", "0")
            for k in (
                "ISCANCELLED",
                "ISOPTIONAL",
                "ISDELETED",
                "ISPOSTDATED",
                "ISREVERSECHARGEAPPLICABLE",
            )
        ),
        "Cancelled, optional, postdated, deleted or reverse-charge voucher.",
    )
    require(
        value(v, "CURRENCYNAME").upper() in ("", "NPR", "रू"), "Only NPR vouchers are supported."
    )
    require(
        next(v.iter("COSTCENTREALLOCATIONS.LIST"), None) is None,
        "Use a separate cost centre reconciliation.",
    )
    ref = value(v, "VOUCHERNUMBER")
    require(ref, "Missing voucher number.")
    base = dict(
        id=ref,
        day=ad(value(v, "DATE")),
        kind=kind,
        vat="0",
        memo=value(v, "NARRATION") or "Tally " + ref,
    )
    require(
        not value(v, "BILLCREDITPERIOD") or value(v, "DUEDATE"),
        "Export explicit due dates for vouchers with credit terms.",
    )
    ledgers = [
        (e, value(e, "LEDGERNAME"), signed(value(e, "AMOUNT")))
        for e in v
        if e.tag in ("ALLLEDGERENTRIES.LIST", "LEDGERENTRIES.LIST")
    ]
    require(ledgers and all(name and a for _, name, a in ledgers), "Missing ledger or zero entry.")
    lines = [e for e in v if e.tag in ("ALLINVENTORYENTRIES.LIST", "INVENTORYENTRIES.LIST")]
    if kind not in ("sale", "purchase"):
        require(
            not lines and not sum(n for _, _, n in ledgers),
            "Unbalanced ledger or unexpected inventory.",
        )
    if kind in ("journal", "funds"):
        require(
            next(v.iter("BILLALLOCATIONS.LIST"), None) is None,
            "Bill allocations require a receipt or payment.",
        )
        total = sum(n for _, _, n in ledgers if n > 0)
        base.update(total=rupees(total))
        rows = []
        for _, name, n in ledgers:
            code = match(name)
            require(code, f"Map ledger {name} to an unambiguous Khata account.")
            if kind == "funds":
                require(len(ledgers) == 2 and code in books, "Use a simple cash or bank transfer.")
                base["cash" if n > 0 else "destination"] = code
                base["purpose"] = "Transfer"
            else:
                rows.append(
                    dict(
                        base,
                        account=code,
                        debit=rupees(n) if n < 0 else "",
                        credit=rupees(n) if n > 0 else "",
                    )
                )
        return rows or [base]

    party = value(v, "PARTYLEDGERNAME")
    parties = [(e, n) for e, name, n in ledgers if name == party]
    require(len(parties) == 1, "Use one party ledger with the exact contact name.")
    entry, n = parties[0]
    require((n < 0) == (kind in ("sale", "payment")), "Unexpected party debit or credit direction.")
    base.update(party=party, total=rupees(n))
    others = [(name, a) for e, name, a in ledgers if e is not entry]
    if kind in ("payment", "receipt"):
        require(
            len(others) == 1 and match(others[0][0]) in books,
            "Use a single mapped cash or bank account.",
        )
        base.update(cash=match(others[0][0]))
        rows = []
        for bill in entry.findall("BILLALLOCATIONS.LIST"):
            a = signed(value(bill, "AMOUNT"))
            require(
                normalized(value(bill, "BILLTYPE")) in ("agstref", "againstref", "againstreference")
                and a * n > 0,
                "Use explicit against-reference allocations.",
            )
            rows.append(dict(base, against=value(bill, "NAME"), amount=rupees(a)))
        require(rows, "Missing bill allocations.")
        return rows

    require(lines, "Export item invoice details, including quantity and rate.")
    for bill in entry.findall("BILLALLOCATIONS.LIST"):
        require(
            not value(bill, "BILLCREDITPERIOD") or value(v, "DUEDATE"),
            "Export an explicit due date for invoices with credit terms.",
        )
        require(
            normalized(value(bill, "BILLTYPE")) in ("newref", "newreference")
            and value(bill, "NAME") == ref
            and signed(value(bill, "AMOUNT")) == n
            and len(entry.findall("BILLALLOCATIONS.LIST")) == 1,
            "Use a single invoice reference matching the voucher number.",
        )
    tax = net = 0
    direction = 1 if kind == "sale" else -1
    for name, a in others:
        require(a * direction > 0, "Unsupported ledger direction.")
        label = normalized(name)
        if label in (
            "vat",
            "vat13%",
            "outputvat",
            "inputvat",
            "vatoutput",
            "vatinput",
            "2100",
            "1300",
        ):
            require(
                label
                in (
                    ("vat", "vat13%", "outputvat", "vatoutput", "2100")
                    if kind == "sale"
                    else ("vat", "vat13%", "inputvat", "vatinput", "1300")
                ),
                "Unexpected VAT ledger.",
            )
            tax += abs(a)
        else:
            require(
                label
                in (
                    ("sales", "salesaccount", "4000")
                    if kind == "sale"
                    else ("purchase", "purchases", "purchaseaccount", "5100", "1200")
                ),
                "Unsupported ledger adjustment. Check discounts, freight and taxes.",
            )
            net += abs(a)
    base.update(vat=rupees(tax), pricing="exclusive")
    if value(v, "DUEDATE"):
        base.update(due=ad(value(v, "DUEDATE")))
    rows = []
    inventory = 0
    for line in lines:
        name = value(line, "STOCKITEMNAME").casefold()
        choices = items.get(name, [])
        require(len(choices) == 1, f"Map the stock item {name} to a unique SKU or name.")
        item = choices[0]
        qty = value(line, "BILLEDQTY") or value(line, "ACTUALQTY")
        require(value(line, "ACTUALQTY") in ("", qty), "Free quantities require a separate review.")
        q = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(.*)", qty)
        rate = re.fullmatch(r"(\d+(?:\.\d+)?)(?:/(.+))?", value(line, "RATE"))
        require(
            q
            and rate
            and all(
                not unit or unit.casefold() == item.unit.casefold() for unit in (q[2], rate[2])
            ),
            "Check quantity, price and unit.",
        )
        require(
            value(line, "DISCOUNT") in ("", "0", "0%"),
            "Discounted XML lines require a mapped spreadsheet.",
        )
        batches = line.findall("BATCHALLOCATIONS.LIST")
        require(
            len(batches) <= 1 and item.tracking == "none",
            "Use the detailed template for batches or serials.",
        )
        batch = batches[0] if batches else line
        require(
            value(batch, "BATCHNAME").lower() in ("", "primary batch"),
            "Named batches require a detailed template.",
        )
        warehouse = value(batch, "GODOWNNAME") or "Main"
        if warehouse == "Main Location":
            warehouse = "Main"
        a = signed(value(line, "AMOUNT"))
        require(
            a * direction > 0 and Decimal(q[1]) * Decimal(rate[1]) * 100 == abs(a),
            "Inventory line differs from quantity × price.",
        )
        for allocation in line.findall("ACCOUNTINGALLOCATIONS.LIST"):
            require(
                len(line.findall("ACCOUNTINGALLOCATIONS.LIST")) == 1
                and signed(value(allocation, "AMOUNT")) == a
                and normalized(value(allocation, "LEDGERNAME"))
                in (
                    ("sales", "salesaccount", "4000")
                    if kind == "sale"
                    else ("purchase", "purchases", "purchaseaccount", "5100", "1200")
                ),
                "Check inventory ledger allocation.",
            )
        inventory += abs(a)
        rows.append(dict(base, warehouse=warehouse, sku=item.sku, qty=q[1], price=rate[1]))
    require(
        net in (0, inventory) and inventory + tax == abs(n),
        "Tally line totals or VAT do not reconcile.",
    )
    return rows


def vouchers(c, content):
    try:
        root = ElementTree.fromstring(content, forbid_dtd=True)
    except (ParseError, DefusedXmlException, LookupError):
        raise ValueError("Use well-formed Tally voucher XML without entities or DTDs.")
    require(
        next(root.iter("LEDGER"), None) is None and next(root.iter("STOCKITEM"), None) is None,
        "Export masters separately.",
    )
    match = ledger_matches(c)
    items = {}
    for p in c.product_set.all():
        for label in {p.name.casefold(), p.sku.casefold()}:
            items.setdefault(label, []).append(p)
    books = set(c.account_set.filter(book__in=("cash", "bank")).values_list("code", flat=True))
    result = []
    for i, v in enumerate(root.iter("VOUCHER"), 1):
        try:
            result.extend(convert_voucher(v, match, items, books))
        except ValueError as exc:
            raise ValueError(
                f"Tally voucher {i} · {value(v, 'VOUCHERNUMBER')[:80]} · {exc}"
            ) from exc
    require(result, "No Tally vouchers found.")
    return result
