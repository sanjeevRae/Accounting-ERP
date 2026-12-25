"""Replay a bounded export through the regular posting service with a rollback preview."""

import csv
import hashlib
import json
from itertools import groupby

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Sum

from .cutover import dated, number
from .engine import post, require
from .import_files import reader_for
from .models import Company, SourceVoucher

LEGACY = "id day kind total vat party due cash warehouse pricing memo sku qty price discount account debit credit against amount lot manufactured expiry".split()
HEADERS = (
    LEGACY + "tds destination purpose offset life residual advance currency fx_rate actual".split()
)
SALT = "khata.history.v1"
EXTRA = {
    "advance": "",
    "apply": "against advance",
    "credit": "sku qty lot against",
    "debit": "sku qty lot against",
    "writeoff": "account against",
    "expense": "account tds",
    "funds": "destination purpose",
    "tax_payment": "purpose offset",
    "asset": "life residual",
    "depreciation": "against",
    "transfer": "sku qty destination",
    "disposal": "against amount",
}


def target_id(c, seen, key, party=None):
    ref = key.upper()
    target = (
        seen.get(ref)
        or c.sourcevoucher_set.filter(reference=ref).values_list("document_id", flat=True).first()
    )
    if party and key:
        opening = (
            c.document_set.filter(
                party=party,
                data__migration__isnull=False,
                data__reference=key,
                reversal__isnull=True,
            )
            .values_list("id", flat=True)
            .first()
        )
        require(not (target and opening), "Ambiguous invoice ID across opening and history.")
        target = target or opening
    require(target, "Unknown original invoice ID.")
    return target


def extra_payload(c, seen, kind, row, items, party):
    allowed = EXTRA[kind].split()
    require(
        not any(row[k] for k in HEADERS[11:] if k not in allowed), "Unexpected details on voucher."
    )
    fields = {k: row[k] for k in allowed}
    total = number(row, "total")
    if "sku" in fields:
        item = items.get(fields.pop("sku").upper())
        require(item, "Unknown SKU.")
        fields["product"] = item.pk
    if "against" in fields:
        name = {
            "apply": "invoice",
            "writeoff": "invoice",
            "depreciation": "asset",
            "disposal": "asset",
        }.get(kind, "against")
        fields[name] = target_id(c, seen, fields.pop("against"), party)
    if kind == "apply":
        fields["advance"] = target_id(c, seen, fields["advance"], party)
    if kind == "transfer":
        fields.update(target=fields.pop("destination"), warehouse=row["warehouse"] or "Main")
    elif kind == "expense":
        fields.update(pricing=row["pricing"] or "none", reference=row["id"])
        if fields["pricing"] == "exclusive":
            total -= number(row, "vat")
    elif kind == "tax_payment":
        total -= number(row, "offset", blank=True)
    if kind != "disposal":
        fields["amount"] = f"{total // 100}.{total % 100:02d}"
    return fields


def parse(text):
    try:
        names, reader = reader_for(text)
        require(
            names in (HEADERS, LEGACY), "Use the history template and preserve its column order."
        )
        rows = []
        for n, row in enumerate(reader, 2):
            require(
                len(row) == len(names) and n <= 501, f"Check columns on row {n}. Limit 500 lines."
            )
            rows.append(
                {**dict.fromkeys(HEADERS, ""), **dict(zip(names, [cell.strip() for cell in row]))}
            )
    except csv.Error:
        raise ValueError("Invalid delimited file.")
    require(rows, "No voucher lines.")
    return rows


