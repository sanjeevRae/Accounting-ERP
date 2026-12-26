"""Period controls, deterministic audit selection and customer confirmations."""

import hashlib
import heapq
import json
from collections import Counter

from django.db.models import Count, F, Q, Sum, Window
from django.utils.timezone import localdate, localtime

from .engine import amount, fetch, field, require
from .models import Allocation, BalanceCheck, Entry, Movement, Party, PeriodFile
from .review import OPEN_STATES, ROLES, available, period, reviewed

CONTROL_CODES = {"1100", "2000", "1400", "2400"}
TAX_CODES = {"1300", "2100", "1310", "2200"}
SAMPLE_LIMIT = 100


def fingerprint(record):
    fields = {f.attname: getattr(record, f.attname) for f in record._meta.concrete_fields}
    return hashlib.sha256(json.dumps(fields, sort_keys=True, default=str).encode()).hexdigest()


def active(end):
    return Q(reversal__isnull=True) | Q(reversal__day__gt=end)


def revision(c):
    # Signing records themselves have no effect on the underlying books.
    return (
        c.event_set.exclude(result__has_key="period_file")
        .exclude(result__has_key="layout")
        .order_by("-id")
        .values_list("pk", flat=True)
        .first()
        or 0
    )


def windows(m, data):
    require(m.role in ROLES and not m.access.get("requests_only"), "Review access denied.")
    start, end = period(data)
    require(end <= localdate(), "Choose a period ending through today.")
    return start, end


def outstanding(c, end, kind):
    invoices = c.document_set.filter(active(end), kind=kind, day__lte=end)
    billed = invoices.aggregate(v=Sum("total", default=0))["v"]
    paid = (
        Allocation.objects.filter(invoice__in=invoices, payment__day__lte=end)
        .filter(Q(payment__reversal__isnull=True) | Q(payment__reversal__day__gt=end))
        .aggregate(v=Sum("amount", default=0))["v"]
    )
    return billed - paid


def tax_activity(c, start, end):
    # Original amounts, never recomputed with current tax rates. Undo in the reversal period.
    expected = Counter()
    docs = c.document_set.filter(
        Q(day__range=(start, end)) | Q(reversal__day__range=(start, end))
    ).filter(
        Q(
            kind__in=(
                "expense",
                "payment",
                "receipt",
                "asset",
                "payroll",
                "tax_payment",
                "purchase",
                "sale",
                "pos",
                "credit",
                "debit",
            )
        )
        | Q(kind="journal", data__has_key="opening_tax")
    )
    for kind, day, undo, tax, total, tds, purpose, offset, opening in docs.values_list(
        "kind",
        "day",
        "reversal__day",
        "tax",
        "total",
        "data__tds",
        "data__purpose",
        "data__offset",
        "data__opening_tax",
    ).iterator():
        sign = int(start <= day <= end) - int(undo is not None and start <= undo <= end)
        if kind in ("sale", "pos", "credit"):
            expected["2100"] += sign * tax * (1 if kind == "credit" else -1)
        elif kind in ("purchase", "debit", "expense"):
            expected["1300"] += sign * tax * (-1 if kind == "debit" else 1)
        if tds:
            if kind == "receipt":
                expected["1310"] += sign * tds
            else:
                expected["2200"] -= sign * tds
        if kind == "tax_payment":
            if purpose == "VAT":
                expected["1300"] -= sign * offset
                expected["2100"] += sign * total
            elif purpose == "TDS recovery":
                expected["1310"] -= sign * total
            else:
                expected["2200"] += sign * total
        if opening:
            for code, value in opening.items():
                expected[code] += sign * value
    # The existing chart permits explicit TDS payable adjustments by manual journal.
    adjustment = (
        Entry.objects.filter(
            document__company=c, document__day__range=(start, end), account__code="2200"
        )
        .filter(
            Q(document__kind="journal") & ~Q(document__data__has_key="opening_tax")
            | Q(document__reversal_of__kind="journal")
            & ~Q(document__reversal_of__data__has_key="opening_tax")
        )
        .aggregate(v=Sum("amount", default=0))["v"]
    )
    expected["2200"] += adjustment
    return expected, adjustment


