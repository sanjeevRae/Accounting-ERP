"""Billing, stock identity and cheque controls, under execute's company lock."""

from decimal import Decimal

from django.db.models import Sum
from django.utils.timezone import localdate

from .engine import amount, fetch, field, lines, read_day, remaining, require, rounded
from .models import Cheque, Document, Lot, Movement, Party, PriceRule, Product


def discounted_rows(data, info):
    rows = lines(data)
    discount = amount(data.get("bill_discount"))
    if not discount:
        return rows
    bases = [
        rounded(amount(r.get("qty"), 1000) * amount(r.get("price")), 1000)
        - amount(r.get("discount"))
        for r in rows
    ]
    total = sum(bases)
    require(min(bases) > 0 and discount < total, "Check discounts against line amounts.")
    info["bill_discount"] = discount
    # Cumulative rounding assigns every paisa once, including exempt lines.
    allocated = running = 0
    result = []
    for row, base in zip(rows, bases):
        running += base
        target = rounded(discount * running, total)
        share = target - allocated
        require(share < base, "Invoice discount would leave an empty line.")
        result.append({**row, "discount": str(Decimal(amount(row.get("discount")) + share) / 100)})
        allocated = target
    return result


def tender(c, data, info, accounts, cash, total):
    second = amount(data.get("split_amount"))
    require(second < total, "Second tender must be less than the bill.")
    result = [(cash, total - second)]
    if second:
        code = field(data, "split_account", 12)
        require(
            code != cash and code in accounts and accounts[code].book in ("bank", "cash"),
            "Choose two distinct payment accounts.",
        )
        result.append((code, second))
    extra = data.get("extra_tenders", [])
    require(isinstance(extra, list) and len(extra) < len(accounts), "Check additional payments.")
    used = {code for code, _ in result}
    remainder = total - second
    for row in extra:
        require(isinstance(row, dict), "Check additional payments.")
        code = field(row, "account", 12)
        paid = amount(row.get("amount"))
        require(
            code not in used and code in accounts and accounts[code].book in ("cash", "bank"),
            "Select distinct cash or bank accounts.",
        )
        require(0 < paid < remainder, "Leave a positive first payment.")
        used.add(code)
        result.append((code, paid))
        remainder -= paid
    result[0] = (cash, remainder)
    ref = field(data, "payment_ref", 80, False)
    if ref:
        require(
            any(accounts[k].book == "bank" for k, _ in result),
            "Use a bank or wallet ledger for payment references.",
        )
        require(
            not c.document_set.filter(
                kind="pos", data__payment_ref__iexact=ref, reversal__isnull=True
            ).exists(),
            "Payment reference already posted.",
        )
        info["payment_ref"] = ref
    info["tenders"] = [
        dict(account=code, name=accounts[code].name, amount=value) for code, value in result
    ]
    return result


def price_rule(c, data):
    product = fetch(Product, c, data.get("product"))
    tier = field(data, "tier", 16)
    require(tier in ("Wholesale", "Dealer", "Customer"), "Select a pricing tier.")
    customer = None
    if tier == "Customer":
        customer = fetch(Party, c, data.get("customer"))
        require(customer.kind == "customer", "Choose a customer.")
    price = amount(field(data, "price", 24))
    key = dict(company=c, product=product, tier=tier, customer=customer)
    if price:
        PriceRule.objects.update_or_create(**key, defaults=dict(price=price))
    else:
        PriceRule.objects.filter(**key).delete()
    return (
        f"{tier} price {product.sku} · {customer.name if customer else 'all'} · {price / 100:.2f}"
    )


def split_codes(product, text, qty):
    parts = text.split(",")
    require(len(parts) <= 200, "Use at most 200 batches or serials per line.")
    split = {}
    for value in parts:
        code, sep, n = value.strip().upper().partition(":")
        code = code.strip()
        require(
            0 < len(code) <= 60 and code not in split,
            "Enter distinct batch or serial codes up to 60 characters.",
        )
        units = amount(n, 1000) if sep else (qty if len(parts) == 1 else 1000)
        require(
            units > 0 and (product.tracking != "serial" or units == 1000),
            "Post one unit per serial number.",
        )
        split[code] = units
    require(sum(split.values()) == qty, "Batch or serial quantities must equal the stock quantity.")
    return split


