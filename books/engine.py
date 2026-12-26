"""Posting service. All amounts persisted as integer paisa; quantities as milliunits."""

import hashlib
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from uuid import UUID

import nepali_datetime as bs
from django.db import transaction
from django.db.models import Max, Q, Sum
from django.utils.timezone import localdate

from .models import (
    Account,
    Allocation,
    Budget,
    Company,
    Document,
    Employee,
    Entry,
    Event,
    Membership,
    Party,
    Product,
    Project,
    Shift,
    Warehouse,
)

CHART = {
    "Asset": {
        "1000": "Cash on hand",
        "1010": "Bank",
        "1100": "Accounts receivable",
        "1200": "Inventory",
        "1300": "Input VAT",
        "1310": "TDS receivable",
        "1400": "Supplier advances",
        "1500": "Fixed assets",
        "1510": "Accumulated depreciation",
    },
    "Liability": {
        "2000": "Accounts payable",
        "2100": "Output VAT",
        "2200": "TDS payable",
        "2300": "Loans payable",
        "2400": "Customer advances",
    },
    "Equity": {
        "3000": "Owner’s capital",
        "3100": "Retained earnings",
        "3200": "Drawings",
        "3300": "Opening balance offset",
    },
    "Income": {"4000": "Sales revenue", "4100": "Other income", "4200": "Asset disposal gains"},
    "Expense": {
        "5000": "Cost of goods sold",
        "5100": "Purchases & services",
        "5200": "Salaries",
        "5300": "Rent",
        "5400": "Utilities",
        "5500": "Office expenses",
        "5600": "Transport",
        "5700": "Depreciation",
        "5900": "Other expenses",
        "5800": "Inventory adjustments",
        "5901": "Asset disposal losses",
    },
}
CONTROL = {
    "BRREC",
    "BRPAY",
    "GRNI",
    "SHIPPED",
    "INTREC",
    "INTINC",
    "BADDEBT",
    "ALLOW",
    "FXAR",
    "FXAP",
    "FXPL",
    "RND",
    "WIP",
    "STAFF",
    "1400",
    "2400",
    "1500",
    "1510",
    "5700",
    "5800",
    "5901",
    "4200",
    "1100",
    "1200",
    "1300",
    "1310",
    "2000",
    "2100",
    "5000",
}
PREFIX = dict(
    goods_in="GRN",
    goods_out="DC",
    accrual="ADJ",
    interest_receipt="INT",
    staff_advance="EMP",
    wip_start="WIP",
    wip_finish="FG",
    scrap="SCR",
    loan="LN",
    loan_payment="LPM",
    writeoff="WO",
    year_end="YE",
    tax_payment="TAX",
    funds="FT",
    advance="ADV",
    apply="SET",
    credit="CN",
    debit="DN",
    transfer="TR",
    count="SC",
    produce="MO",
    disposal="DIS",
    opening="OB",
    sale="INV",
    purchase="BILL",
    receipt="REC",
    payment="PAY",
    expense="EXP",
    journal="JV",
    reversal="REV",
    quote="QT",
    pos="POS",
    payroll="SAL",
    asset="FA",
    depreciation="DEP",
)
LIMIT = 10**13


def require(ok, message):
    if not ok:
        raise ValueError(message)


def field(data, name, limit, required=True):
    v = data.get(name, "")
    require(
        isinstance(v, str) and len(v.strip()) <= limit and (not required or v.strip()),
        f"Check {name} (maximum {limit} characters).",
    )
    return v.strip()


def amount(v, scale=100):
    try:
        x = Decimal(str(v or 0))
        require(
            x.is_finite()
            and 0 <= x <= LIMIT / scale
            and len(x.as_tuple().digits) < 22
            and x.as_tuple().exponent >= -10,
            "Enter a valid positive amount within range.",
        )
        value = x * scale
        require(value == int(value), f"Use up to {len(str(scale)) - 1} decimal places.")
        return int(value)
    except InvalidOperation:
        raise ValueError("Invalid number.")