def currency_activity(c, start, end):
    # Track NPR carrying amounts. Allocations may settle multiple currencies with one payment.
    balances = {}
    invoices = c.document_set.filter(
        kind__in=("sale", "purchase"),
        day__lte=end,
        data__currency__in=["USD", "INR", "EUR", "GBP", "AUD", "CNY"],
    )

    def row(currency, kind):
        return balances.setdefault((currency, kind), [0, 0, 0, 0, 0])

    for currency, kind, day, undo, total in invoices.values_list(
        "data__currency", "kind", "day", "reversal__day", "total"
    ).iterator():
        values = row(currency, kind)
        for when, delta in ((day, total), (undo, -total)):
            if when and when <= end:
                values[int(when >= start)] += delta
                values[3] += delta
    for currency, kind, day, undo, value, fx in (
        Allocation.objects.filter(invoice__in=invoices, payment__day__lte=end)
        .values_list(
            "invoice__data__currency",
            "invoice__kind",
            "payment__day",
            "payment__reversal__day",
            "amount",
            "payment__data__exchange",
        )
        .iterator()
    ):
        values = row(currency, kind)
        for when, sign in ((day, 1), (undo, -1)):
            if when and when <= end:
                if when < start:
                    values[0] -= sign * value
                else:
                    values[2] += sign * value
                    values[4] -= sign * (fx or 0)
                values[3] -= sign * value
    return [[*key, *values] for key, values in sorted(balances.items()) if any(values)]


def ledger_checks(c, start, end):
    entries = Entry.objects.filter(document__company=c, document__day__lte=end)
    rows = (
        entries.values("account__code", "account__book", "account__name", "account__kind")
        .annotate(
            opening=Sum("amount", filter=Q(document__day__lt=start), default=0),
            debit=Sum("amount", filter=Q(document__day__gte=start, amount__gt=0), default=0),
            credit=Sum("amount", filter=Q(document__day__gte=start, amount__lt=0), default=0),
            closing=Sum("amount"),
        )
        .order_by("account__code")
    )
    totals = Counter()
    balances = {}
    watch = []
    tax = []
    for r in rows:
        code = r["account__code"]
        op, dr, cr, net = r["opening"], r["debit"], -r["credit"], r["closing"]
        balances[code] = net
        totals.update(opening=op, debits=dr, credits=cr, closing=net)
        if code in TAX_CODES:
            tax.append([code, r["account__name"], op, dr, cr, net])
        if not net:
            continue
        reason = ""
        if code == "3300" or "suspense" in r["account__name"].casefold():
            reason = "Reconcile balance"
        elif r["account__book"] == "cash" and net < 0:
            reason = "Negative cash"
        elif (r["account__kind"] == "Asset" and net < 0 and code not in {"1510", "ALLOW"}) or (
            r["account__kind"] == "Liability" and net > 0
        ):
            reason = "Unusual balance"
        if reason:
            watch.append([code, r["account__name"], net, reason])
    totals.update(
        rollforward=sum(abs(r["opening"] + r["debit"] + r["credit"] - r["closing"]) for r in rows)
    )
    inventory = Movement.objects.filter(document__company=c, document__day__lte=end).aggregate(
        v=Sum("value", default=0)
    )["v"]
    checks = [
        ["Opening trial balance", totals["opening"]],
        ["Period debits less credits", totals["debits"] - totals["credits"]],
        ["Ledger roll-forward", totals["rollforward"]],
        ["Closing trial balance", totals["closing"]],
        ["Opening offset", balances.get("3300", 0)],
        ["Receivables less open invoices", balances.get("1100", 0) - outstanding(c, end, "sale")],
        ["Payables less open bills", -balances.get("2000", 0) - outstanding(c, end, "purchase")],
        ["Inventory less stock value", balances.get("1200", 0) - inventory],
    ]
    expected, adjustment = tax_activity(c, start, end)
    actual = {k: dr - cr for k, _, _, dr, cr, _ in tax}
    for code in sorted(TAX_CODES):
        checks.append([f"{code} tax movement less vouchers", actual.get(code, 0) - expected[code]])
    cash = Counter(
        dict(
            entries.filter(account__book="cash", document__day__lt=start)
            .values("account__code")
            .annotate(v=Sum("amount"))
            .values_list("account__code", "v")
        )
    )
    lows = {}
    for code, day, delta in (
        entries.filter(account__book="cash", document__day__gte=start)
        .values("account__code", "document__day")
        .annotate(v=Sum("amount"))
        .order_by("document__day")
        .values_list("account__code", "document__day", "v")
    ):
        cash[code] += delta
        if cash[code] < lows.get(code, [0])[0]:
            lows[code] = [cash[code], str(day)]
    return dict(
        checks=checks,
        tax=tax,
        tax_adjustment=adjustment,
        tax_activity={code: expected[code] for code in sorted(TAX_CODES)},
        currencies=currency_activity(c, start, end),
        watch=watch,
        lows=lows,
        debit=totals["debits"],
        credit=totals["credits"],
    )


