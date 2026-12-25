"""Period adjustments. Amounts in paisa. Closing FX rates use six decimals."""

import hashlib
import json
from datetime import timedelta
from uuid import uuid4

from django.db.models import Q, Sum
from django.utils.timezone import localdate

from .engine import LIMIT, amount, field, post, read_day, require, rounded
from .models import Account, Allocation, Company, Entry, Membership

# A positive target debits the first account and credits the second.
PAIRS = {
    "late": (
        ("INTREC", "Accrued customer interest", "Asset"),
        ("INTINC", "Overdue interest income", "Income"),
    ),
    "provision": (
        ("BADDEBT", "Doubtful debts expense", "Expense"),
        ("ALLOW", "Allowance for doubtful accounts", "Asset"),
    ),
    "fx_sale": (
        ("FXAR", "Receivables exchange adjustment", "Asset"),
        ("FXPL", "Unrealized exchange gain or loss", "Income"),
    ),
    "fx_purchase": (
        ("FXAP", "Payables exchange adjustment", "Liability"),
        ("FXPL", "Unrealized exchange gain or loss", "Income"),
    ),
}


def period_start(c):
    last = (
        c.document_set.filter(kind="accrual", data__method="late", reversal__isnull=True)
        .order_by("-day", "-id")
        .first()
    )
    return last.day + timedelta(days=1) if last else None


def calculate(c, data):
    day = read_day(data.get("day"))
    method = field(data, "method", 16)
    require(method in PAIRS, "Choose a closing adjustment.")
    require(
        day <= localdate() and (not c.lock or day > c.lock),
        "Select an unlocked date through today.",
    )
    prior = c.document_set.filter(kind="accrual", data__method=method)
    require(
        not prior.filter(Q(day__gt=day) | Q(reversal__day__gt=day)).exists(),
        "Choose a date after later adjustments and reversals.",
    )
    fx = method.startswith("fx_")
    late = method == "late"
    kind = "purchase" if method == "fx_purchase" else "sale"
    start = read_day(data.get("start")) if late else day
    if late:
        earliest = period_start(c)
        require(
            start <= day and (not earliest or start >= earliest) and (not c.lock or start > c.lock),
            "Interest overlaps an earlier accrual or a locked period.",
        )
    rate = 0 if fx else amount(field(data, "rate", 12))
    require(
        rate <= 10000 and (not late or rate > 0),
        "Check the annual interest or allowance percentage.",
    )
    rates = data.get("rates", {})
    require(isinstance(rates, dict), "Check exchange rates.")
    # Merge two ordered streams so settled history does not accumulate in RAM.
    payments = (
        Allocation.objects.filter(invoice__company=c, invoice__kind=kind, payment__day__lte=day)
        .order_by("invoice_id")
        .values_list("invoice_id", "payment__day", "amount", "payment__reversal__day")
        .iterator()
    )
    payment = next(payments, None)
    bills = c.document_set.filter(kind=kind, day__lte=day).filter(
        Q(reversal__isnull=True) | Q(reversal__day__gt=day)
    )
    if not fx:
        bills = bills.filter(due__lt=day)
    rows = []
    for pk, number, issued, due, total, currency, original, party in (
        bills.order_by("pk")
        .values_list(
            "pk", "number", "day", "due", "total", "data__currency", "data__rate", "party_id"
        )
        .iterator()
    ):
        paid = []
        while payment and payment[0] <= pk:
            invoice, when, value, undo = payment
            if invoice == pk:
                paid.append((when, value))
                if undo and undo <= day:
                    paid.append((undo, -value))
            payment = next(payments, None)
        balance = total - sum(v for _, v in paid)
        require(balance >= 0, "Inconsistent invoice balance.")
        if fx:
            if not currency or currency == "NPR" or not balance:
                continue
            spot = amount(rates.get(currency), 1000000)
            require(spot > 0, f"Enter a closing rate for {currency}.")
            value = (rounded(balance * spot, original) - balance) * (1 if kind == "sale" else -1)
            basis = dict(currency=currency, spot=spot, original=original)
        else:
            if not due or due >= day:
                continue
            if late:
                # Simple interest on each day's opening principal. Count from
                # the day after maturity through the settlement day inclusive.
                first = max(due + timedelta(days=1), start, issued)
                days = (day - first).days + 1
                exposure = total * days - sum(v * min(days, (day - when).days) for when, v in paid)
                require(exposure >= 0, "Inconsistent interest exposure.")
                value = rounded(exposure * rate, 3650000)
                basis = dict(due=str(due), days=days, exposure=exposure)
            else:
                value = rounded(balance * rate, 10000)
                basis = dict(due=str(due))
        if value:
            rows.append(
                dict(id=pk, number=number, party=party, balance=balance, value=value, **basis)
            )
    left, right = PAIRS[method]
    target = sum(r["value"] for r in rows)
    previous = 0
    if not late:
        # Read the balance sheet side so a fiscal profit transfer never resets the basis.
        account = right[0] if method == "provision" else left[0]
        previous = (
            Entry.objects.filter(
                document__company=c, document__day__lte=day, account__code=account
            ).aggregate(v=Sum("amount"))["v"]
            or 0
        )
        if method == "provision":
            previous = -previous
    change = target - previous
    require(abs(change) <= LIMIT, "Adjustment exceeds the posting limit.")
    debit, credit = (left, right) if change >= 0 else (right, left)
    plan = dict(
        method=method,
        day=str(day),
        start=str(start),
        rate=rate,
        rows=rows,
        target=target,
        previous=previous,
        change=change,
        debit=debit[0],
        credit=credit[0],
    )
    plan["token"] = hashlib.sha256(json.dumps([c.pk, plan], sort_keys=True).encode()).hexdigest()
    return plan