def replay(c, user, data):
    require(not settings.DEMO, "Use a private installation.")
    rows = parse(data["text"])
    parties = {p.name: p for p in c.party_set.filter(name__in={r["party"] for r in rows})}
    items = {p.sku: p for p in c.product_set.filter(sku__in={r["sku"].upper() for r in rows})}
    refs = {r["id"].upper() for r in rows}
    require(len(refs) <= 100, "Limit each file to 100 vouchers.")
    require(
        not c.sourcevoucher_set.filter(reference__in=refs).exists(),
        "Source voucher already imported.",
    )
    require(not c.shift_set.filter(ended=None).exists(), "Close cash registers before replay.")
    latest = c.document_set.order_by("-day").first()
    last = latest.day if latest else None
    opening = c.document_set.filter(data__migration__isnull=False).order_by("-day").first()
    seen = {}
    report = []
    for raw, group in groupby(rows, key=lambda r: r["id"]):
        ref = raw.upper()
        block = list(group)
        head = block[0]
        kind = head["kind"]
        try:
            require(0 < len(ref) <= 100 and ref not in seen, "Group rows by distinct voucher ID.")
            require(
                kind in ("journal", "sale", "purchase", "receipt", "payment", "pos")
                or kind in EXTRA,
                "Unsupported voucher type.",
            )
            day = dated(head, "day")
            require(not last or day >= last, "Replay in date order after existing entries.")
            require(not opening or day > opening.day, "History overlaps opening balances.")
            last = day
            require(
                all(all(r[k] == head[k] for k in HEADERS[:11]) for r in block),
                "Repeat identical voucher details on each line.",
            )
            payload = dict(day=str(day), memo=head["memo"], lines=[])
            party = parties.get(head["party"])
            if kind in (
                "sale",
                "purchase",
                "pos",
                "payment",
                "receipt",
                "advance",
                "apply",
                "writeoff",
                "credit",
                "debit",
            ):
                require(party or (kind == "pos" and not head["party"]), "Unknown contact.")
                if party:
                    payload["party"] = party.pk
            elif head["party"]:
                raise ValueError("Unexpected party on voucher.")
            if kind in (
                "payment",
                "receipt",
                "pos",
                "advance",
                "credit",
                "debit",
                "funds",
                "tax_payment",
                "expense",
                "asset",
                "disposal",
            ):
                require(head["cash"], "Enter the cash or bank ledger.")
                payload["cash"] = head["cash"]
            else:
                require(not head["cash"], "Unexpected cash or bank account.")
            require(not head["due"] or kind in ("sale", "purchase"), "Unexpected due date.")
            require(
                not head["warehouse"] or kind in ("sale", "purchase", "pos", "transfer"),
                "Unexpected warehouse.",
            )
            require(
                not head["pricing"] or kind in ("sale", "purchase", "pos", "expense"),
                "Unexpected pricing basis.",
            )
            if kind in ("sale", "purchase", "pos"):
                payload.update(
                    warehouse=head["warehouse"] or "Main",
                    pricing=head["pricing"] or "exclusive",
                    due=head["due"],
                    reference=raw,
                )
            allowed = {
                "journal": {"account", "debit", "credit"},
                "receipt": {"against", "amount"},
                "payment": {"against", "amount"},
            }.get(kind, {"sku", "qty", "price", "discount", "lot", "manufactured", "expiry"})
            if kind in ("sale", "purchase"):
                allowed = allowed | {"currency", "fx_rate"}
                currency = head["currency"] or "NPR"
                require(
                    all(
                        r["currency"] == head["currency"] and r["fx_rate"] == head["fx_rate"]
                        for r in block
                    ),
                    "Repeat currency and exchange rate on every invoice line.",
                )
                require(currency != "NPR" or head["fx_rate"] in ("", "1"), "Invalid NPR rate.")
                payload.update(currency=currency, rate=head["fx_rate"])
            if kind in EXTRA:
                require(len(block) == 1, "Use one line for this voucher type.")
                payload.update(extra_payload(c, seen, kind, head, items, party))
            if kind in ("payment", "receipt"):
                allowed = allowed | {"tds", "actual"}
                require(
                    len(block) == 1 or not any(r["actual"] for r in block),
                    "Record exchange differences for one foreign bill at a time.",
                )
                payload["actual"] = head["actual"]
                require(
                    all(r["tds"] == head["tds"] for r in block),
                    "Repeat total withholding on every line.",
                )
                payload["tds"] = head["tds"]
            for row in [] if kind in EXTRA else block:
                require(
                    not any(row[k] for k in HEADERS[11:] if k not in allowed),
                    "Unexpected line fields for this voucher type.",
                )
                line = {k: row[k] for k in allowed}
                if "sku" in line:
                    p = items.get(line.pop("sku").upper())
                    require(p, "Unknown SKU.")
                    require(
                        p.tracking != "none"
                        or not any(line[k] for k in ("lot", "manufactured", "expiry")),
                        "Item does not use stock tracking.",
                    )
                    line["product"] = p.pk
                if "against" in line:
                    line["invoice"] = target_id(c, seen, line.pop("against"), party)
                payload["lines"].append(line)
            doc = post(c, user, kind, payload, approved=True)
            require(
                not party or doc.party_id == party.pk,
                "Source party differs from the original voucher.",
            )
            require(
                doc.total == number(head, "total") and doc.tax == number(head, "vat"),
                "Source total or VAT differs from calculated amount.",
            )
            doc.data["source_id"] = raw
            if data.get("source"):
                doc.data["source_system"] = data["source"]
            doc.save(update_fields=["data"])
            SourceVoucher.objects.create(company=c, reference=ref, document=doc)
            seen[ref] = doc.pk
            report.append([raw, doc.number, str(day), doc.total, doc.tax])
        except ValueError as exc:
            raise ValueError(f"Voucher {raw[:100]} · {exc}") from exc
    from .models import Entry

    movements = list(
        Entry.objects.filter(document_id__in=seen.values())
        .values("account__code")
        .annotate(net=Sum("amount"))
        .order_by("account__code")
    )
    digest = hashlib.sha256(
        json.dumps(
            [c.pk, c.review_journals, c.event_set.count(), data["text"], report, movements],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    return dict(vouchers=report, movements=movements, digest=digest, review=c.review_journals)


@transaction.atomic
def preview(user, data):
    c = Company.objects.select_for_update().get(pk=data["cid"])
    m = c.membership_set.get(user=user, role__in=("Owner", "Accountant"))
    require(not m.access.get("requests_only"), "Import unavailable.")
    report = replay(c, user, data)
    transaction.set_rollback(True)
    if data["action"] == "history_approve":
        require(
            m.role == "Accountant" and report["digest"] == data.get("reviewed"),
            "Review the same file as an accountant.",
        )
    if m.role == "Owner" or data["action"] == "history_approve":
        report["ticket"] = signing.dumps([m.pk, report["digest"]], salt=SALT)
    return report


def commit(c, user, data):
    owner = c.membership_set.get(user=user, role="Owner")
    report = replay(c, user, data)

    def check_ticket(name):
        try:
            member, digest = signing.loads(data.get(name) or "", salt=SALT, max_age=1800)
        except signing.BadSignature:
            raise ValueError("Preview and review codes expire after 30 minutes.")
        require(report["digest"] == digest, "Source or books changed. Preview again.")
        return member

    require(check_ticket("ticket") == owner.pk, "Preview as owner.")
    reviewer = ""
    if c.review_journals:
        member = c.membership_set.exclude(user=user).get(
            pk=check_ticket("approval"), role="Accountant"
        )
        require(not member.access.get("requests_only"), "Reviewer permissions changed.")
        reviewer = " · reviewed by " + member.user.username
    return (
        f"Imported {len(report['vouchers'])} historical vouchers · {report['digest'][:12]}{reviewer}",
        {
            "history": report["digest"],
            "imported": list(
                c.sourcevoucher_set.filter(reference__in=[r[0].upper() for r in report["vouchers"]])
                .order_by("document_id")
                .values_list("document_id", flat=True)
            ),
        },
    )


def undo(c, user, data):
    from .engine import field, read_day
    from .models import Event

    batch = Event.objects.get(company=c, pk=data["id"], result__has_key="imported")
    ids = batch.result["imported"]
    memo = field(data, "memo", 250)
    day = read_day(data["day"])
    require(
        len(ids) == c.sourcevoucher_set.filter(document_id__in=ids).count() and ids,
        "Missing source references.",
    )
    require(
        not c.document_set.filter(pk__in=ids, reversal__isnull=False).exists(),
        "Batch contains reversed documents.",
    )
    reversals = []
    for pk in reversed(ids):
        reversal = post(
            c,
            user,
            "reversal",
            dict(day=str(day), original=pk, memo=f"Import #{batch.pk} · {memo}"),
        )
        reversals.append(reversal.pk)
    return f"Reversed history import #{batch.pk} · {len(ids)} vouchers", {
        "undone": batch.pk,
        "reversals": reversals,
    }
