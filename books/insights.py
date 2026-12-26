"""Financial schedules and audit correspondence. Writes run inside engine.execute."""

from collections import defaultdict
from datetime import timedelta

from django.db.models import F, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce, TruncMonth
from django.utils.timezone import localdate, localtime

from .engine import amount, fetch, field, read_day, require, rounded
from .models import Entry, Party
from .periods import CONTROL_CODES, active, fingerprint, revision, windows
from .review import available, period

OPERATING = ("Income", "Expense")
TASKS = ("Finding", "Request")


def layout(m, data):
    layouts = m.reportlayout_set
    if data["action"] == "delete_layout":
        item = layouts.filter(pk=int(data["layout"])).first()
        require(item, "Report unavailable.")
        pk = item.pk
        item.delete()
        return "Removed a private report layout", {"layout": pk}
    name = field(data, "name", 80)
    require(
        layouts.count() < 20 and not layouts.filter(name__iexact=name).exists(),
        "Use a new name or remove an old layout. Limit 20.",
    )
    codes = dict(m.company.account_set.values_list("code", "kind"))
    sections = []
    labels = set()
    for line in field(data, "sections", 6000).splitlines():
        if not line.strip():
            continue
        label, _, values = line.partition("=")
        label = label.strip()
        selected = [s.strip() for s in values.split(",")]
        require(
            0 < len(label) <= 80 and label.casefold() not in labels,
            "Use a different heading for each section.",
        )
        labels.add(label.casefold())
        require(len({codes.get(k) for k in selected}) <= 1, "Use one ledger type per section.")
        for code in selected:
            require(code in codes, "Check ledger codes. Use each ledger only once.")
            codes.pop(code)
        sections.append([label, selected])
    item = layouts.create(name=name, sections=sections)
    return "Saved a private report layout", {"layout": item.pk}


def comparison(c, start, end, prior, through):
    """Activity excludes closing journals. As-of balances include them."""
    entries = Entry.objects.filter(
        document__company=c, account__company=c, document__day__lte=max(end, through)
    )

    def window(first, last):
        income = Q(account__kind__in=OPERATING)
        return Q(document__day__lte=last) & (
            ~income | (Q(document__day__gte=first) & ~Q(document__kind="year_end"))
        )

    totals = {
        r.pop("account_id"): r
        for r in entries.values("account_id").annotate(
            current=Sum("amount", filter=window(start, end), default=0),
            prior=Sum("amount", filter=window(prior, through), default=0),
            closing=Sum("amount", filter=Q(document__day__lte=end), default=0),
            previous=Sum("amount", filter=Q(document__day__lte=through), default=0),
        )
    }
    rows = []
    retained = [0, 0]
    for a in c.account_set.order_by("kind", "group", "code"):
        v = totals.get(a.id, {})
        if a.kind in OPERATING:
            retained[0] -= v.get("closing", 0)
            retained[1] -= v.get("previous", 0)
        sign = 1 if a.kind in ("Asset", "Expense") else -1
        rows.append(
            dict(
                kind=a.kind,
                group=a.group,
                code=a.code,
                name=a.name,
                current=sign * v.get("current", 0),
                prior=sign * v.get("prior", 0),
            )
        )
    rows.append(
        dict(
            kind="Equity",
            group="",
            code="",
            name="Unclosed earnings",
            current=retained[0],
            prior=retained[1],
        )
    )
    return rows


def trends(c, start, end):
    require(
        (end.year - start.year) * 12 + end.month - start.month < 36,
        "Choose at most 36 calendar months.",
    )
    months = {}
    first = start.replace(day=1)
    while first <= end:
        months[first] = [0, 0]
        first = (first + timedelta(days=32)).replace(day=1)
    lines = Entry.objects.filter(
        document__company=c, document__day__range=(start, end), account__kind__in=OPERATING
    ).exclude(document__kind="year_end")
    for r in (
        lines.annotate(month=TruncMonth("document__day"))
        .values("month", "account__kind")
        .annotate(v=Sum("amount"))
    ):
        if r["account__kind"] == "Income":
            months[r["month"]][0] = -r["v"]
        else:
            months[r["month"]][1] = r["v"]
    return [
        [str(d)[:7], income, expense, income - expense] for d, (income, expense) in months.items()
    ]


