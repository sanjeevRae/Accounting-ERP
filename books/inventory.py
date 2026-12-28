"""Stock policy and valuation. Call inside a locked company transaction."""

from django.db.models import Sum
from django.utils.timezone import localdate

from .engine import CONTROL, LIMIT, amount, fetch, field, read_day, require, rounded, stock
from .models import Account, Job, Party, Product, Reservation


def attributes(data):
    costing = data.get("costing", "average")
    require(costing in ("average", "fifo"), "Choose average cost or FIFO.")
    minimum, mrp = amount(data.get("minimum")), amount(data.get("mrp"))
    require(not mrp or minimum <= mrp, "Minimum exceeds MRP.")
    units = {}
    for row in field(data, "units", 500, False).splitlines():
        name, sep, scale = row.partition("=")
        name = name.strip()
        factor = amount(scale.strip(), 1)
        require(
            sep
            and 0 < len(name) <= 20
            and 1 < factor <= 100000
            and name not in units
            and name != data.get("unit"),
            "Use one distinct pack per line, for example Box=12.",
        )
        units[name] = factor
    buy, free = amount(data.get("buy"), 1), amount(data.get("free"), 1)
    require(
        bool(buy) == bool(free) and max(buy, free) <= 100000,
        "Set both promotional quantities or leave both blank.",
    )
    return dict(
        costing=costing,
        minimum=minimum,
        mrp=mrp,
        units=units,
        variant=field(data, "variant", 80, False),
        buy=buy,
        free=free,
    )


def save_item(c, data):
    editing = data["action"] == "edit_product"
    p = fetch(Product, c, data.get("product")) if editing else None
    if editing:
        require(
            str(data.get("revision")) == str(p.revision), "Item changed. Reload before editing."
        )
        require(
            all(
                k in data
                for k in (
                    "price",
                    "stock",
                    "taxable",
                    "tracking",
                    "reorder",
                    "costing",
                    "units",
                    "variant",
                    "minimum",
                    "mrp",
                    "buy",
                    "free",
                )
            ),
            "Submit the complete item form.",
        )
    require(data.get("stock", "no") in ("yes", "no"), "Choose a valid inventory type.")
    require(data.get("taxable", "no") in ("yes", "no", "zero"), "Choose a VAT treatment.")
    tracking = data.get("tracking", "none")
    require(
        tracking == "none" or (tracking in ("batch", "serial") and data.get("stock") == "yes"),
        "Tracking requires a stock item.",
    )
    unit = field(data, "unit", 20)
    values = dict(
        **attributes({**data, "unit": unit}),
        tracking=tracking,
        name=field(data, "name", 120),
        sku=field(data, "sku", 40).upper(),
        unit=unit,
        price=amount(data.get("price")),
        stock=data.get("stock") == "yes",
        taxable=data.get("taxable") == "yes",
        zero_rated=data.get("taxable") == "zero",
        reorder=amount(data.get("reorder"), 1),
    )
    require(values["reorder"] <= 2147483647, "Low stock threshold exceeds the limit.")
    sku = values["sku"]
    require(len(sku) <= 40, "SKU is too long.")
    require(
        not c.product_set.filter(sku=sku).exclude(pk=p.pk if p else None).exists(),
        "This SKU is already in use.",
    )
    if not editing:
        p = c.product_set.create(**values)
        return "Added item " + sku, {"id": p.pk}

    changes = {k: [getattr(p, k), v] for k, v in values.items() if getattr(p, k) != v}
    require(changes, "No item changes to save.")
    structural = changes.keys() & {"unit", "tracking", "stock", "costing"}
    if structural:
        require(
            not p.movement_set.exists(),
            "Unit, tracking, item type and costing are fixed after stock activity.",
        )
        require(
            not c.recipe_set.filter(materials__has_key=str(p.pk)).exists()
            and not p.recipe_set.exists()
            and not p.job_set.exists()
            and not p.reservation_set.exists(),
            "This item is used in production or reservations. Create a new item instead.",
        )
        # Returns use the original item's stock flag even for services without movements.
        if "stock" in changes or "unit" in changes:
            lines = c.document_set.filter(kind__in=["sale", "purchase", "pos"]).values_list(
                "data__lines", flat=True
            )
            require(
                not any(r.get("product") == p.pk for rows in lines.iterator() for r in rows or []),
                "Unit and item type are fixed after invoicing.",
            )
    if structural or changes.keys() & {"taxable", "zero_rated"}:
        orders = c.order_set.filter(status__in=["Pending", "Approved", "Partial"])
        require(
            not any(
                r["product"] == p.pk
                for rows in orders.values_list("details__lines", flat=True).iterator()
                for r in rows
            ),
            "Finish or reject open orders before changing tax or stock settings.",
        )
    message = f"Edited item {p.sku}"
    if "sku" in changes:
        message += f" → {sku}"
    if "price" in changes:
        message += f" · NPR {p.price / 100:,.2f} → {values['price'] / 100:,.2f}"
    message += " · " + ", ".join(changes)
    for k in changes:
        setattr(p, k, values[k])
    p.revision += 1
    p.save(update_fields=[*changes, "revision"])
    return message, {"id": p.pk, "changes": changes}