def rounded(top, bottom):
    return (top + bottom // 2) // bottom


def pan(data):
    value = field(data, "pan", 9, False)
    require(not value or re.fullmatch("[0-9]{9}", value), "PAN must have nine digits.")
    return value


def read_day(v):
    try:
        d = date.fromisoformat(v)
        bs.date.from_datetime_date(d)
        return d
    except (ValueError, TypeError, OverflowError, IndexError):
        raise ValueError("Enter a supported calendar date.")


def fetch(model, company, pk):
    require(str(pk).isdigit() and len(str(pk)) < 16, "Choose a valid record.")
    item = model.objects.filter(company=company, pk=pk).first()
    require(item is not None, "Record unavailable in this company.")
    return item


def company_values(data):
    vat = amount(data.get("vat", "13"))
    require(vat <= 10000, "VAT must be between 0 and 100%.")
    return dict(
        name=field(data, "name", 120),
        pan=pan(data),
        address=field(data, "address", 180, False),
        vat=vat,
    )


@transaction.atomic
def create_company(user, data):
    c = Company.objects.create(**company_values(data))
    Warehouse.objects.create(company=c, name="Main")
    Membership.objects.create(company=c, user=user, role="Owner")
    Account.objects.bulk_create(
        [
            Account(
                company=c,
                code=k,
                name=v,
                kind=kind,
                book={"1000": "cash", "1010": "bank"}.get(k, ""),
            )
            for kind, accounts in CHART.items()
            for k, v in accounts.items()
        ]
    )
    Event.objects.create(company=c, user=user, message="Created company " + c.name)
    return c


def vat_rate(c, day, data):
    rate = (
        c.vatrate_set.filter(effective__lte=day)
        .order_by("-effective")
        .values_list("rate", flat=True)
        .first()
    )
    if rate is None:
        rate = c.vat
    require(
        data.get("expected_vat", rate) == rate,
        "The company VAT rate changed. Reload and review the transaction.",
    )
    return rate


def withholding(data, maximum, info):
    manual = amount(data.get("tds"))
    if data.get("tds_rate") in (None, ""):
        require(data.get("tds_base") in (None, ""), "Choose a withholding rate for this base.")
        return manual
    percent = amount(data["tds_rate"])
    require(
        not manual and 0 < percent <= 10000, "Enter either a TDS amount or a percentage up to 100%."
    )
    base = amount(data["tds_base"]) if data.get("tds_base") not in (None, "") else maximum
    require(0 < base <= maximum, "Withholding base exceeds the eligible amount.")
    info.update(tds_rate=percent, tds_base=base)
    return rounded(base * percent, 10000)


def remaining(doc):
    paid = (
        doc.settlements.filter(payment__reversal__isnull=True).aggregate(total=Sum("amount"))[
            "total"
        ]
        or 0
    )
    return doc.total - paid


def stock(product, day, warehouse=None):
    movements = product.movement_set.all()
    if warehouse is not None:
        movements = movements.filter(warehouse=warehouse)
    summary = movements.aggregate(q=Sum("quantity"), v=Sum("value"), last=Max("document__day"))
    require(
        not summary["last"] or summary["last"] <= day,
        f"{product.sku} has later stock activity. Use a later date.",
    )
    return summary["q"] or 0, summary["v"] or 0


def lines(data):
    rows = data.get("lines")
    require(
        isinstance(rows, list)
        and 1 <= len(rows) <= 100
        and all(isinstance(row, dict) for row in rows),
        "Enter between 1 and 100 lines.",
    )
    return rows


def journal_lines(c, data):
    allowed = (
        set(c.account_set.exclude(code__startswith="LN").values_list("code", flat=True)) - CONTROL
    )
    entries = []
    for row in lines(data):
        code = row.get("account")
        require(code in allowed, "Use dedicated vouchers for control accounts.")
        dr = amount(row.get("debit"))
        cr = amount(row.get("credit"))
        require(bool(dr) != bool(cr), "Each line needs either a debit or a credit.")
        entries.append((code, dr - cr))
    require(len(set(k for k, v in entries)) >= 2, "Choose at least two accounts.")
    require(sum(v for k, v in entries) == 0, "Debits and credits must balance.")
    total = sum(v for k, v in entries if v > 0)
    require(0 < total <= LIMIT, "Document total out of range.")
    return entries, total


def project_share(c, data):
    other = data.get("second_project")
    share = amount(data.get("second_percent"))
    if not share and other in ("0", None, ""):
        return {}
    project = fetch(Project, c, data.get("project"))
    second = fetch(Project, c, other)
    require(
        project.pk != second.pk and 0 < share < 10000,
        "Choose two distinct projects and a second share between 0 and 100%.",
    )
    return {"second_project": second.pk, "second_percent": str(Decimal(share) / 100)}


def post(
    c,
    user,
    kind,
    data,
    *,
    order=None,
    closing=None,
    schedule=None,
    approved=False,
    counter=False,
    valuation=None,
    delivery=False,
    note=None,
    commission=None,
    branch=None,
):
    from .inventory import (
        apply_reservation,
        issue_cost,
        landed_cost,
        record_job,
        stock_terms,
        work_in_progress,
    )
    from .trading import discounted_rows, tender, tracked_movements

    require(kind in PREFIX, "Unknown voucher.")
    day = read_day(data.get("day"))
    require(day <= localdate(), "Posting date cannot be in the future.")
    require(not c.lock or day > c.lock, "That period is locked.")
    accounts = {a.code: a for a in c.account_set.all()}
    cash = data.get("cash", "1010")
    require(cash in accounts and accounts[cash].book in ("bank", "cash"), "Select cash or bank.")
    memo = field(data, "memo", 350, False)
    party = due = original = source = None
    moves = []
    entries = []
    allocations = []
    info = {"branch": branch} if branch else {}
    warehouse = field(data, "warehouse", 60, False) or "Main"
    require(c.warehouse_set.filter(name=warehouse).exists(), "Unknown warehouse.")
    if data.get("project"):
        info["project"] = fetch(Project, c, data["project"]).pk
    if kind in ("expense", "journal"):
        info.update(project_share(c, data))
    if order:
        info["order"] = order.pk
    if kind == "purchase":
        require(order or not c.require_po, "An approved purchase order is required.")
    if kind == "pos":
        shift = Shift.objects.filter(company=c, cashier=user, ended=None).first()
        if counter:
            require(
                shift and str(shift.pk) == str(data.get("counter_shift")),
                "Open the current register and review the sale.",
            )
            require(
                not any(data.get(k) for k in ("party", "reservation", "project", "source"))
                and data.get("currency", "NPR") == "NPR"
                and data.get("pricing", "exclusive") == "exclusive"
                and not amount(data.get("bill_discount"))
                and not amount(data.get("round_step")),
                "Use standard walk-in prices.",
            )
            info["counter"] = True
        if "queued_shift" in data:
            require(
                (shift.pk if shift else 0) == data["queued_shift"],
                "Register changed. Review this offline bill.",
            )
            require(day == localdate(), "Review yesterday’s offline bill before posting.")
        if shift:
            require(day == localdate(), "Register sales must use today’s date.")
            info["shift"] = shift.pk
    if kind in ("sale", "purchase", "pos", "quote", "transfer", "count", "produce", "opening"):
        info["warehouse"] = warehouse
    tax = 0
    if kind in ("sale", "purchase", "receipt", "payment", "quote") or (
        kind == "pos" and data.get("party")
    ):
        party = fetch(Party, c, data.get("party"))
        require(
            party.kind == ("supplier" if kind in ("purchase", "payment") else "customer"),
            "Incorrect party type.",
        )
    from .adjustments import adjustments, extra_voucher
    from .enterprise import advance, apply_tax

    if kind == "accrual":
        from .valuation import entries_for

        require(valuation and memo, "Review the adjustment first.")
        entries, total = entries_for(c, accounts, valuation)
        info.update(valuation)
    elif kind == "interest_receipt":
        party = fetch(Party, c, data.get("party"))
        total = amount(data.get("amount"))
        require(
            memo and party.kind == "customer" and "INTREC" in accounts,
            "Choose a customer and enter an accrued interest receipt.",
        )
        from .valuation import collectible

        require(
            0 < total <= collectible(c, party, day),
            "Receipt exceeds accrued interest for this customer.",
        )
        entries = [(cash, total), ("INTREC", -total)]
    elif kind == "staff_advance":
        total, entries, details = advance(c, accounts, data, cash, day)
        info.update(details)
    elif kind in ("wip_start", "wip_finish"):
        require(
            kind == "wip_finish" or (memo and len(memo) <= 120),
            "Enter a job name up to 120 characters.",
        )
        total, moves, entries, details = work_in_progress(c, data, day, kind, warehouse, accounts)
        info.update(details)
    elif kind == "scrap":
        from .adjustments import issue

        q = amount(data.get("qty"), 1000)
        p, total = issue(c, data.get("product"), q, day, warehouse)
        reason = field(data, "reason", 12)
        require(
            reason in ("Damaged", "Expired", "Scrap") and memo, "Select reason and enter a note."
        )
        info.update(warehouse=warehouse, reason=reason)
        entries = [("5800", total), ("1200", -total)]
        moves = [(p, -q, -total)]
    elif kind == "writeoff":
        bill = fetch(Document, c, data.get("invoice"))
        require(
            bill.kind in ("sale", "purchase") and not hasattr(bill, "reversal") and bill.day <= day,
            "Select an open invoice or bill.",
        )
        total = amount(data.get("amount"))
        require(
            memo and 0 < total <= remaining(bill),
            "Enter a reason and an amount within the open balance.",
        )
        party = bill.party
        code = field(data, "account", 12)
        customer = bill.kind == "sale"
        require(
            code in accounts
            and code not in CONTROL
            and accounts[code].kind == ("Expense" if customer else "Income"),
            "Check the adjustment account.",
        )
        entries = (
            [(code, total), ("1100", -total)] if customer else [("2000", total), (code, -total)]
        )
        allocations = [(bill, total)]
        if bill.data.get("project"):
            info.update(project=bill.data["project"])
    elif kind == "year_end":
        require(closing, "Review the fiscal closing first.")
        entries = closing
        total = sum(v for k, v in entries if v > 0)
    elif kind in ("loan", "loan_payment"):
        from .loans import borrow, repay

        require(memo, "Enter a loan description.")
        handler = borrow if kind == "loan" else repay
        entries, total, details = handler(c, accounts, data, day, cash)
        info.update(details)
    elif kind in ("funds", "tax_payment"):
        from .finance import funds_entries

        entries, total, details = funds_entries(c, kind, data, day, cash)
        info.update(details)
        if data.get("drawer"):
            target = fetch(Shift, c, data["drawer"])
            require(
                kind == "funds"
                and day == localdate()
                and not target.ended
                and (
                    target.cashier_id == user.pk
                    or c.membership_set.filter(role="Owner", user=user).exists()
                ),
                "Choose an open register you manage.",
            )
            require(
                details["purpose"] == "Transfer"
                and {accounts[k].book for k, v in entries} == {"cash", "bank"}
                and memo,
                "Use a cash to bank transfer or the reverse.",
            )
            info["shift"] = target.pk
            info["drawer_cashier"] = target.cashier.username
    elif kind in adjustments:
        extra = extra_voucher(c, kind, data, day, warehouse, cash)
        party, total, tax, entries, moves, allocations, due = (
            extra.party,
            extra.total,
            extra.tax,
            extra.entries,
            extra.moves,
            extra.allocations,
            extra.due,
        )
        info.update(extra.info)
        memo = extra.memo or memo
        if kind == "credit" and info.get("refund") and accounts[cash].book == "cash":
            register = c.shift_set.filter(cashier=user, ended=None).first()
            if register:
                require(day == localdate(), "Register refunds must use today's date.")
                info["shift"] = register.pk
    elif kind in ("sale", "purchase", "quote", "pos"):
        percentage = vat_rate(c, day, data)
        pricing = data.get("pricing", "exclusive")
        require(pricing in ("exclusive", "inclusive"), "Choose a VAT pricing method.")
        purchase = kind == "purchase"
        if kind != "pos":
            due = read_day(data.get("due") or str(day))
            require(due >= day, "Due date precedes document date.")
        if kind == "sale" and data.get("source"):
            source = fetch(Document, c, data["source"])
            require(
                source.kind == "quote"
                and source.party == party
                and not hasattr(source, "conversion")
                and source.day <= day,
                "Select an available quotation for this customer.",
            )
        if purchase and not delivery:
            ref = field(data, "reference", 60)
            require(
                not c.document_set.filter(
                    kind="purchase", party=party, data__reference__iexact=ref, reversal__isnull=True
                ).exists(),
                "Supplier bill reference already posted.",
            )
            info["reference"] = ref
        currency = data.get("currency", "NPR")
        require(
            currency in ("NPR", "USD", "INR", "EUR", "GBP", "AUD", "CNY"),
            "Unsupported invoice currency.",
        )
        rate = 1000000 if currency == "NPR" else amount(data.get("rate"), 1000000)
        require(rate > 0, "Enter a positive exchange rate in NPR.")
        info.update(currency=currency, rate=rate, foreign_net=0)
        info.update(lines=[], vat=percentage, pricing=pricing)
        total = 0
        seen = set()
        for row in discounted_rows(data, info):
            p = fetch(Product, c, row.get("product"))
            require(p.pk not in seen, "Combine repeated products into one line.")
            seen.add(p.pk)
            q = amount(row.get("qty"), 1000)
            price = amount(row.get("price"))
            require(q > 0 and price > 0, "Check the quantity and unit price.")
            if counter:
                pack = field(row, "pack", 20, False)
                require(
                    price == p.price * p.units.get(pack, 1) and not amount(row.get("discount")),
                    "Use current retail prices. Reload the bill.",
                )
            gross = rounded(q * price, 1000)
            prior = 0
            if order:
                # Price and VAT use cumulative rounding so split deliveries
                # add up to the approved total, including fractional units.
                prior = rounded(row["prior_qty"] * price, 1000)
                gross = rounded((row["prior_qty"] + q) * price, 1000) - prior
            discount = amount(row.get("discount"))
            foreign = gross - discount
            info["foreign_net"] += foreign
            net = rounded(foreign * rate, 1000000)
            require(
                0 < net <= LIMIT,
                "Enter positive quantity and price, with discount below line value.",
            )
            inclusive = pricing == "inclusive"
            denominator = 10000 + percentage if inclusive else 10000
            vat = (
                (
                    rounded((net + prior) * percentage, denominator)
                    - rounded(prior * percentage, denominator)
                )
                if p.taxable
                else 0
            )
            if inclusive:
                net -= vat
                require(net > 0, "Net amount must be at least one paisa.")
            total += net + vat
            tax += vat
            q, terms = stock_terms(p, row, kind, q, net, vat)
            info["lines"].append(
                dict(
                    product=p.pk,
                    name=p.name,
                    unit=p.unit,
                    qty=q,
                    price=price,
                    discount=discount,
                    net=net,
                    tax=vat,
                    taxable=p.taxable,
                    zero_rated=p.zero_rated,
                    **terms,
                    **({"prior_qty": row["prior_qty"]} if order else {}),
                )
            )
            if kind == "quote":
                continue
            if purchase:
                entries.append(("1200" if p.stock else "5100", net))
            else:
                entries.append(("4000", -net))
            if p.stock and not note:
                units, value = stock(p, day, warehouse)
                if purchase:
                    moves.append((p, q, net))
                else:
                    require(units >= q, f"Insufficient stock for {p.name}.")
                    cost = issue_cost(p, warehouse, units, value, q)
                    entries.extend([("5000", cost), ("1200", -cost)])
                    moves.append((p, -q, -cost))
        step = amount(data.get("round_step"), 1)
        if step:
            require(
                kind in ("sale", "pos")
                and not order
                and currency == "NPR"
                and step in (5, 10, 25, 50, 100, 500),
                "Choose an NPR invoice rounding increment.",
            )
            adjustment = rounded(total, step) * step - total
            info.update(round_step=step, rounding=adjustment)
            if adjustment:
                accounts["RND"], _ = Account.objects.get_or_create(
                    company=c, code="RND", defaults=dict(name="Invoice rounding", kind="Income")
                )
                entries.append(("RND", -adjustment))
                base = assigned = 0
                for line in info["lines"]:
                    base += line["net"] + line["tax"]
                    target = rounded(adjustment * base, total)
                    line["rounding"] = target - assigned
                    assigned = target
                total += adjustment
        if purchase:
            landed_cost(c, data, info, moves, entries)
            entries.extend([("1300", tax), ("2000", -total)])
        elif kind != "quote":
            entries.append(("2100", -tax))
            entries.extend(
                tender(c, data, info, accounts, cash, total) if kind == "pos" else [("1100", total)]
            )
            if kind == "sale" and party.credit_limit is not None:
                outstanding = (
                    Entry.objects.filter(document__party=party, account__code="1100").aggregate(
                        value=Sum("amount")
                    )["value"]
                    or 0
                )
                require(
                    outstanding + total <= party.credit_limit,
                    "Credit limit exceeded. Record a receipt or ask the owner to review the limit.",
                )
        if delivery:
            require(
                order and len(moves) == len(info["lines"]),
                "Use a delivery containing stocked items only.",
            )
            info.update(
                dispatch_order=info.pop("order"),
                gross=total,
                expected_tax=tax,
                order_lines=info.pop("lines"),
            )
            total = abs(sum(m[2] for m in moves))
            tax = 0
            due = None
            kind = "goods_in" if purchase else "goods_out"
            code = "GRNI" if purchase else "SHIPPED"
            accounts[code], _ = Account.objects.get_or_create(
                company=c,
                code=code,
                defaults=dict(
                    name="Goods received pending invoice"
                    if purchase
                    else "Goods dispatched pending invoice",
                    kind="Liability" if purchase else "Asset",
                ),
            )
            entries = (
                [("1200", total), (code, -total)] if purchase else [(code, total), ("1200", -total)]
            )
        if note:
            require(
                note.data["dispatch_order"] == order.pk
                and note.data["gross"] == total
                and note.data["expected_tax"] == tax,
                "Approved quantity, price or VAT changed.",
            )
            info.update(note=note.pk, lines=note.data["order_lines"])
            if purchase:
                entries = [("GRNI", note.total), ("1300", tax), ("2000", -total)]
            else:
                entries.extend([("5000", note.total), ("SHIPPED", -note.total)])
    elif kind in ("payment", "receipt"):
        outgoing = kind == "payment"
        total = 0
        seen = set()
        for row in lines(data):
            bill = fetch(Document, c, row.get("invoice"))
            require(
                bill.party == party
                and bill.kind == ("purchase" if outgoing else "sale")
                and bill.day <= day
                and not hasattr(bill, "reversal")
                and bill.id not in seen,
                "Select distinct open invoices with valid dates for this party.",
            )
            seen.add(bill.id)
            value = amount(row.get("amount"))
            require(0 < value <= remaining(bill), "Allocation exceeds balance or is zero.")
            total += value
            allocations.append((bill, value))
        tds = withholding(apply_tax(c, day, kind, data, info, total), total, info)
        require(tds < total, "Withholding must be less than the amount settled.")
        actual = total - tds
        if data.get("actual") not in (None, ""):
            require(
                len(allocations) == 1 and bill.data.get("currency", "NPR") != "NPR",
                "Settle a single foreign invoice to record exchange differences.",
            )
            actual = amount(data.get("actual"))
            require(actual > 0, "Enter net funds transferred.")
        difference = (actual - (total - tds)) * (1 if outgoing else -1)
        info.update(actual=actual, exchange=difference)
        info["tds"] = tds
        entries = (
            [("2000", total), (cash, -actual), ("2200", -tds)]
            if outgoing
            else [("1100", -total), (cash, actual), ("1310", tds)]
        )
        if difference:
            entries.append(("5900" if difference > 0 else "4100", difference))
    elif kind == "depreciation":
        require(
            not c.document_set.filter(
                kind="disposal", data__asset=int(data.get("asset")), reversal__isnull=True
            ).exists(),
            "Asset already disposed.",
        )
        asset = fetch(Document, c, data.get("asset"))
        require(
            asset.kind == "asset" and asset.day <= day and not hasattr(asset, "reversal"),
            "Choose an active asset.",
        )
        previous = c.document_set.filter(
            kind="depreciation", data__asset=asset.pk, reversal__isnull=True
        )
        index = previous.count() + 1
        months = (day.year - asset.day.year) * 12 + day.month - asset.day.month
        require(
            index <= asset.data["life"]
            and months >= index
            and not previous.filter(day__gt=day).exists(),
            "No installment due. Depreciation starts in the month after acquisition.",
        )
        basis = asset.total - asset.data["residual"] - asset.data.get("accumulated", 0)
        from .finance import depreciation_value

        total = depreciation_value(asset.data, basis, index)
        info.update(asset=asset.pk, installment=index)
        memo = f"{asset.number} · {asset.memo[:200]} · installment {index}"
        entries = [("5700", total), ("1510", -total)]
    elif kind in ("expense", "asset", "payroll"):
        total = amount(data.get("amount"))
        if kind == "asset":
            life = amount(data.get("life"), 1)
            residual = amount(data.get("residual"))
            require(
                1 <= life <= 1200 and total - residual >= life,
                "Check useful life and residual value.",
            )
            method = data.get("depreciation_method", "Straight line")
            require(method in ("Straight line", "Sum of digits"), "Select a depreciation method.")
            if method == "Sum of digits":
                require(
                    total - residual >= life * (life + 1) // 2,
                    "The last installment must be at least one paisa.",
                )
            info.update(life=life, residual=residual, depreciation_method=method)
        if kind == "payroll" and data.get("employee"):
            employee = fetch(Employee, c, data["employee"])
            period = field(data, "period", 7)
            from .payroll import paid_month, salary_window

            calendar = data.get("calendar", "AD")
            start, end = salary_window(period, calendar)
            require(start <= day, "Salary month starts after the posting date.")
            info.update(calendar=calendar, period_start=str(start), period_end=str(end))
            require(
                not paid_month(c, employee, start, end),
                "Salary already paid for this month.",
            )
            if employee.revisions:
                require(
                    str(data.get("pay_version")) == str(len(employee.revisions)),
                    "Pay terms changed. Reload and review salary.",
                )
            if data.get("use_attendance") == "yes":
                from .payroll import earnings

                total = earnings(c, employee, period, data, info)
            info.update(employee=employee.pk, period=period)
            memo = f"{employee.name} · {period} {calendar} {memo}"[:350]
        code = {"asset": "1500", "payroll": "5200"}.get(kind, data.get("account"))
        require(
            kind != "expense"
            or (code in accounts and accounts[code].kind == "Expense" and code not in CONTROL),
            "Select a valid expense account.",
        )
        require(memo, "Add a description.")
        base = total
        if kind == "expense":
            if commission:
                info["commission"] = commission
            pricing = data.get("pricing", "none")
            require(pricing in ("none", "exclusive", "inclusive"), "Select expense VAT treatment.")
            if pricing != "none":
                percentage = vat_rate(c, day, data)
                tax = rounded(
                    total * percentage, 10000 + percentage if pricing == "inclusive" else 10000
                )
                if pricing == "inclusive":
                    base -= tax
                else:
                    total += tax
                info.update(
                    pricing=pricing,
                    vat=percentage,
                    net=base,
                    reference=field(data, "reference", 60),
                )
        tds = withholding(apply_tax(c, day, kind, data, info, base), base, info)
        require(tds < total, "Withholding must be less than the amount.")
        info["tds"] = tds
        entries = [(code, base), ("1300", tax), (cash, tds - total), ("2200", -tds)]
        if kind == "payroll":
            from .payroll import payroll_entries

            entries = payroll_entries(c, accounts, data, info, cash, total, tds)
    elif kind == "journal":
        require(not c.review_journals or approved or schedule, "Submit this journal for review.")
        require(memo, "Enter a journal description.")
        if branch:
            total = data["amount"]
            change = total if (branch["code"] == "BRREC") != bool(branch["root"]) else -total
            entries = [(branch["code"], change), (cash, -change)]
        else:
            entries, total = journal_lines(c, data)
        if schedule:
            info.update(schedule=schedule.pk, installment=schedule.posted + 1)
    else:
        require(kind == "reversal", "Use approved order fulfillment.")
        original = fetch(Document, c, data.get("original"))
        require(
            branch or not original.data.get("branch"),
            "Reverse both journals in Control desk → Branches.",
        )
        require(
            not c.cheque_set.filter(bill=original, status="Pending").exists(),
            "Resolve pending cheques first.",
        )
        c.cheque_set.filter(settlement=original).update(status="Reversed")
        if original.kind == "staff_advance":
            require(
                not c.document_set.filter(
                    kind="staff_advance",
                    data__employee=original.data["employee"],
                    pk__gt=original.pk,
                    reversal__isnull=True,
                ).exists(),
                "Reverse later employee transactions first.",
            )
        if original.kind == "accrual":
            require(
                not c.document_set.filter(
                    kind="accrual", data__method=original.data["method"], pk__gt=original.pk
                )
                .filter(Q(reversal__isnull=True) | Q(reversal__day__gt=day))
                .exists(),
                "Reverse later adjustments first.",
            )
            if original.data["method"] == "late":
                from .valuation import check_collections

                check_collections(c, original, day)
                if c.preferences.pop("automatic_interest", None):
                    c.save(update_fields=["preferences"])
        require(original.kind != "year_end", "A fiscal closing cannot be reversed.")
        if original.kind in ("loan", "loan_payment"):
            from .loans import check_reversal

            check_reversal(c, original, day)
        if original.kind == "funds" and original.data.get("purpose") == "Borrow":
            principal = (
                Entry.objects.filter(
                    document__company=c, account__code="2300", document__day__lte=day
                ).aggregate(net=Sum("amount"))["net"]
                or 0
            )
            require(
                -principal >= original.total
                and not c.document_set.filter(
                    kind="funds", data__purpose="Repay", day__gt=day, reversal__isnull=True
                ).exists(),
                "Reverse dependent loan repayments first.",
            )
        if original.kind in ("goods_in", "goods_out"):
            require(
                not c.document_set.filter(
                    data__dispatch_order=original.data["dispatch_order"], pk__gt=original.pk
                )
                .filter(Q(reversal__isnull=True) | Q(reversal__day__gt=day))
                .exists(),
                "Reverse the most recent goods note first.",
            )
            require(
                not c.document_set.filter(data__note=original.pk)
                .filter(Q(reversal__isnull=True) | Q(reversal__day__gt=day))
                .exists(),
                "Reverse the matched bill first and check dates.",
            )
        if original.data.get("order"):
            order_id = original.data["order"]
            earlier = c.document_set.filter(data__order=order_id, reversal__isnull=True)
            require(
                not earlier.filter(pk__gt=original.pk).exists(),
                "Reverse the most recent delivery first.",
            )
            c.order_set.filter(pk=order_id).update(
                voucher=None,
                status="Partial" if earlier.filter(pk__lt=original.pk).exists() else "Approved",
            )
        if original.data.get("schedule"):
            from .finance import undo_installment

            undo_installment(c, original, day)
        require(
            not c.document_set.filter(
                kind__in=["credit", "debit"], data__against=original.id, reversal__isnull=True
            ).exists(),
            "Reverse related returns first.",
        )
        if original.kind in ("asset", "depreciation"):
            require(
                not c.document_set.filter(
                    kind="disposal",
                    data__asset=original.data.get("asset", original.pk),
                    reversal__isnull=True,
                ).exists(),
                "Reverse disposal first.",
            )
        if original.kind in ("credit", "debit"):
            require(
                not c.document_set.filter(
                    kind=original.kind,
                    data__against=original.data["against"],
                    data__product=original.data["product"],
                    id__gt=original.pk,
                    reversal__isnull=True,
                ).exists(),
                "Reverse subsequent returns first.",
            )
        if original.data.get("shift"):
            require(
                Shift.objects.filter(company=c, pk=original.data["shift"], ended=None).exists(),
                "Shift is closed. Use a return.",
            )
        if original.data.get("project"):
            info["project"] = original.data["project"]
            if original.data.get("second_project"):
                info.update(project_share(c, original.data))
        require(
            memo
            and original.kind not in ("reversal", "quote")
            and original.day <= day
            and not hasattr(original, "reversal"),
            "Check reversal reason, document and date.",
        )
        require(
            not original.settlements.filter(payment__reversal__isnull=True).exists(),
            "Reverse applied payments first.",
        )
        require(
            not original.entries.filter(cleared__isnull=False).exists(),
            "Unclear the bank entry first.",
        )
        if original.kind in ("asset", "depreciation"):
            asset_id = original.pk if original.kind == "asset" else original.data["asset"]
            require(
                not c.document_set.filter(
                    kind="depreciation",
                    data__asset=asset_id,
                    id__gt=original.id,
                    reversal__isnull=True,
                ).exists(),
                "Reverse later depreciation first.",
            )
        for m in original.moves.select_related("product").order_by("pk"):
            units, value = stock(m.product, day, m.warehouse)
            require(
                not m.product.movement_set.filter(
                    document_id__gt=original.id, warehouse=m.warehouse
                )
                .exclude(document__kind="reversal")
                .filter(document__reversal__isnull=True)
                .exists(),
                "Reverse subsequent stock movements first.",
            )
            require(
                units >= m.quantity and value >= m.value, "Stock reversal would create a deficit."
            )
            moves.append((m.product, -m.quantity, -m.value, m.warehouse))
        total, tax, party = original.total, original.tax, original.party
        entries = [(e.account.code, -e.amount) for e in original.entries.select_related("account")]
        info["original"] = original.number
    for bill, _ in allocations:
        require(
            not bill.settlements.filter(payment__reversal__day__gt=day).exists(),
            "Post on or after the last settlement reversal date.",
        )
    require(0 < total <= LIMIT, "Document total out of range.")
    require(
        (kind == "quote" or entries) and sum(v for _, v in entries) == 0,
        "Debits and credits must balance.",
    )
    prefix = PREFIX[kind]
    if kind == "opening":
        kind = "sale" if party.kind == "customer" else "purchase"
        prefix = PREFIX[kind]
    number = f"{prefix}-{c.document_set.filter(kind=kind).count() + 1:05d}"
    if kind == "journal" and data.get("series"):
        from .models import Series

        series = fetch(Series, c, data["series"])
        number = f"J-{series.prefix}-{series.next_number:05d}"
        info.update(series=series.name)
        series.next_number += 1
        series.save(update_fields=["next_number"])
    if kind in ("sale", "pos", "quote", "credit"):
        if c.preferences.get("bilingual"):
            info["bilingual"] = True
        layout = c.billlayout_set.last()
        if layout:
            info["layout"] = dict(
                heading=layout.heading,
                footer=layout.footer,
                paper=layout.paper,
                logo=layout.pk if layout.logo else None,
            )
    info["issuer"] = [c.name, c.pan, c.address]
    if party:
        info["party"] = [party.name, party.pan, party.address]
    doc = Document.objects.create(
        company=c,
        kind=kind,
        day=day,
        due=due,
        number=number,
        party=party,
        author=user,
        memo=memo,
        total=total,
        tax=tax,
        data=info,
        reversal_of=original,
        source=source,
    )
    Entry.objects.bulk_create(
        [Entry(document=doc, account=accounts[k], amount=v) for k, v in entries if v]
    )
    if kind in ("wip_start", "wip_finish", "reversal"):
        record_job(c, doc)
    if moves or data.get("reservation"):
        apply_reservation(c, doc, data, moves)
    if moves:
        tracked_movements(c, doc, moves, data, original)
    Allocation.objects.bulk_create(
        [Allocation(payment=doc, invoice=bill, amount=v) for bill, v in allocations]
    )
    return doc


@transaction.atomic
def execute(user, cid, data):
    from . import branches

    action = field(data, "action", 24)
    if action in branches.ACTIONS:
        c, peer = branches.lock(user, cid, data)
    else:
        c = Company.objects.select_for_update().get(pk=cid)
    member = Membership.objects.get(company=c, user=user)
    role = member.role
    if "queued_shift" in data:
        from .checkpoint import scope

        require(data.get("queued_scope") == scope(member), "Sign in with the original account.")
    if member.access.get("requests_only"):
        require(action == "request_goods", "Your access is limited to purchase requests.")
    from .checkpoint import COUNTER_ACTIONS

    require(
        role in ("Owner", "Accountant")
        or (
            role == "Auditor"
            and action
            in (
                "voucher_review",
                "period_decision",
                "confirm_balance",
                "workpaper",
                "save_layout",
                "delete_layout",
            )
        )
        or (role == "Cashier" and action in COUNTER_ACTIONS),
        "Read-only account.",
    )
    require(action not in member.access.get("denied", []), "Permission restricted by owner.")
    key = UUID(field(data, "key", 36))
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    prior = Event.objects.filter(company=c, key=key).first()
    if prior:
        require(prior.user == user and prior.digest == digest, "Request identifier already used.")
        return prior.result
    result = {}
    from .finance import finance, finance_actions
    from .operations import operate, operations

    if action in (
        "commission",
        "revise_pay",
        "valuation",
        "interest_run",
        "mail_invoice",
        "mail_reminders",
        "interest_policy",
        "interest_receipt",
        "accrual",
        "writeoff",
        "scrap",
        "staff_advance",
        "settings",
        "import_commit",
        "lock",
        "member",
        "budget",
        "employee",
        "opening",
        "payroll",
        "policy",
        "warehouse",
        "project",
        "count",
    ):
        require(role == "Owner", "Only the owner can change these settings.")
    from .enterprise import actions, enterprise

    if role == "Cashier" and action == "close_shift":
        require(
            data.get("expected_shift") and data.get("expected_drawer") is not None,
            "Review the register count.",
        )
    if action in ("workpaper", "save_layout", "delete_layout"):
        from .insights import layout, record

        message, result = (record if action == "workpaper" else layout)(member, data)
    elif action in branches.ACTIONS:
        message, result = branches.transfer(user, c, peer, data, key, digest)
    elif action == "commission":
        from .insights import commission

        message, result = commission(member, data)
    elif action == "retain_worksheet":
        from .enterprise import retain_worksheet

        message, result = retain_worksheet(member, data)
    elif action == "period_decision":
        from .periods import period_action

        message, result = period_action(member, data)
    elif action == "confirm_balance":
        from .periods import confirmation

        message, result = confirmation(member, data, save=True)
    elif action == "voucher_review":
        from .review import record

        message, result = record(member, data)
    elif action in ("save_template", "archive_template"):
        from .review import template

        message, result = template(member, data)
    elif action in ("valuation", "interest_run", "interest_policy"):
        from .valuation import process

        message, result = process(c, user, data)
    elif action in ("mail_invoice", "mail_reminders"):
        from .notifications import configure

        message = configure(c, user, data)
    elif action in actions:
        message, result = enterprise(c, member, data)
    elif action in ("reserve", "release_stock"):
        from .inventory import reserve

        message = reserve(c, data)
    elif action == "bill_layout":
        from .trading import save_layout

        require(role == "Owner", "Only owners change bill layout.")
        message = save_layout(c, data)
    elif action == "attendance":
        from .payroll import attendance

        require(role == "Owner", "Only owners manage attendance.")
        message = attendance(c, data)
    elif action == "history_undo":
        from .history import undo

        require(role == "Owner", "Only owners may reverse imports.")
        message, result = undo(c, user, data)
    elif action == "history_commit":
        from .history import commit

        require(role == "Owner", "Only owners import vouchers.")
        message, result = commit(c, user, data)
    elif action in ("cheque", "cheque_action"):
        from .trading import cheque

        message, result = cheque(c, user, data)
    elif action == "price_rule":
        from .trading import price_rule

        require(role == "Owner", "Only owners manage prices.")
        message = price_rule(c, data)
    elif action == "opening_undo":
        from .cutover import rollback

        require(role == "Owner", "Only owners can reverse a financial opening.")
        message, result = rollback(c, user, data)
    elif action == "import_commit":
        from .cutover import commit

        message, result = commit(c, user, data)
    elif action in finance_actions or (action == "journal" and c.review_journals):
        message, result = finance(c, user, role, action, data)
    elif action in operations:
        message, result = operate(c, user, role, action, data)
    elif action == "vat_rate":
        require(role == "Owner", "Only owners can change VAT rates.")
        effective = read_day(data.get("effective"))
        rate = amount(field(data, "vat", 10))
        require(
            rate <= 10000 and (not c.lock or effective > c.lock),
            "Check the VAT rate and unlocked effective date.",
        )
        require(
            not c.document_set.filter(
                day__gte=effective, kind__in=["sale", "purchase", "pos", "expense"]
            ).exists(),
            "Choose an effective date after existing transactions.",
        )
        c.vatrate_set.create(effective=effective, rate=rate)
        message = f"VAT rate {rate / 100}% from {effective}"
    elif action == "settings":
        for k, v in company_values(data).items():
            setattr(c, k, v)
        c.save()
        message = f"Updated company to {c.name}, VAT {c.vat / 100}%"
    elif action == "lock":
        day = read_day(data.get("day"))
        require(
            day <= localdate() and (not c.lock or day > c.lock),
            "Choose a later closing date through today.",
        )
        from .reports import snapshot

        result["closed"] = snapshot(c, day)
        c.lock = day
        c.save()
        message = f"Locked books through {day}"
    elif action == "member":
        from django.contrib.auth.models import User

        name = field(data, "username", 100)
        member = User.objects.filter(username=name).first()
        require(member and member != user, "Enter another registered username.")
        role = data.get("role")
        require(
            role in ("Accountant", "Auditor", "Cashier", "Viewer", "Department", "Remove"),
            "Invalid access level.",
        )
        if role == "Remove":
            Membership.objects.filter(user=member, company=c).delete()
        else:
            require(not member.portal_set.exists(), "Portal logins cannot access company books.")
            Membership.objects.update_or_create(
                user=member,
                company=c,
                defaults={
                    "role": "Accountant" if role == "Department" else role,
                    **(
                        {"access": {"requests_only": True}}
                        if role == "Department"
                        else {"access": {}}
                        if role in ("Auditor", "Cashier", "Viewer")
                        else {}
                    ),
                },
            )
        message = f"{name} access → {role}"
    elif action == "budget":
        current = bs.date.from_datetime_date(localdate())
        year = current.year - int(current.month < 4)
        expense = c.account_set.get(code=data.get("account"), kind="Expense")
        value = amount(data.get("amount"))
        Budget.objects.update_or_create(
            company=c, year=year, account=expense, defaults={"amount": value}
        )
        message = f"Set {year} budget for {expense.code} to NPR {value / 100:,.2f}"
    elif action == "revise_pay":
        from .payroll import revise

        message, result = revise(c, data)
    elif action == "employee":
        employee = Employee.objects.create(
            company=c,
            name=field(data, "name", 120),
            code=field(data, "code", 30),
            department=field(data, "department", 80),
            salary=amount(data.get("salary")),
        )
        message = f"Added employee {employee.code}"
    elif action == "party":
        kind = data.get("kind")
        require(kind in ("customer", "supplier"), "Invalid party type.")
        p = Party.objects.create(
            company=c,
            kind=kind,
            name=field(data, "name", 120),
            pan=pan(data),
            contact=field(data, "contact", 120, False),
            address=field(data, "address", 180, False),
        )
        message = "Added " + kind + " " + p.name
        result["id"] = p.id
    elif action == "product":
        tracking = data.get("tracking", "none")
        require(
            tracking == "none" or (tracking in ("batch", "serial") and data.get("stock") == "yes"),
            "Tracking requires a stock item.",
        )
        from .inventory import attributes

        p = Product.objects.create(
            **attributes(data),
            tracking=tracking,
            company=c,
            name=field(data, "name", 120),
            sku=field(data, "sku", 40).upper(),
            unit=field(data, "unit", 20),
            price=amount(data.get("price")),
            stock=data.get("stock") == "yes",
            taxable=data.get("taxable") == "yes",
            zero_rated=data.get("taxable") == "zero",
            reorder=amount(data.get("reorder"), 1),
        )
        message = "Added item " + p.sku
        result["id"] = p.id
    elif action == "ledger_group":
        require(role == "Owner", "Only owners can regroup accounts.")
        ledger = c.account_set.get(code=field(data, "account", 12))
        group = field(data, "group", 70, False)
        parts = [p.strip() for p in group.split("/")]
        require(not group or all(parts), "Enter a group name at every level.")
        ledger.group = "/".join(parts)
        ledger.save(update_fields=["group"])
        message = f"Reporting group for {ledger.code} · {ledger.group or 'General'}"
    elif action == "account":
        code = field(data, "code", 12)
        require(
            code.isdigit() and data.get("kind") in CHART, "Enter a numeric code and account class."
        )
        book = field(data, "book", 4, False)
        require(
            not book or (book in ("bank", "cash") and data["kind"] == "Asset"),
            "Cash and bank books require an asset account.",
        )
        a = Account.objects.create(
            company=c,
            code=code,
            name=field(data, "name", 100),
            kind=data["kind"],
            book=book,
            group=field(data, "group", 70, False),
        )
        message = "Created account " + code + " " + a.name
    elif action == "clear":
        e = Entry.objects.get(document__company=c, account__book="bank", pk=data.get("id"))
        require(
            not e.match_group and not hasattr(e, "statement"), "Unmatch the bank statement first."
        )
        require(
            data.get("expected_cleared", bool(e.cleared)) == bool(e.cleared),
            "Clearance changed. Reload the bank register.",
        )
        require(not c.lock or not e.cleared or e.cleared > c.lock, "That period is locked.")
        e.cleared = None if e.cleared else read_day(data.get("day"))
        require(not c.lock or not e.cleared or e.cleared > c.lock, "That period is locked.")
        require(
            not e.cleared or e.document.day <= e.cleared <= localdate(), "Invalid statement date."
        )
        e.save(update_fields=["cleared"])
        message = f"{e.document.number} bank clearance → {e.cleared or 'open'}"
    else:
        doc = post(c, user, action, data, counter=role == "Cashier")
        if doc.kind == "reversal":
            require(
                role == "Owner" or not doc.reversal_of.data.get("commission"),
                "Only owners can reverse a commission.",
            )
            require(
                role == "Owner"
                or not (
                    doc.reversal_of.data.get("source_id")
                    or doc.reversal_of.data.get("migration")
                    or doc.reversal_of.data.get("schedule")
                    or doc.reversal_of.kind == "journal"
                    and c.review_journals
                ),
                "Only the owner can reverse a controlled journal or migration.",
            )
            require(
                role == "Owner"
                or doc.reversal_of.kind
                not in (
                    "payroll",
                    "writeoff",
                    "scrap",
                    "staff_advance",
                    "accrual",
                    "interest_receipt",
                ),
                "Only the owner can reverse this controlled voucher.",
            )
        result["doc"] = doc.pk
        message = f"Posted {doc.number} • NPR {doc.total / 100:,.2f}"
    from .models import Draft

    draft = Draft.objects.filter(membership__company=c, key=key).first()
    if draft:
        require(
            draft.membership.user_id == user.pk and draft.kind == action,
            "Draft belongs to another operation.",
        )
        draft.delete()
    Event.objects.create(
        company=c, user=user, message=message, key=key, digest=digest, result=result
    )
    return result
