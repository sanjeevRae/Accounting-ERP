"""Additional vouchers use the posting service's transaction, numbering and audit checks."""

from dataclasses import dataclass
from dataclasses import field as default

from .engine import (
    CONTROL,
    amount,
    fetch,
    field,
    lines,
    read_day,
    remaining,
    require,
    rounded,
    stock,
)
from .models import Document, Party, Product, Recipe

adjustments = {
    "credit",
    "debit",
    "advance",
    "apply",
    "disposal",
    "transfer",
    "count",
    "produce",
    "opening",
}


@dataclass
class Voucher:
    total: int = 0
    tax: int = 0
    party: Party | None = None
    memo: str = ""
    due: object = None
    entries: list = default(default_factory=list)
    moves: list = default(default_factory=list)
    allocations: list = default(default_factory=list)
    info: dict = default(default_factory=dict)


def active(c, pk, day, kinds):
    doc = fetch(Document, c, pk)
    require(
        doc.kind in kinds and doc.day <= day and not hasattr(doc, "reversal"),
        "Choose an active document dated on or before the posting date.",
    )
    return doc


def issue(c, pk, qty, day, warehouse):
    p = fetch(Product, c, pk)
    units, value = stock(p, day, warehouse)
    require(p.stock and 0 < qty <= units, f"Check available stock for {p.sku} at {warehouse}.")
    from .inventory import issue_cost

    cost = issue_cost(p, warehouse, units, value, qty)
    require(cost > 0, "Increase the quantity to reach a cost of at least one paisa.")
    return p, cost


def extra_voucher(c, kind, data, day, warehouse, cash):
    v = Voucher()
    if kind in ("credit", "debit"):
        return return_item(c, kind, data, day, cash)
    if kind in ("advance", "opening"):
        v.party = fetch(Party, c, data.get("party"))
        v.total = amount(data.get("amount"))
        customer = v.party.kind == "customer"
        if kind == "advance":
            v.entries = (
                [(cash, v.total), ("2400", -v.total)]
                if customer
                else [("1400", v.total), (cash, -v.total)]
            )
        else:
            ref = field(data, "reference", 60)
            require(
                not c.document_set.filter(
                    party=v.party, data__reference__iexact=ref, reversal__isnull=True
                ).exists(),
                "Duplicate opening reference.",
            )
            v.info.update(reference=ref, opening=True)
            v.due = read_day(data.get("due") or str(day))
            v.entries = (
                [("1100", v.total), ("3300", -v.total)]
                if customer
                else [("3300", v.total), ("2000", -v.total)]
            )
    elif kind == "apply":
        advance = active(c, data.get("advance"), day, ["advance"])
        v.party = advance.party
        customer = v.party.kind == "customer"
        bill = active(c, data.get("invoice"), day, ["sale" if customer else "purchase"])
        v.total = amount(data.get("amount"))
        require(
            bill.party_id == v.party.id and 0 < v.total <= min(remaining(bill), remaining(advance)),
            "Check the party and remaining balances.",
        )
        v.allocations = [(advance, v.total), (bill, v.total)]
        v.entries = (
            [("2400", v.total), ("1100", -v.total)]
            if customer
            else [("2000", v.total), ("1400", -v.total)]
        )
    elif kind == "disposal":
        asset = active(c, data.get("asset"), day, ["asset"])
        related = c.document_set.filter(data__asset=asset.pk, reversal__isnull=True)
        require(
            not related.filter(kind="disposal").exists()
            and not related.filter(day__gt=day).exists(),
            "Asset disposed or has later depreciation.",
        )
        depreciation = asset.data.get("accumulated", 0) + sum(
            d.total for d in related.filter(kind="depreciation")
        )
        proceeds = amount(data.get("amount"))
        gain = proceeds + depreciation - asset.total
        v.entries = [
            ("1500", -asset.total),
            ("1510", depreciation),
            (cash, proceeds),
            ("4200" if gain > 0 else "5901", -gain),
        ]
        v.total = asset.total
        v.info.update(asset=asset.pk, proceeds=proceeds, gain=gain)
        v.memo = f"Disposed {asset.number} · {asset.memo}"[:350]
    elif kind == "transfer":
        target = field(data, "target", 60)
        require(
            target != warehouse and c.warehouse_set.filter(name=target).exists(),
            "Choose a different destination.",
        )
        qty = amount(data.get("qty"), 1000)
        p, v.total = issue(c, data.get("product"), qty, day, warehouse)
        v.moves = [(p, -qty, -v.total, warehouse), (p, qty, v.total, target)]
        v.entries = [("1200", v.total), ("1200", -v.total)]
        v.memo = f"{p.sku} · {warehouse} → {target}"
    elif kind == "count":
        p = fetch(Product, c, data.get("product"))
        v.memo = field(data, "memo", 350)
        require(p.stock and data.get("qty") not in ("", None), "Enter the physical stock count.")
        units, value = stock(p, day, warehouse)
        if "expected_qty" in data:
            require(str(data["expected_qty"]) == str(units), "Stock changed. Reload and recount.")
        delta = amount(data["qty"], 1000) - units
        require(delta, "Stock already agrees with this count.")
        if delta > 0:
            cost = rounded(amount(data.get("price")) * delta, 1000)
            require(cost > 0, "Enter a unit cost for the stock increase worth at least one paisa.")
        else:
            from .inventory import issue_cost

            cost = -issue_cost(p, warehouse, units, value, -delta)
        v.info.update(counted=units + delta, previous=units, product=p.pk, item_name=p.name)
        offset = "3300" if data.get("opening") == "yes" else "5800"
        require(
            offset != "3300" or not p.movement_set.filter(warehouse=warehouse).exists(),
            "Opening stock requires an unused item location.",
        )
        v.total = abs(cost)
        v.entries = [("1200", cost), (offset, -cost)]
        v.moves = [(p, delta, cost)]
    elif kind == "produce":
        output = fetch(Product, c, data.get("output"))
        qty = amount(data.get("qty"), 1000)
        require(output.stock and qty, "Select a stocked output and quantity.")
        stock(output, day, warehouse)
        recipe = None
        if data.get("recipe") not in ("0", None, ""):
            recipe = fetch(Recipe, c, data.get("recipe"))
            require(
                recipe.output_id == output.pk and len(recipe.materials) == len(lines(data)),
                "Select the recipe output and materials.",
            )
            v.info.update(recipe=recipe.pk, version=recipe.version)
        seen = {output.id}
        for row in lines(data):
            q = amount(row.get("qty"), 1000)
            p, value = issue(c, row.get("product"), q, day, warehouse)
            require(p.pk not in seen, "Inputs must be distinct from each other and the output.")
            if recipe:
                require(
                    q == rounded(recipe.materials.get(str(p.pk), 0) * qty, recipe.quantity),
                    "Use the scaled bill of materials quantities.",
                )
            seen.add(p.pk)
            v.total += value
            v.moves.append((p, -q, -value))
        overhead = amount(data.get("overhead"))
        inputs = v.total
        v.total += overhead
        v.moves.append((output, qty, v.total))
        v.entries = [("1200", v.total), ("1200", -inputs)]
        if overhead:
            code = field(data, "overhead_account", 12)
            require(
                code not in CONTROL and c.account_set.filter(kind="Expense", code=code).exists(),
                "Choose a production expense.",
            )
            v.entries.append((code, -overhead))
            v.info.update(overhead=overhead, overhead_account=code)
        v.memo = "Produced " + output.name
    return v