def forecast(c, data):
    today = localdate()
    collect = amount(data.get("collect", "100"))
    reserve = amount(data.get("reserve"))
    require(collect <= 10000, "Collection rate must be between 0 and 100%.")
    cash = Entry.objects.filter(
        document__company=c, document__day__lte=today, account__book__in=("bank", "cash")
    ).aggregate(v=Sum("amount", default=0))["v"]
    bills = c.document_set.filter(active(today), kind__in=("sale", "purchase"), day__lte=today)
    paid = Q(settlements__payment__day__lte=today) & (
        Q(settlements__payment__reversal__isnull=True)
        | Q(settlements__payment__reversal__day__gt=today)
    )
    bills = bills.annotate(paid=Sum("settlements__amount", filter=paid, default=0)).filter(
        total__gt=F("paid")
    )
    buckets = [[0, 0, 0] for _ in range(14)]
    for due, value in term_dues(c, today):
        n = min(13, max(0, (read_day(due) - today).days // 7))
        buckets[n][2] += value
    for kind, due, day, total, paid_amount in bills.values_list(
        "kind", "due", "day", "total", "paid"
    ).iterator():
        n = min(13, max(0, ((due or day) - today).days // 7))
        buckets[n][kind == "purchase"] += total - paid_amount
    rows = []
    balance = cash
    for week, (sales, purchases, loans) in enumerate(buckets[:13]):
        receipts = rounded(sales * collect, 10000)
        balance += receipts - purchases - loans
        rows.append(
            [
                today + timedelta(days=7 * week + 6),
                sales,
                receipts,
                purchases,
                loans,
                balance,
                balance - reserve,
            ]
        )
    return dict(opening=cash, rows=rows, later=buckets[13])


def roots(c, end):
    latest = c.workpaper_set.filter(root_id=OuterRef("pk")).order_by("-pk")
    return c.workpaper_set.filter(root=None, end__lte=end).annotate(
        respondent=Subquery(latest.values("author_id")[:1]),
        state=Coalesce(Subquery(latest.values("kind")[:1]), F("kind")),
        version=Coalesce(Subquery(latest.values("id")[:1]), F("id")),
    )


def unresolved(c, end):
    return roots(c, end).filter(kind__in=TASKS).exclude(state="Resolved")


def decisions(m, root):
    if root.kind not in TASKS or root.state == "Resolved":
        return []
    if root.state == "Response":
        return (
            ["Resolved", "Reopened"]
            if m.role in ("Auditor", "Owner") and root.respondent != m.user_id
            else []
        )
    return ["Response"] if m.role in ("Owner", "Accountant") and root.author_id != m.user_id else []


def record(m, data):
    c = m.company
    start, end = windows(m, data)
    kind = field(data, "kind", 16)
    note = field(data, "note", 2000)
    due = party = account = document = root = None
    if data.get("root"):
        root = roots(c, end).filter(pk=int(data["root"])).first()
        require(
            root and root.version == int(data["version"]) and kind in decisions(m, root),
            "Check the latest response and reviewer permissions.",
        )
        start, end = root.start, root.end
    elif kind in TASKS:
        require(m.role in ("Auditor", "Owner"), "Only owners and auditors can open audit tasks.")
        due = read_day(data.get("due"))
        require(due >= end, "Due date precedes period end.")
    elif kind == "Relationship":
        require(m.role in ("Accountant", "Owner"), "Management must declare the relationship.")
        party = fetch(Party, c, data["party"])
    elif kind == "Note":
        account = c.account_set.filter(code=field(data, "code", 12)).first()
        require(account, "Choose a ledger.")
    else:
        raise ValueError("Choose a workpaper type.")
    number = field(data, "number", 30, False)
    if number:
        document = available(m).filter(number=number).first()
        require(document, "Choose a reviewable voucher number in this company.")
    entry = c.workpaper_set.create(
        author=m.user,
        start=start,
        end=end,
        root=root,
        kind=kind,
        note=note,
        due=due,
        party=party,
        account=account,
        document=document,
    )
    return f"Workpaper #{root.pk if root else entry.pk} · {kind}", dict(
        workpaper=entry.pk, evidence_hash=fingerprint(entry)
    )


def relationships(c, start, end):
    # Most recent declaration for each contact for this exact reporting period.
    parties = {}
    for pk, name, note in (
        c.workpaper_set.filter(kind="Relationship", start=start, end=end)
        .order_by("id")
        .values_list("party_id", "party__name", "note")
    ):
        parties[pk] = [name, note, 0, 0, 0, 0]
    if parties:
        lines = Entry.objects.filter(
            document__company=c,
            document__party_id__in=parties,
            document__day__lte=end,
            account__code__in=CONTROL_CODES,
        )
        for r in lines.values("document__party_id").annotate(
            opening=Sum("amount", filter=Q(document__day__lt=start), default=0),
            debit=Sum("amount", filter=Q(document__day__gte=start, amount__gt=0), default=0),
            credit=Sum("amount", filter=Q(document__day__gte=start, amount__lt=0), default=0),
            closing=Sum("amount"),
        ):
            parties[r["document__party_id"]][2:] = [
                r["opening"],
                r["debit"],
                -r["credit"],
                r["closing"],
            ]
    return list(parties.values())


def trail(c, start, end):
    return (
        c.workpaper_set.filter(start=start, end=end)
        .select_related("author", "party", "document", "account")
        .order_by("id")
    )


def papers(m, start, end, data):
    c = m.company
    items = roots(c, end)
    if data.get("open"):
        items = unresolved(c, end)
    else:
        items = items.filter(start=start, end=end)
    if data.get("before"):
        items = items.filter(id__lt=int(data["before"]))
    items = list(items.order_by("-pk")[:31])
    history = defaultdict(list)
    for row in (
        c.workpaper_set.filter(Q(root__in=items[:30]) | Q(pk__in=[i.pk for i in items[:30]]))
        .select_related("author", "account", "party", "document")
        .order_by("id")
    ):
        history[row.root_id or row.pk].append(
            dict(
                kind=row.kind,
                user=row.author.username,
                date=localtime(row.created),
                note=row.note,
                code=row.account.code if row.account else "",
                contact=row.party.name if row.party else "",
                voucher=row.document.number if row.document else "",
                document=row.document_id,
            )
        )
    return dict(
        rows=[
            dict(
                id=r.pk,
                state=r.state,
                version=r.version,
                due=r.due,
                start=r.start,
                end=r.end,
                actions=decisions(m, r),
                history=history[r.pk],
            )
            for r in items[:30]
        ],
        more=items[29].id if len(items) > 30 else None,
    )


def insights(m, data):
    start, end = windows(m, data)
    c = m.company
    version = revision(c)
    report = data.get("report")
    if report == "Forecast":
        result = forecast(c, data)
    elif report == "Monthly":
        result = {"rows": trends(c, start, end)}
    elif report == "Workpapers":
        result = papers(m, start, end, data)
    elif report == "Related parties":
        result = {"rows": relationships(c, start, end)}
    else:
        require(report == "Statements", "Choose a report.")
        prior, through = period(dict(start=data["prior"], end=data["through"]))
        require(through < start, "Comparison period must end before the selected period.")
        result = dict(
            rows=comparison(c, start, end, prior, through),
            layouts=list(m.reportlayout_set.order_by("name").values("id", "name", "sections")),
        )
    require(revision(c) == version, "Books changed. Refresh this report.")
    return result


def term_dues(c, today):
    """Outstanding payments after partial prepayment, payoff and refinancing."""
    live = c.document_set.filter(active(today), day__lte=today)
    paid = defaultdict(int)
    closed = set()
    recast = {}
    for payment in (
        live.filter(kind="loan_payment").order_by("pk").values_list("data", flat=True).iterator()
    ):
        pk = payment["loan"]
        paid[pk] += 1
        if payment.get("payoff"):
            closed.add(pk)
        if payment.get("recast"):
            recast[pk] = (payment["installment"], payment["recast"]["dues"])
    loans = live.filter(kind="loan")
    closed.update(loans.filter(data__has_key="replaces").values_list("data__replaces", flat=True))
    for pk, terms in loans.values_list("pk", "data").iterator():
        if pk in closed:
            continue
        offset, dues = recast.get(pk, (0, terms["dues"]))
        yield from dues[paid[pk] - offset :]


def commission_basis(c, start, end, operator):
    # Use ledger 4000 at posting dates. VAT, rounding and opening balances
    # are booked separately. Attribute each credit to the original seller.
    revenue = Entry.objects.filter(
        account__company=c,
        document__company=c,
        account__code="4000",
        document__day__range=(start, end),
    )
    direct = Q(document__kind__in=("sale", "pos"), document__author_id=operator)
    reversed_sales = Q(
        document__reversal_of__kind__in=("sale", "pos"), document__reversal_of__author_id=operator
    )
    net = -revenue.filter(direct | reversed_sales).aggregate(v=Sum("amount", default=0))["v"]
    returns = defaultdict(int)
    credits = revenue.filter(Q(document__kind="credit") | Q(document__reversal_of__kind="credit"))
    for origin, undo, value in credits.values_list(
        "document__data__against", "document__reversal_of__data__against", "amount"
    ).iterator():
        returns[origin or undo] -= value
    ids = list(returns)
    for i in range(0, len(ids), 500):
        net += sum(
            returns[k]
            for k in c.document_set.filter(pk__in=ids[i : i + 500], author_id=operator).values_list(
                "pk", flat=True
            )
        )
    return net


def commission(m, data):
    from .engine import post

    c = m.company
    start, end = windows(m, data)
    require(c.lock and end <= c.lock, "Select a locked sales period.")
    username = field(data, "operator", 150)
    operator = (
        c.document_set.filter(author__username=username).values_list("author_id", flat=True).first()
    )
    require(operator, "Unknown operator.")
    rate = amount(data["rate"])
    require(0 < rate <= 10000, "Check the commission rate.")
    prior = c.document_set.filter(
        kind="expense",
        data__commission__operator=operator,
        data__commission__start__lte=str(end),
        data__commission__end__gte=str(start),
    )
    require(
        not prior.filter(
            Q(reversal__isnull=True) | Q(reversal__day__gt=read_day(data["day"]))
        ).exists(),
        "Commission already settled for an overlapping period. Check reversal dates.",
    )
    basis = commission_basis(c, start, end, operator)
    total = rounded(basis * rate, 10000)
    require(
        total > 0 and amount(data["amount"]) == total,
        "Check the commission against locked net sales.",
    )
    details = dict(
        operator=operator, username=username, start=str(start), end=str(end), basis=basis, rate=rate
    )
    payload = {
        k: data.get(k)
        for k in ("day", "cash", "account", "amount", "tds", "tds_base", "tds_rate", "tax_policy")
    }
    payload["memo"] = f"Sales commission · {username} · {start} to {end} · {rate / 100:.2f}%"
    doc = post(c, m.user, "expense", payload, commission=details)
    return f"Settled commission {doc.number} · {username}", {"doc": doc.pk, "commission": details}