def issue_cost(product, warehouse, units, value, q):
    if product.costing != "fifo":
        return rounded(value * q, units)
    # FIFO leaves the newest receipts in stock. Deduct the retained value,
    # rounding cumulatively so a depleted layer never leaves loose paisa.
    left = units - q
    cost = value
    if left:
        receipts = (
            product.movement_set.filter(
                warehouse=warehouse, quantity__gt=0, document__reversal__isnull=True
            )
            .exclude(document__kind="reversal")
            .order_by("-document_id", "-id")
            .values_list("quantity", "value")
        )
        for size, price in receipts.iterator(chunk_size=64):
            keep = min(left, size)
            cost -= price - rounded(price * (size - keep), size)
            left -= keep
            if not left:
                break
    require(not left and 0 <= cost <= value, "FIFO stock does not reconcile.")
    return cost


def stock_terms(p, row, kind, qty, net, vat):
    pack = field(row, "pack", 20, False)
    require(not pack or pack in p.units, "Unknown pack size.")
    factor = p.units.get(pack, 1)
    base = qty * factor
    terms = {}
    if pack:
        terms.update(pack=pack, factor=factor, billed_qty=qty)
    if kind != "purchase":
        require(
            not p.minimum or net >= rounded(base * p.minimum, 1000),
            f"Below minimum selling price for {p.sku}.",
        )
        require(not p.mrp or net + vat <= rounded(base * p.mrp, 1000), f"Above MRP for {p.sku}.")
        if row.get("promotion") == "yes":
            require(
                p.buy and base >= p.buy * 1000 and p.stock and kind in ("sale", "pos", "quote"),
                "Check the promotion and paid quantity.",
            )
            bonus = base // (p.buy * 1000) * p.free * 1000
            terms.update(billed_qty=qty, bonus=bonus)
            base += bonus
    require(0 < base <= LIMIT, "Stock quantity too large.")
    return base, terms


def landed_cost(c, data, info, moves, entries):
    value = amount(data.get("landed"))
    if not value:
        return
    code = field(data, "landed_account", 12)
    require(
        code not in CONTROL and c.account_set.filter(code=code, kind="Expense").exists() and moves,
        "Select a freight or customs expense and stocked items.",
    )
    base = sum(m[2] for m in moves)
    running = allocated = 0
    costs = {}
    for i, (p, q, net) in enumerate(moves):
        running += net
        target = rounded(value * running, base)
        costs[p.id] = target - allocated
        moves[i] = (p, q, net + target - allocated)
        allocated = target
    info.update(landed=value, landed_account=code)
    for row in info["lines"]:
        row["landed"] = costs.get(row["product"], 0)
    entries.extend([("1200", value), (code, -value)])


def reserved(p, warehouse):
    return (
        p.reservation_set.filter(
            warehouse__name=warehouse, status="Active", until__gte=localdate()
        ).aggregate(n=Sum("quantity"))["n"]
        or 0
    )