def selection(m, start, end, threshold, size, seed):
    # Count candidates within the active population only. Repeat sales at a walk-in counter are normal.
    docs = available(m).filter(day__range=(start, end)).order_by("pk")
    candidates = (
        docs.filter(
            active(end),
            kind__in=["sale", "purchase", "expense", "payment", "receipt", "journal", "asset"],
        )
        .annotate(
            copies=Window(
                expression=Count("id"),
                partition_by=[F(k) for k in ("kind", "day", "party_id", "total", "tax", "memo")],
            )
        )
        .filter(copies__gt=1)
    )
    duplicates = set(candidates.values_list("id", flat=True))
    counts = Counter()
    examples = {}
    population = 0

    def scores():
        nonlocal population
        for pk, number, kind, total, state, last_file, rev in docs.values_list(
            "id", "number", "kind", "total", "state", "last_file", "reversed_by"
        ).iterator():
            population += 1
            flags = []
            if pk in duplicates:
                flags.append("Possible duplicate")
            if state in OPEN_STATES:
                flags.append("Open issue")
            if threshold and total >= threshold:
                flags.append("Material")
                if state != "Verified":
                    counts["unverified_material"] += 1
            if kind in ("purchase", "expense", "asset") and not last_file and not rev:
                flags.append("Missing file")
            if kind == "reversal":
                flags.append("Reversal")
            if kind == "journal":
                flags.append("Journal")
            counts[state] += 1
            for label in flags:
                key = "flag_" + label
                counts[key] += 1
                if counts[key] <= SAMPLE_LIMIT:
                    examples.setdefault(label, []).append(pk)
            if size:
                rank = hashlib.sha256(
                    f"{seed}/{m.company_id}/{start}/{end}/{number}".encode()
                ).hexdigest()
                yield (rank, pk, state, flags)

    # Always exhaust the iterator, including when only flags are requested.
    sample = heapq.nsmallest(max(1, size), scores())
    return dict(
        population=population,
        counts=dict(counts),
        examples=examples,
        sample=[[pk, state, flags] for _, pk, state, flags in sample],
    )


def blockers(c, end):
    from .insights import unresolved

    return [
        ["Pending journals", c.journalrequest_set.filter(day__lte=end, status="Pending").count()],
        ["Due schedules", c.schedule_set.filter(due__lte=end, stopped=False).count()],
        [
            "Unmatched statements",
            c.statement_set.filter(day__lte=end, entry=None, match_group=None).count(),
        ],
        ["Open registers", c.shift_set.filter(started__date__lte=end, ended=None).count()],
        [
            "Open issues through period end",
            reviewed(c).filter(day__lte=end, review__isnull=False, state__in=OPEN_STATES).count(),
        ],
        ["Open audit tasks", unresolved(c, end).count()],
    ]


def summary(m, data):
    c = m.company
    start, end = windows(m, data)
    threshold = amount(data.get("materiality"))
    size = amount(data.get("size"), 1)
    require(size <= SAMPLE_LIMIT, "Choose up to 100 sample vouchers.")
    seed = field(data, "seed", 48, False)
    version = revision(c)
    report = dict(
        start=str(start),
        end=str(end),
        revision=version,
        materiality=threshold,
        size=size,
        seed=seed,
        **ledger_checks(c, start, end),
        **selection(m, start, end, threshold, size, seed),
        blockers=blockers(c, end),
    )
    require(revision(c) == version, "Books changed. Refresh the period.")
    return report


def files(m, data):
    start, end = windows(m, data)
    records = (
        m.company.periodfile_set.filter(start=start, end=end)
        .order_by("-pk")
        .select_related("author")
    )
    current = revision(m.company)
    return [
        dict(
            id=r.pk,
            stage=r.stage,
            user=r.author.username,
            created=localtime(r.created).strftime("%Y-%m-%d %H:%M"),
            note=r.note,
            current=r.revision == current,
            materiality=r.report["materiality"],
            size=r.report["size"],
            seed=r.report["seed"],
            prepared=r.prepared_id,
        )
        for r in records[:30]
    ]


