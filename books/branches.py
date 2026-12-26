"""Paired bank advances. Both books are locked in company order by execute()."""

import re

from django.db.models import Q, Sum

from .engine import amount, fetch, field, post, read_day, require
from .models import Account, Company, Document, Event, book_memberships

ACTIONS = {"branch_transfer", "branch_repay", "branch_reverse"}
DUE = {"BRREC": ("Asset", "Interbranch receivable"), "BRPAY": ("Liability", "Interbranch payable")}


def owned(user):
    return book_memberships(user).filter(role="Owner")


def banks(user, cid):
    ids = owned(user).values_list("company_id", flat=True)
    require(int(cid) in ids, "Only owners can transfer between branches.")
    return list(
        Account.objects.filter(company_id__in=ids, book="bank")
        .order_by("company_id", "code")
        .values("company_id", "company__name", "code", "name", "company__review_journals")
    )


def lock(user, cid, data):
    peer = int(data["peer"])
    ids = {int(cid), peer}

    def check():
        require(
            len(ids) == 2 and owned(user).filter(company_id__in=ids).count() == 2,
            "Owner access required in both companies.",
        )

    check()
    companies = {
        c.pk: c for c in Company.objects.select_for_update().filter(pk__in=ids).order_by("pk")
    }
    check()
    return companies[int(cid)], companies[peer]


def matching(doc):
    terms = doc.data["branch"]
    link = Event.objects.get(company_id=terms["peer"], key=terms["pair"])
    return Document.objects.get(
        pk=link.result["doc"], company_id=terms["peer"], data__branch__pair=terms["pair"]
    )


def transfer(user, c, peer, data, key, digest):
    action = data["action"]
    day = read_day(data["day"])
    reason = field(data, "memo", 150)
    reverse = action == "branch_reverse"
    if not reverse:
        require(
            not c.review_journals and not peer.review_journals,
            "Paired transfers are unavailable under journal review. Use reviewed journals.",
        )
    local = remote = None
    root = ""
    if action != "branch_transfer":
        local = fetch(Document, c, data.get("original"))
        terms = local.data.get("branch")
        require(
            terms
            and local.kind == "journal"
            and terms["peer"] == peer.pk
            and not hasattr(local, "reversal"),
            "Select an active transfer in these companies.",
        )
        remote = matching(local)
        require(
            remote.data["branch"]["peer"] == c.pk
            and remote.total == local.total
            and not hasattr(remote, "reversal")
            and local.day == remote.day <= day,
            "Check the corresponding transfer and date.",
        )
        if not terms["root"]:
            require(
                not c.document_set.filter(kind="journal", data__branch__root=terms["pair"])
                .filter(Q(reversal__isnull=True) | Q(reversal__day__gt=day))
                .exists(),
                "Check repayment and reversal dates. This advance may already be settled.",
            )
        if not reverse:
            require(not terms["root"], "Only an advance can be repaid.")
            root = terms["pair"]
        total = local.total
        debit = terms["code"]
    else:
        debit = "BRREC"
        total = amount(data["amount"])
    ref = field(data, "reference", 60).upper()
    require(
        re.fullmatch(r"[A-Z0-9][A-Z0-9 ./_-]{0,59}", ref),
        "Use a bank reference with letters A to Z, numbers, spaces, dots, slashes, hyphens or underscores.",
    )
    for book in (c, peer):
        require(
            not book.document_set.filter(data__branch__reference=ref).exists(),
            "Use a new bank reference for each transfer or correction.",
        )
    memo = f"Branch {'correction' if reverse else 'repayment' if root else 'advance'} · {ref} · {reason}"

    def record(book, counterpart, code, bank, original):
        terms = dict(pair=str(key), peer=counterpart.pk, reference=ref, code=code, root=root)
        payload = dict(day=str(day), memo=memo)
        if reverse:
            payload["original"] = original.pk
            terms["undo"] = original.data["branch"]["pair"]
            return post(book, user, "reversal", payload, branch=terms)
        kind, name = DUE[code]
        a, _ = book.account_set.get_or_create(code=code, defaults=dict(kind=kind, name=name))
        require(
            (a.kind, a.name, a.book) == (kind, name, ""), "Check the interbranch control ledger."
        )
        require(
            book.account_set.filter(book="bank", code=bank).exists(),
            "Choose a bank for each branch.",
        )
        payload.update(cash=bank, amount=total)
        return post(book, user, "journal", payload, branch=terms)

    a = record(c, peer, debit, data.get("bank"), local)
    b = record(peer, c, "BRPAY" if debit == "BRREC" else "BRREC", data.get("peer_bank"), remote)
    Event.objects.create(
        company=peer,
        user=user,
        message=f"Paired {b.number} · {ref}",
        key=key,
        digest=digest,
        result=dict(doc=b.pk, branch_pair=str(key), mirror=a.pk),
    )
    return f"Paired {a.number} · {ref}", dict(doc=a.pk, branch_pair=str(key), mirror=b.pk)


def eliminate(entries, cols, ids, start, before):
    """Eliminate the internal position at each cutoff, including prior-period advances."""
    if len(ids) < 2 or not set(DUE).intersection(cols):
        return []
    internal = entries.filter(account__code__in=DUE, document__data__branch__peer__in=ids)
    amounts = {
        r["account__code"]: r
        for r in internal.values("account__code").annotate(
            closing=Sum("amount"),
            current=Sum("amount", filter=Q(document__day__gte=start), default=0),
            prior=Sum(
                "amount", filter=Q(document__day__gte=before, document__day__lt=start), default=0
            ),
        )
    }
    if not amounts:
        return []
    require(amounts.keys() == DUE.keys(), "Check both sides of branch transfers.")
    for key in ("closing", "current", "prior"):
        require(amounts["BRREC"][key] == -amounts["BRPAY"][key], "Unbalanced interbranch accounts.")
        for code in DUE:
            cols[code][key] -= amounts[code][key]
    for code in DUE:
        cols[code]["eliminated"] = -amounts[code]["current"]
    return [
        dict(
            debit="BRPAY",
            credit="BRREC",
            amount=amounts["BRREC"]["closing"],
            memo="Automatic · outstanding advances at close",
        )
    ]
