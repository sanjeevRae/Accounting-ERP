"""Operational records share the authenticated company lock and event log."""

import base64
import csv
import hashlib
from decimal import Decimal
from io import StringIO
from uuid import uuid4

from django.db.models import Q
from django.utils.timezone import localdate, now

from .engine import amount, fetch, field, lines, post, read_day, require, rounded, vat_rate
from .models import (
    Document,
    Entry,
    Evidence,
    Lead,
    Order,
    Party,
    Product,
    Project,
    Recipe,
    Shift,
    Statement,
    Warehouse,
)

operations = {
    "recipe",
    "match_exact",
    "warehouse",
    "project",
    "lead",
    "stage",
    "order",
    "review",
    "fulfill",
    "goods_note",
    "match_note",
    "policy",
    "statement",
    "match",
    "group_match",
    "unmatch",
    "open_shift",
    "close_shift",
    "evidence",
}


def fulfill_order(c, user, o, data):
    require(
        o.status in ("Approved", "Partial") and not o.voucher_id, "Select an open approved order."
    )
    day = read_day(data.get("day"))
    require(day >= o.day, "Fulfillment precedes order.")
    require(
        not c.document_set.filter(
            Q(data__order=o.id) | Q(data__dispatch_order=o.id), reversal__day__gt=day
        ).exists(),
        "Use a date on or after the latest order reversal.",
    )
    previous = c.document_set.filter(data__order=o.id, reversal__isnull=True)
    require(not previous.filter(day__gt=day).exists(), "Use chronological delivery dates.")
    delivered = {}
    for doc in previous:
        for row in doc.data["lines"]:
            pid = row["product"]
            delivered[pid] = delivered.get(pid, 0) + row["qty"]
    stage = data["action"] == "goods_note"
    matched = data["action"] == "match_note"
    billed = {d.data.get("note") for d in previous}
    notes = [
        d
        for d in c.document_set.filter(data__dispatch_order=o.pk, reversal__isnull=True).order_by(
            "pk"
        )
        if d.pk not in billed
    ]
    # Cumulative price and VAT rounding follows physical delivery sequence.
    # Count every unbilled shipment when reserving new quantities, but only
    # previously invoiced quantities when pricing the next invoice.
    if stage:
        for note in notes:
            require(note.day <= day, "Use chronological delivery dates.")
            for row in note.data["order_lines"]:
                pid = row["product"]
                delivered[pid] = delivered.get(pid, 0) + row["qty"]
    else:
        require(
            matched == bool(notes), "Invoice the outstanding goods note first, or reload orders."
        )
    pending = notes[0] if matched else None
    requested = data.get("deliver")
    if pending:
        require(
            str(pending.pk) == str(data.get("note"))
            and pending.day <= day
            and not c.document_set.filter(data__note=pending.pk, reversal__day__gt=day).exists(),
            "Check the goods note and latest reversal dates.",
        )
        requested = {
            str(line["product"]): str(Decimal(line["qty"]) / 1000)
            for line in pending.data["order_lines"]
        }
        require(
            amount(data.get("bill_total")) == pending.data["gross"]
            and amount(data.get("bill_vat")) == pending.data["expected_tax"],
            "Bill total or VAT differs from the order and goods note.",
        )
    require(requested is None or isinstance(requested, dict), "Check the delivery quantities.")
    approved = {str(line["product"]) for line in o.details["lines"]}
    require(requested is None or requested.keys() <= approved, "Choose only approved items.")
    selected = []
    complete = True
    for line in o.details["lines"]:
        pid = line["product"]
        done = delivered.get(pid, 0)
        remaining = amount(line["qty"], 1000) - done
        q = remaining if requested is None else amount(requested.get(str(pid)), 1000)
        require(q <= remaining, "Delivery exceeds the remaining order quantity.")
        complete &= q == remaining
        if q:
            selected.append(
                {
                    **line,
                    **{k: data.get(f"{k}_{pid}", "") for k in ("lot", "manufactured", "expiry")},
                    "qty": str(Decimal(q) / 1000),
                    "prior_qty": done,
                }
            )
    require(selected, "Enter a delivery quantity.")
    kind = "purchase" if o.party.kind == "supplier" else "sale"
    payload = {k: data.get(k, "") for k in ("day", "due", "reference", "warehouse", "project")}
    payload.update(o.details, party=o.party_id)
    payload["lines"] = selected
    if stage:
        payload["due"] = str(day)
        payload["memo"] = field(data, "memo", 250)
    if pending:
        payload["warehouse"] = pending.data["warehouse"]
        payload["project"] = pending.data.get("project")
    doc = post(c, user, kind, payload, order=o, delivery=stage, note=pending)
    if stage:
        return doc
    if complete:
        require(
            sum(previous.values_list("total", flat=True)) == o.details["total"],
            "Invoice total differs from the approved amount.",
        )
        o.voucher = doc
    o.status = "Fulfilled" if complete else "Partial"
    o.save()
    return doc