STOCK_RECEIPTS = ("purchase", "goods_in", "count", "produce", "wip_finish")


def allocations(c, doc, product, q, row):
    text = field(row, "lot", 6000, False)
    returning = doc.kind in ("credit", "debit")
    if returning:
        origin = c.document_set.get(pk=doc.data["against"])
        physical = c.document_set.get(pk=origin.data["note"]) if origin.data.get("note") else origin
        available = {
            m.lot.code: abs(m.quantity)
            for m in physical.moves.filter(product=product).select_related("lot")
        }
        for code, units in Movement.objects.filter(
            document__company=c,
            document__kind=doc.kind,
            document__data__against=origin.pk,
            document__reversal__isnull=True,
            product=product,
        ).values_list("lot__code", "quantity"):
            available[code] -= abs(units)
        if len(available) == 1 and not text:
            text = next(iter(available))
    require(
        doc.kind
        in (
            "goods_in",
            "goods_out",
            "purchase",
            "sale",
            "pos",
            "transfer",
            "count",
            "produce",
            "wip_start",
            "wip_finish",
            "scrap",
            "credit",
            "debit",
        ),
        "Use a tracked stock voucher.",
    )
    split = split_codes(product, text, abs(q))
    for code, units in split.items():
        if returning:
            require(units <= available.get(code, 0), "Return exceeds the original batch or serial.")
        lot = c.lot_set.filter(product=product, code=code).first()
        if q > 0 and doc.kind in STOCK_RECEIPTS:
            made = read_day(row["manufactured"]) if row.get("manufactured") else None
            expiry = read_day(row["expiry"]) if row.get("expiry") else None
            require(not made or made <= doc.day, "Manufacture date exceeds receipt date.")
            require(not expiry or expiry >= doc.day, "Cannot receive expired stock.")
            if lot:
                require(
                    product.tracking != "serial"
                    or not lot.movement_set.filter(
                        document__kind__in=STOCK_RECEIPTS,
                        quantity__gt=0,
                        document__reversal__isnull=True,
                    ).exists(),
                    "Serial number already purchased or received.",
                )
                require(
                    (made, expiry) == (lot.manufactured, lot.expiry), "Existing batch dates differ."
                )
            else:
                lot = Lot.objects.create(
                    company=c, product=product, code=code, manufactured=made, expiry=expiry
                )
        require(lot, "Unknown batch or serial for this product.")
        if q < 0 and doc.kind in ("sale", "pos", "goods_out", "produce", "wip_start"):
            require(
                not lot.expiry or lot.expiry >= doc.day, "Cannot sell or consume expired stock."
            )
        yield lot, units if q > 0 else -units


def tracked_movements(c, doc, moves, data, original):
    result = []
    rows = (
        {str(r["product"]): r for r in data.get("lines", [])}
        if doc.kind in ("sale", "pos", "purchase", "goods_in", "goods_out", "produce", "wip_start")
        else {}
    )
    prior = iter(original.moves.select_related("lot").order_by("pk")) if original else None
    for product, q, value, *location in moves:
        warehouse = location[0] if location else doc.data["warehouse"]
        parts = [(None, q)]
        if original:
            parts = [(next(prior).lot, q)]
        elif product.tracking != "none":
            if q > 0 and doc.kind in ("produce", "wip_finish"):
                row = {
                    key: data.get(key + "Output", "") for key in ("lot", "manufactured", "expiry")
                }
            elif doc.kind in ("produce", "wip_start"):
                row = rows.get(str(product.pk), {})
            else:
                row = rows.get(str(product.pk), data)
            parts = list(allocations(c, doc, product, q, row))
        used = assigned = 0
        for lot, units in parts:
            if lot and units < 0:
                available = (
                    lot.movement_set.filter(warehouse=warehouse).aggregate(q=Sum("quantity"))["q"]
                    or 0
                )
                require(available >= -units, "Insufficient stock in this batch or serial.")
            if (
                lot
                and product.tracking == "serial"
                and units > 0
                and doc.kind not in ("transfer", "reversal")
            ):
                require(
                    not lot.movement_set.aggregate(q=Sum("quantity"))["q"],
                    "Serial already in stock.",
                )
            used += abs(units)
            target = rounded(abs(value) * used, abs(q)) * (1 if value >= 0 else -1)
            result.append(
                Movement(
                    document=doc,
                    product=product,
                    quantity=units,
                    value=target - assigned,
                    warehouse=warehouse,
                    lot=lot,
                )
            )
            assigned = target
        if parts[0][0]:
            for line in doc.data.get("lines", doc.data.get("order_lines", [])):
                if line["product"] == product.pk:
                    line.update(
                        lot=", ".join(
                            batch.code
                            if len(parts) == 1 or product.tracking == "serial"
                            else f"{batch.code}:{Decimal(abs(n)) / 1000}"
                            for batch, n in parts
                        ),
                        expiry=", ".join(str(batch.expiry or "N/A") for batch, n in parts)
                        if any(batch.expiry for batch, n in parts)
                        else "",
                    )
    if any(m.lot_id for m in result) and (doc.data.get("lines") or doc.data.get("order_lines")):
        doc.save(update_fields=["data"])
    Movement.objects.bulk_create(result)


