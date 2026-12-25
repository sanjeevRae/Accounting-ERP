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

HEADERS = "id day kind total vat party due cash warehouse pricing memo sku qty price discount account debit credit against amount lot manufactured expiry".split()
SALT = "khata.history.v1"


def parse(text):
    try:
        names, reader = reader_for(text)
        require(names == HEADERS, "Use the history template and preserve its column order.")
        rows = []
        for n, row in enumerate(reader, 2):
            require(
                len(row) == len(names) and n <= 501, f"Check columns on row {n}. Limit 500 lines."
            )
            rows.append(dict(zip(names, [cell.strip() for cell in row])))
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
                kind in ("journal", "sale", "purchase", "receipt", "payment", "pos"),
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
            if kind != "journal":
                party = parties.get(head["party"])
                require(party or (kind == "pos" and not head["party"]), "Unknown contact.")
                if party:
                    payload["party"] = party.pk
            if kind in ("payment", "receipt", "pos"):
                payload["cash"] = head["cash"]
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
            for row in block:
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
                    key = line.pop("against").upper()
                    target = (
                        seen.get(key)
                        or c.sourcevoucher_set.filter(reference=key)
                        .values_list("document_id", flat=True)
                        .first()
                    )
                    require(target, "Unknown original invoice ID.")
                    line["invoice"] = target
                payload["lines"].append(line)
            doc = post(c, user, kind, payload, approved=True)
            require(
                doc.total == number(head, "total") and doc.tax == number(head, "vat"),
                "Source total or VAT differs from calculated amount.",
            )
            doc.data["source_id"] = raw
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