def group_match(c, data):
    def selection(key):
        ids = data.get(key)
        require(
            isinstance(ids, list)
            and 1 <= len(ids) <= 100
            and all(type(pk) is int and 0 < pk < 2**53 for pk in ids)
            and len(set(ids)) == len(ids),
            "Choose 1–100 distinct records on each side.",
        )
        return ids

    line_ids, entry_ids = selection("statements"), selection("entries")
    lines = c.statement_set.filter(pk__in=line_ids, entry=None, match_group=None)
    amounts = list(lines.values_list("bank", "day", "amount"))
    require(len(amounts) == len(line_ids), "Statement selection changed. Refresh and retry.")
    bank, day, first = amounts[0]
    require(not c.lock or day > c.lock, "Locked bank period.")
    require(
        all(b == bank and d == day and v * first > 0 for b, d, v in amounts),
        "Select one bank, statement date and direction.",
    )
    entries = Entry.objects.filter(
        document__company=c,
        account__company=c,
        account__book="bank",
        account__code=bank,
        document__day__lte=day,
        cleared=None,
        match_group=None,
        pk__in=entry_ids,
    )
    values = list(entries.values_list("amount", flat=True))
    total = sum(v for _, _, v in amounts)
    require(
        len(values) == len(entry_ids)
        and all(v * first > 0 for v in values)
        and sum(values) == total,
        "Select open entries in the same direction with equal totals through the statement date.",
    )
    group = uuid4()
    lines.update(match_group=group)
    entries.update(cleared=day, match_group=group)
    message = f"Matched bank {bank} · {day} · {len(amounts)} lines to {len(values)} entries · NPR {total / 100:,.2f} · {group}"
    return message, {"group": str(group), "entries": entry_ids, "statements": line_ids}