def cheque(c, user, data):
    from .engine import post

    if data["action"] == "cheque":
        bill = fetch(Document, c, data.get("bill"))
        value = amount(data.get("amount"))
        due = read_day(data.get("due"))
        require(
            bill.kind in ("sale", "purchase") and not hasattr(bill, "reversal") and due >= bill.day,
            "Select a valid bill and cheque date.",
        )
        reserved = (
            c.cheque_set.filter(bill=bill, status="Pending").aggregate(value=Sum("amount"))["value"]
            or 0
        )
        require(0 < value <= remaining(bill) - reserved, "Cheque exceeds unreserved balance.")
        item = Cheque.objects.create(
            company=c,
            number=field(data, "number", 50).upper(),
            bank=c.account_set.get(book="bank", code=data.get("bank")),
            bill=bill,
            due=due,
            amount=value,
        )
    else:
        item = fetch(Cheque, c, data.get("id"))
        if item.status == "Deposited" and data.get("status") == "Bounced":
            reversal = post(
                c,
                user,
                "reversal",
                dict(
                    original=item.settlement_id,
                    day=str(localdate()),
                    memo="Dishonoured cheque " + item.number,
                ),
            )
            item.status = "Bounced"
            item.save(update_fields=["status"])
            return f"Cheque {item.number} bounced · {reversal.number}", {"doc": reversal.pk}
        require(item.status == "Pending", "Cheque already processed.")
        item.status = field(data, "status", 16)
        require(item.status in ("Cancelled", "Bounced", "Deposited"), "Choose a cheque action.")
        if item.status == "Deposited":
            require(item.due <= localdate(), "Cheque is not due yet.")
            bill = item.bill
            item.settlement = post(
                c,
                user,
                "receipt" if bill.kind == "sale" else "payment",
                dict(
                    day=str(localdate()),
                    party=bill.party_id,
                    cash=item.bank.code,
                    memo="Cheque " + item.number,
                    lines=[dict(invoice=bill.pk, amount=str(Decimal(item.amount) / 100))],
                ),
            )
        item.save()
    return f"Cheque {item.number} · {item.status}", (
        {"doc": item.settlement_id} if item.settlement_id else {}
    )


def save_layout(c, data):
    import base64
    import struct
    import zlib

    from .models import BillLayout

    paper = field(data, "paper", 12)
    require(paper in ("A4", "A5", "thermal58", "thermal80"), "Unsupported paper size.")
    previous = c.billlayout_set.last()
    logo = previous.logo if previous and data.get("remove_logo") != "yes" else b""
    if data.get("pixels"):
        # Only accept a fixed-size RGBA pixel buffer. Never serve uploaded file bytes.
        pixels = base64.b64decode(field(data, "pixels", 55000), validate=True)
        require(len(pixels) == 160 * 64 * 4, "Check logo size.")

        def chunk(name, body):
            return (
                struct.pack(">I", len(body))
                + name
                + body
                + struct.pack(">I", zlib.crc32(name + body))
            )

        rows = b"".join(b"\0" + pixels[i : i + 640] for i in range(0, len(pixels), 640))
        logo = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 160, 64, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows))
            + chunk(b"IEND", b"")
        )
    layout = BillLayout.objects.create(
        company=c,
        paper=paper,
        heading=field(data, "heading", 100, False),
        footer=field(data, "footer", 350, False),
        logo=logo,
    )
    return f"Saved bill layout #{layout.pk} · {paper}"