def reserve(c, data):
    if data["action"] == "release_stock":
        r = fetch(Reservation, c, data.get("id"))
        require(r.status == "Active", "Reservation already closed.")
        r.status = "Released"
        r.save(update_fields=["status"])
        return f"Released reservation #{r.pk}"
    p = fetch(Product, c, data.get("product"))
    party = fetch(Party, c, data.get("party"))
    wh = c.warehouse_set.get(name=data.get("warehouse"))
    until = read_day(data.get("until"))
    qty = amount(data.get("qty"), 1000)
    units, _ = stock(p, localdate(), wh.name)
    require(
        p.stock
        and party.kind == "customer"
        and until >= localdate()
        and 0 < qty <= units - reserved(p, wh.name),
        "Check customer, expiry and available stock.",
    )
    item = Reservation.objects.create(
        company=c, party=party, warehouse=wh, product=p, quantity=qty, until=until
    )
    return f"Reserved {qty / 1000} {p.sku} for {party.name} · #{item.id}"


def apply_reservation(c, doc, data, moves):
    if doc.kind == "reversal":
        c.reservation_set.filter(sale_id=doc.reversal_of_id).update(sale=None, status="Active")
    if data.get("reservation") not in ("0", "", None):
        require(doc.kind in ("sale", "pos"), "Choose a sale for this reservation.")
        r = fetch(Reservation, c, data["reservation"])
        require(
            r.status == "Active"
            and r.until >= localdate()
            and r.party_id == doc.party_id
            and doc.day == localdate()
            and r.warehouse.name == doc.data["warehouse"]
            and any(p.pk == r.product_id and q < 0 for p, q, *_ in moves),
            "Select a current reservation for this customer, warehouse and item.",
        )
        used = min(r.quantity, -next(q for p, q, *_ in moves if p.pk == r.product_id))
        if used < r.quantity:
            r.quantity -= used
            r.save(update_fields=["quantity"])
            r = Reservation(
                company=c,
                product=r.product,
                warehouse=r.warehouse,
                party=r.party,
                until=r.until,
                quantity=used,
            )
        doc.data.update(held_qty=used, reservation=int(data["reservation"]))
        doc.save(update_fields=["data"])
        r.sale = doc
        r.status = "Fulfilled"
        r.save()
    withdrawals = {}
    for p, q, _, *loc in moves:
        if q < 0:
            warehouse = loc[0] if loc else doc.data["warehouse"]
            withdrawals[p, warehouse] = withdrawals.get((p, warehouse), 0) + q
    for (p, warehouse), q in withdrawals.items():
        hold = reserved(p, warehouse)
        if hold:
            units, _ = stock(p, doc.day, warehouse)
            require(units + q >= hold, "Reserved stock. Release or fulfill the reservation first.")


def work_in_progress(c, data, day, kind, warehouse, accounts):
    from .adjustments import issue
    from .engine import lines

    accounts["WIP"], _ = Account.objects.get_or_create(
        company=c, code="WIP", defaults={"name": "Work in progress", "kind": "Asset"}
    )
    if kind == "wip_start":
        output = fetch(Product, c, data.get("output"))
        qty = amount(data.get("outputQty"), 1000)
        require(
            output.stock
            and qty
            and (output.tracking != "serial" or (qty % 1000 == 0 and qty <= 200000)),
            "Choose a stocked output and quantity. Use up to 200 whole units for serials.",
        )
        moves = []
        seen = {output.pk}
        for row in lines(data):
            q = amount(row.get("qty"), 1000)
            p, v = issue(c, row.get("product"), q, day, warehouse)
            require(p.pk not in seen, "Use distinct materials.")
            seen.add(p.pk)
            moves.append((p, -q, -v))
        total = -sum(m[2] for m in moves)
        return (
            total,
            moves,
            [("WIP", total), ("1200", -total)],
            dict(output=output.pk, qty=qty, warehouse=warehouse),
        )
    job = fetch(Job, c, data.get("job"))
    require(
        not job.finish_id and not hasattr(job.start, "reversal") and job.start.day <= day,
        "Choose an unfinished production job.",
    )
    require(
        not c.document_set.filter(
            kind="wip_finish", data__job=job.pk, reversal__day__gt=day
        ).exists(),
        "Use the latest reversal date or later.",
    )
    stock(job.output, day, warehouse)
    overhead = amount(data.get("overhead"))
    total = job.start.total + overhead
    entries = [("1200", total), ("WIP", -job.start.total)]
    if overhead:
        code = field(data, "overhead_account", 12)
        require(
            code not in CONTROL and code in accounts and accounts[code].kind == "Expense",
            "Select overhead expense.",
        )
        entries.append((code, -overhead))
    return (
        total,
        [(job.output, job.quantity, total)],
        entries,
        dict(job=job.pk, warehouse=warehouse, overhead=overhead),
    )