def operate(c, user, role, action, data):
    result = {}
    if action == "match_exact":
        matches = lines(data)
        for pair in matches:
            line = fetch(Statement, c, pair.get("id"))
            candidates = Entry.objects.filter(
                document__company=c,
                account__code=line.bank,
                account__book="bank",
                document__day=line.day,
                amount=line.amount,
                cleared=None,
            )
            unique = c.statement_set.filter(
                bank=line.bank, day=line.day, amount=line.amount, entry=None, match_group=None
            )
            require(
                unique.count() == 1
                and candidates.count() == 1
                and candidates.get().pk == pair.get("entry"),
                "Bank matches changed. Review again.",
            )
            operate(c, user, role, "match", pair)
        msg = (
            f"Matched {len(matches)} bank lines · " + ", ".join(str(p["id"]) for p in matches)[:420]
        )
    elif action == "recipe":
        require(role == "Owner", "Only owners manage bills of materials.")
        output = fetch(Product, c, data.get("output"))
        qty = amount(data.get("outputQty"), 1000)
        require(
            output.stock and qty and (output.tracking != "serial" or qty % 1000 == 0),
            "Choose a finished stock item and quantity. Use whole units for serials.",
        )
        materials = {}
        for r in lines(data):
            p = fetch(Product, c, r.get("product"))
            units = amount(r.get("qty"), 1000)
            require(
                p.stock
                and (p.tracking != "serial" or units % 1000 == 0)
                and p != output
                and str(p.pk) not in materials
                and units,
                "Choose distinct stocked materials and positive quantities. Use whole units for serials.",
            )
            materials[str(p.pk)] = units
        version = output.recipe_set.count() + 1
        recipe = Recipe.objects.create(
            company=c, output=output, version=version, quantity=qty, materials=materials
        )
        msg = f"Bill of materials · {output.sku} · version {version}"
        result["id"] = recipe.pk
    elif action == "warehouse":
        name = field(data, "name", 60)
        require(not c.warehouse_set.filter(name__iexact=name).exists(), "Duplicate warehouse.")
        Warehouse.objects.create(company=c, name=name)
        msg = "Opened warehouse " + name
    elif action == "project":
        project = Project.objects.create(
            company=c, name=field(data, "name", 100), budget=amount(data.get("budget"))
        )
        msg = "Created project " + project.name
    elif action == "lead":
        lead = Lead.objects.create(
            company=c,
            name=field(data, "name", 120),
            contact=field(data, "contact", 120),
            value=amount(data.get("value")),
            follow_up=read_day(data.get("follow_up")),
        )
        msg = "Added lead " + lead.name
    elif action == "stage":
        lead = fetch(Lead, c, data.get("id"))
        stage = data.get("stage")
        require(
            stage in ("Qualified", "Proposal", "Won", "Lost") and lead.stage not in ("Won", "Lost"),
            "Invalid pipeline change.",
        )
        if stage == "Won":
            lead.customer = Party.objects.create(
                company=c, name=lead.name, contact=lead.contact, kind="customer"
            )
        lead.stage = stage
        lead.save()
        msg = f"{lead.name} → {stage}"
    elif action == "policy":
        c.require_po = data.get("require_po") == "yes"
        c.save(update_fields=["require_po"])
        msg = f"Require approved purchase orders → {c.require_po}"
    elif action == "order":
        party = fetch(Party, c, data.get("party"))
        day = read_day(data.get("day"))
        require(day <= localdate(), "Order date must be through today.")
        percentage = vat_rate(c, day, data)
        pricing = data.get("pricing", "exclusive")
        require(pricing in ("exclusive", "inclusive"), "Check pricing.")
        rows = []
        seen = set()
        total = 0
        for row in lines(data):
            p = fetch(Product, c, row.get("product"))
            price = amount(row.get("price"))
            qty = amount(row.get("qty"), 1000)
            require(
                p.pk not in seen and qty > 0 and price > 0,
                "Use positive quantities, prices and distinct items.",
            )
            seen.add(p.pk)
            net = rounded(price * qty, 1000)
            require(net > 0, "Order amount is too small.")
            total += net + (
                rounded(net * percentage, 10000) if p.taxable and pricing == "exclusive" else 0
            )
            rows.append(dict(product=p.pk, qty=str(row["qty"]), price=str(row["price"])))
        details = dict(
            lines=rows,
            expected_vat=percentage,
            pricing=pricing,
            total=total,
            memo=field(data, "memo", 350, False),
        )
        o = Order.objects.create(company=c, party=party, author=user, day=day, details=details)
        msg = f"Submitted order #{o.pk} for review"
        result["id"] = o.pk
    elif action == "review":
        o = fetch(Order, c, data.get("id"))
        status = data.get("status")
        require(
            o.status == "Pending" and status in ("Approved", "Rejected"),
            "Order has already been reviewed or the decision is invalid.",
        )
        require(o.author_id != user.pk, "A different owner or accountant must review this order.")
        o.status = status
        o.reviewer = user
        o.save()
        msg = f"{status} order #{o.pk}"
    elif action in ("fulfill", "goods_note", "match_note"):
        o = fetch(Order, c, data.get("id"))
        doc = fulfill_order(c, user, o, data)
        result["doc"] = doc.pk
        msg = f"Order #{o.pk} · {o.status} → {doc.number}"
    elif action == "statement":
        bank = data.get("bank", "1010")
        require(c.account_set.filter(code=bank, book="bank").exists(), "Select a bank account.")
        reader = csv.DictReader(StringIO(field(data, "csv", 500000).lstrip("\ufeff")))
        require(
            reader.fieldnames
            in (["date", "reference", "amount"], ["date", "reference", "debit", "credit"]),
            "Use date,reference,amount or date,reference,debit,credit as the first row.",
        )
        batch = []
        for row in reader:
            require(
                None not in row and None not in row.values() and len(batch) < 2000,
                "Check statement columns and limit to 2,000 lines.",
            )
            day = read_day(row["date"])
            if "amount" in row:
                raw = field(row, "amount", 30)
                value = -amount(raw[1:]) if raw.startswith("-") else amount(raw)
            else:
                debit, credit = (amount(field(row, col, 30, False)) for col in ("debit", "credit"))
                require(
                    bool(debit) != bool(credit), "Enter either a debit or a credit on each line."
                )
                value = credit - debit
            require(
                value and day <= localdate() and (not c.lock or day > c.lock),
                "Invalid statement amount or date.",
            )
            batch.append(
                Statement(
                    company=c,
                    bank=bank,
                    day=day,
                    reference=field(row, "reference", 100),
                    amount=value,
                )
            )
        require(batch, "No statement lines.")
        Statement.objects.bulk_create(batch)
        msg = f"Imported {len(batch)} bank lines"
    elif action == "group_match":
        return group_match(c, data)
    elif action in ("match", "unmatch"):
        line = fetch(Statement, c, data.get("id"))
        if line.match_group or data.get("group"):
            require(
                action == "unmatch"
                and line.match_group
                and str(line.match_group) == data.get("group"),
                "Match changed. Refresh and check the entire group.",
            )
            require(not c.lock or line.day > c.lock, "Locked bank period.")
            c.statement_set.filter(match_group=line.match_group).update(match_group=None)
            Entry.objects.filter(document__company=c, match_group=line.match_group).update(
                cleared=None, match_group=None
            )
            return f"Unmatched bank {line.bank} · {line.match_group}", {}
        if action == "match":
            require(not line.entry_id, "Statement already matched.")
            entry = Entry.objects.get(
                document__company=c,
                account__code=line.bank,
                account__book="bank",
                id=data.get("entry"),
                cleared=None,
            )
            require(
                line.amount == entry.amount and entry.document.day <= line.day,
                "Choose an equal bank amount dated by the statement date.",
            )
            line.entry = entry
            entry.cleared = line.day
        else:
            require(line.entry_id, "No match to undo.")
            entry = line.entry
            entry.cleared = None
            line.entry = None
        require(not c.lock or line.day > c.lock, "Locked bank period.")
        entry.save(update_fields=["cleared"])
        line.save()
        msg = f"{action.title()} {line.reference} · {entry.document.number}"
    elif action == "open_shift":
        require(
            not c.shift_set.filter(cashier=user, ended=None).exists(),
            "Your register is already open.",
        )
        shift = Shift.objects.create(company=c, cashier=user, opening=amount(data.get("opening")))
        msg = f"Opened shift #{shift.pk}"
    elif action == "close_shift":
        shift = c.shift_set.get(cashier=user, ended=None)
        if "expected_shift" in data:
            require(
                str(shift.pk) == str(data["expected_shift"]),
                "Register changed. Refresh and recount.",
            )
        shift.counted = amount(field(data, "counted", 30))
        counts = {
            str(n): amount(data.get(f"note_{n}"), 1) for n in (1000, 500, 100, 50, 20, 10, 5, 2, 1)
        }
        if any(counts.values()):
            require(
                sum(int(n) * v * 100 for n, v in counts.items()) == shift.counted,
                "Denominations differ from the counted amount.",
            )
            shift.denominations = counts
        shift.expected = expected_cash(shift)
        require(shift.expected >= 0, "Check cash refunds before closing.")
        if "expected_drawer" in data:
            require(
                amount(data["expected_drawer"]) == shift.expected,
                "Cash changed. Refresh and recount.",
            )
        shift.ended = now()
        shift.save()
        msg = f"Closed shift #{shift.pk}, variance NPR {(shift.counted - shift.expected) / 100:.2f}"
    elif action == "evidence":
        doc = fetch(Document, c, data.get("id"))
        require(
            role == "Owner"
            or (
                doc.kind not in ("payroll", "staff_advance")
                and (
                    not doc.reversal_of_id
                    or doc.reversal_of.kind not in ("payroll", "staff_advance")
                )
            ),
            "Payroll is restricted.",
        )
        name = field(data, "filename", 120)
        content = base64.b64decode(field(data, "content", 3000000), validate=True)
        types = {
            ".pdf": b"%PDF-",
            ".png": b"\x89PNG\r\n\x1a\n",
            ".jpg": b"\xff\xd8\xff",
            ".jpeg": b"\xff\xd8\xff",
        }
        require(
            len(content) <= 2000000
            and any(
                name.lower().endswith(ext) and content.startswith(sig) for ext, sig in types.items()
            ),
            "Attach a PDF, JPG or PNG up to 2 MB.",
        )
        from .security import scan

        scan(content)
        Evidence.objects.create(
            company=c,
            document=doc,
            name=name,
            content=content,
            digest=hashlib.sha256(content).hexdigest(),
        )
        msg = f"Attached evidence to {doc.number}"
    return msg, result


def expected_cash(shift):
    from django.db.models import Sum

    return (
        shift.opening
        + Entry.objects.filter(
            document__company_id=shift.company_id,
            document__data__shift=shift.pk,
            document__reversal__isnull=True,
            account__book="cash",
        ).aggregate(value=Sum("amount", default=0))["value"]
    )