def period_action(m, data):
    c = m.company
    stage = field(data, "stage", 12)
    require(stage in ("Prepare", "Sign", "Return"), "Select a decision.")
    note = field(data, "note", 500)
    report = summary(m, data)
    start, end = period(data)
    require(
        str(report["revision"]) == str(data.get("revision")), "Books changed. Refresh the period."
    )
    previous = c.periodfile_set.filter(start=start, end=end).order_by("-pk").first()
    require(
        str(previous.pk if previous else 0) == str(data.get("latest")),
        "Period decision changed. Refresh.",
    )
    prepared = None
    if stage == "Prepare":
        require(m.role in ("Owner", "Accountant"), "Only a bookkeeper can prepare this period.")
    else:
        require(
            m.role == "Auditor"
            and previous
            and previous.stage == "Prepare"
            and previous.author_id != m.user_id,
            "An independent auditor must decide a prepared period.",
        )
        require(previous.report == report, "Period or sample changed. Prepare again.")
        prepared = previous
        if stage == "Sign":
            require(
                report["population"]
                and not any(value for _, value in report["checks"] + report["blockers"]),
                "Resolve closing differences and open issues first.",
            )
            require(
                not c.document_set.filter(day__range=(start, end))
                .filter(
                    Q(author=m.user)
                    | Q(journalrequest__author=m.user)
                    | Q(journalrequest__first_approver=m.user)
                )
                .exists(),
                "A participant in posting cannot sign.",
            )
            require(
                report["sample"] or report["counts"].get("flag_Material"),
                "Select at least one sample or material voucher.",
            )
            require(
                not report["counts"].get("unverified_material"),
                "Verify all material vouchers first.",
            )
            require(
                all(state == "Verified" for _, state, _ in report["sample"]),
                "Verify every sampled voucher first.",
            )
    record = PeriodFile.objects.create(
        company=c,
        start=start,
        end=end,
        author=m.user,
        stage=stage,
        revision=report["revision"],
        report=report,
        note=note,
        prepared=prepared,
    )
    return f"{stage} period {start} to {end} · #{record.pk}", dict(
        period_file=record.pk, evidence_hash=fingerprint(record)
    )


def confirmation(m, data, save=False):
    start, end = windows(m, data)
    p = fetch(Party, m.company, data["party"])
    entries = Entry.objects.filter(
        document__company=m.company,
        document__party=p,
        document__day__lte=end,
        account__code__in=CONTROL_CODES,
    )
    opening = entries.filter(document__day__lt=start).aggregate(v=Sum("amount", default=0))["v"]
    rows = list(
        entries.filter(document__day__gte=start)
        .values("document__day", "document__number")
        .annotate(value=Sum("amount"))
        .order_by("document__day", "document_id")
        .values_list("document__day", "document__number", "value")
    )
    balance = opening + sum(r[2] for r in rows)
    checks = m.company.balancecheck_set.filter(party=p, day=end)
    if not save:
        return dict(
            rows=rows,
            opening=opening,
            balance=balance,
            checks=list(
                checks.order_by("-pk").values(
                    "id", "request_id", "balance", "answer", "note", "author__username", "created"
                )[:50]
            ),
        )
    require(str(data["balance"]) == str(balance), "Balance changed. Refresh the statement.")
    request = None
    answer = None
    if data.get("request"):
        request = checks.filter(request=None, pk=data["request"], reply=None).first()
        require(request and request.balance == balance, "Request changed. Reissue or refresh.")
        side = field(data, "side", 2)
        require(side in ("Dr", "Cr"), "Choose debit or credit.")
        answer = amount(field(data, "answer", 28)) * (1 if side == "Dr" else -1)
    else:
        require(
            not checks.filter(request=None, reply=None, balance=balance).exists(),
            "A request is already open.",
        )
    check = BalanceCheck.objects.create(
        company=m.company,
        party=p,
        day=end,
        author=m.user,
        balance=balance,
        answer=answer,
        request=request,
        note=field(data, "note", 350),
    )
    return f"Balance confirmation #{check.pk} · {p.name} · {end}", {
        "confirmation": check.pk,
        "evidence_hash": fingerprint(check),
    }