def entries_for(c, accounts, plan):
    for code, name, kind in PAIRS[plan["method"]]:
        accounts[code], _ = Account.objects.get_or_create(
            company=c, code=code, defaults=dict(name=name, kind=kind)
        )
    total = abs(plan["change"])
    return [(plan["debit"], total), (plan["credit"], -total)], total


def process(c, user, data):
    action = data["action"]
    if action == "interest_policy":
        if data.get("enabled") == "yes":
            rate = field(data, "rate", 12)
            start = read_day(data["start"])
            require(
                0 < amount(rate) <= 10000 and (not c.lock or start > c.lock),
                "Choose a positive annual rate up to 100% and an open start date.",
            )
            rule = dict(rate=rate, start=str(start), user=user.pk)
            c.preferences["automatic_interest"] = rule
            message = f"Automatic overdue interest from {start} at {rate}%"
        else:
            c.preferences.pop("automatic_interest", None)
            message = "Automatic overdue interest disabled"
        c.save(update_fields=["preferences"])
        return message, {}
    automatic = action == "interest_run"
    if automatic:
        rule = c.preferences.get("automatic_interest")
        require(
            rule and rule["user"] == user.pk and user.is_active,
            "Review automatic interest settings.",
        )
        start = max(read_day(rule["start"]), period_start(c) or read_day(rule["start"]))
        if c.lock:
            start = max(start, c.lock + timedelta(days=1))
        day = localdate() - timedelta(days=1)
        if start > day:
            return "Interest is already current", {}
        data = dict(
            method="late",
            rate=rule["rate"],
            day=str(day),
            start=str(start),
            memo="Automatic overdue interest",
        )
    plan = calculate(c, data)
    if not automatic:
        require(data.get("token") == plan["token"], "Balances or terms changed. Preview again.")
        require(plan["change"], "No adjustment needed.")
    elif not plan["change"]:
        return "No overdue interest to accrue", {}
    doc = post(
        c, user, "accrual", dict(day=plan["day"], memo=field(data, "memo", 250)), valuation=plan
    )
    return f"Posted {doc.number} · {plan['method']}", {"doc": doc.pk}


def run_interest():
    from .engine import execute

    errors = []
    for c in Company.objects.filter(preferences__has_key="automatic_interest"):
        rule = c.preferences["automatic_interest"]
        try:
            owner = c.membership_set.get(role="Owner", user_id=rule["user"], user__is_active=True)
            execute(owner.user, c.pk, dict(action="interest_run", key=str(uuid4())))
        except (ValueError, Membership.DoesNotExist) as exc:
            errors.append(f"Company {c.pk} interest ({exc})")
    return errors


def collectible(c, party, day):
    docs = c.document_set.filter(kind="interest_receipt", party=party)
    require(
        not docs.filter(Q(day__gt=day) | Q(reversal__day__gt=day)).exists(),
        "Use the latest receipt or reversal date.",
    )
    plans = c.document_set.filter(
        kind="accrual", data__method="late", day__lte=day, reversal__isnull=True
    )
    accrued = sum(
        row["value"]
        for rows in plans.values_list("data__rows", flat=True)
        for row in rows
        if row["party"] == party.pk
    )
    return accrued - (docs.filter(reversal__isnull=True).aggregate(n=Sum("total"))["n"] or 0)


def check_collections(c, original, day):
    require(
        not c.document_set.filter(kind="interest_receipt", pk__gt=original.pk)
        .filter(Q(reversal__isnull=True) | Q(reversal__day__gt=day))
        .exists(),
        "Reverse later interest receipts first.",
    )