def return_item(c, kind, data, day, cash):
    purchase = kind == "debit"
    origin = active(c, data.get("against"), day, ["purchase"] if purchase else ["sale", "pos"])
    p = fetch(Product, c, data.get("product"))
    row = next((r for r in origin.data.get("lines", []) if r["product"] == p.pk), None)
    require(row, "Select an original invoice line.")
    prior = c.document_set.filter(
        kind=kind, data__against=origin.id, data__product=p.id, reversal__isnull=True
    )
    require(not prior.filter(day__gt=day).exists(), "Later returns exist.")
    before = sum(d.data["qty"] for d in prior)
    q = amount(data.get("qty"), 1000)
    require(0 < q <= row["qty"] - before, "Return exceeds original quantity.")

    # Cumulative apportionment assigns the last paisa to the final return.
    def share(value):
        return rounded(value * (before + q), row["qty"]) - rounded(value * before, row["qty"])

    net = share(row["net"])
    vat = share(row["tax"])
    adjustment = share(row.get("rounding", 0))
    total = net + vat + adjustment
    applied = 0 if origin.kind == "pos" else min(total, remaining(origin))
    refund = total - applied
    v = Voucher(total=total, tax=vat, party=origin.party, memo=field(data, "memo", 350))
    v.info.update(
        against=origin.id,
        currency=origin.data.get("currency", "NPR"),
        rate=origin.data.get("rate", 1000000),
        original=origin.number,
        product=p.id,
        qty=q,
        refund=refund,
        vat=origin.data["vat"],
        pricing=origin.data.get("pricing", "exclusive"),
        lines=[{**row, "qty": q, "net": net, "tax": vat, "discount": share(row["discount"])}],
    )
    if "rounding" in row:
        v.info["rounding"] = adjustment
        v.info["lines"][0]["rounding"] = adjustment
    for key in ("billed_qty", "bonus", "landed"):
        if key in row:
            v.info["lines"][0][key] = share(row[key])
    if origin.data.get("project"):
        v.info["project"] = origin.data["project"]
    if applied:
        v.allocations.append((origin, applied))
    if purchase:
        v.entries = [("2000", applied), (cash, refund), ("1300", -vat)]
    else:
        v.entries = [("1100", -applied), (cash, -refund), ("4000", net), ("2100", vat)]
        if adjustment:
            v.entries.append(("RND", adjustment))
    if p.stock:
        physical = c.document_set.get(pk=origin.data["note"]) if origin.data.get("note") else origin
        movements = list(physical.moves.filter(product=p))
        location = movements[0].warehouse
        stock(p, day, location)
        if purchase:
            _, cost = issue(c, p.id, q, day, location)
            v.moves = [(p, -q, -cost, location)]
            v.entries.extend([("1200", -cost), ("5800", cost - net)])
        else:
            cost = share(-sum(m.value for m in movements))
            v.moves = [(p, q, cost, location)]
            v.entries.extend([("1200", cost), ("5000", -cost)])
    elif purchase:
        v.entries.append(("5100", -net))
    return v