def record_job(c, doc):
    if doc.kind == "wip_start":
        Job.objects.create(
            company=c,
            start=doc,
            name=doc.memo,
            quantity=doc.data["qty"],
            output_id=doc.data["output"],
        )
    if doc.kind == "wip_finish":
        c.job_set.filter(pk=doc.data["job"]).update(finish=doc)
    if doc.kind == "reversal":
        require(
            not c.job_set.filter(start=doc.reversal_of, finish__isnull=False).exists(),
            "Reverse finished production first.",
        )
        c.job_set.filter(finish=doc.reversal_of).update(finish=None)


def material_plan(m, data):
    """Read-only BOM check. Stock, reservations and cost are checked again at posting."""
    from django.db.models import Max

    from .models import Movement, Recipe
    from .periods import revision

    require(
        m.role in ("Owner", "Accountant") and not m.access.get("requests_only"),
        "Production access required.",
    )
    c = m.company
    version = revision(c)
    recipe = fetch(Recipe, c, data.get("recipe"))
    warehouse = field(data, "warehouse", 60)
    require(c.warehouse_set.filter(name=warehouse).exists(), "Choose a warehouse.")
    qty = amount(data.get("outputQty"), 1000)
    require(
        qty > 0 and (recipe.output.tracking != "serial" or qty % 1000 == 0),
        "Choose an output quantity. Use whole units for serials.",
    )
    rows = []
    cost = 0
    ready = True
    day = read_day(data["day"])
    require(
        day <= localdate() and (not c.lock or day > c.lock), "Choose an open date through today."
    )
    ids = [int(pk) for pk in recipe.materials]
    products = c.product_set.in_bulk(ids)
    require(len(ids) == len(products), "Check the recipe materials.")
    stock_rows = {
        pid: (units, value, last)
        for pid, units, value, last in Movement.objects.filter(
            warehouse=warehouse, product_id__in=ids
        )
        .values("product_id")
        .annotate(units=Sum("quantity"), value_total=Sum("value"), last=Max("document__day"))
        .values_list("product_id", "units", "value_total", "last")
    }
    held = dict(
        c.reservation_set.filter(
            warehouse__name=warehouse, product_id__in=ids, status="Active", until__gte=localdate()
        )
        .values("product_id")
        .annotate(units=Sum("quantity"))
        .values_list("product_id", "units")
    )
    for pk, basis in recipe.materials.items():
        p = products[int(pk)]
        units, value, last = stock_rows.get(p.id, (0, 0, None))
        require(not last or last <= day, f"{p.sku} has later stock activity. Use a later date.")
        hold = held.get(p.id, 0)
        need = rounded(qty * basis, recipe.quantity)
        require(0 < need <= LIMIT, "Adjust output for the quantity precision of each material.")
        require(p.tracking != "serial" or need % 1000 == 0, f"Use whole units for {p.sku}.")
        shortage = max(0, need + hold - units)
        line_cost = None if shortage else issue_cost(p, warehouse, units, value, need)
        ready = ready and bool(line_cost)
        cost += line_cost or 0
        rows.append([p.sku, p.name, p.unit, need, units, hold, shortage, line_cost])
    require(revision(c) == version, "Stock changed. Check again.")
    return dict(rows=rows, cost=cost + amount(data.get("overhead")) if ready else None)
