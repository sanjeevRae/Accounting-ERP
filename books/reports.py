from django.db.models import Q, Sum

from .engine import read_day, require
from .models import Company, Entry, book_memberships


def portfolio(user, data):
    start, end = read_day(data.get("start")), read_day(data.get("end"))
    require(start <= end, "Invalid date range.")
    # Aggregate inside the membership filter. Never accept an arbitrary company list.
    companies = Company.objects.filter(pk__in=book_memberships(user).values("company_id")).order_by(
        "name"
    )
    rows = {
        c.pk: dict(name=c.name, income=0, expenses=0, bank=0, receivable=0, payable=0)
        for c in companies
    }
    sums = (
        Entry.objects.filter(document__company__in=companies, document__day__lte=end)
        .values("document__company_id", "account__kind", "account__code", "account__book")
        .annotate(
            balance=Sum("amount"),
            period=Sum(
                "amount", filter=Q(document__day__gte=start) & ~Q(document__kind="year_end")
            ),
        )
    )
    for r in sums:
        target = rows.get(r["document__company_id"])
        if not target:
            continue
        code = r["account__code"]
        if r["account__kind"] == "Income":
            target["income"] -= r["period"] or 0
        if r["account__kind"] == "Expense":
            target["expenses"] += r["period"] or 0
        if r["account__book"]:
            target["bank"] += r["balance"]
        if code == "1100":
            target["receivable"] += r["balance"]
        if code == "2000":
            target["payable"] -= r["balance"]
    return {"rows": list(rows.values())}


def snapshot(c, day):
    if c.preferences.get("resolve_before_close"):
        from .insights import unresolved
        from .review import OPEN_STATES, reviewed

        require(
            not unresolved(c, day).exists(),
            "Resolve open audit tasks in Financial review before closing.",
        )

        require(
            not reviewed(c)
            .filter(day__lte=day, review__isnull=False, state__in=OPEN_STATES)
            .exists(),
            "Resolve open voucher issues in Review desk before closing.",
        )
    require(
        not c.journalrequest_set.filter(day__lte=day, status="Pending").exists(),
        "Review pending journals before closing.",
    )
    require(
        not c.schedule_set.filter(due__lte=day, stopped=False).exists(),
        "Post or stop overdue schedules before closing.",
    )
    require(
        not c.statement_set.filter(day__lte=day, entry=None, match_group=None).exists(),
        "Match statement lines before closing.",
    )
    require(
        not c.shift_set.filter(started__date__lte=day, ended=None).exists(),
        "Close active cash registers first.",
    )
    totals = (
        Entry.objects.filter(document__company=c, document__day__lte=day)
        .values("account__code", "account__name", "account__kind")
        .annotate(total=Sum("amount"))
        .order_by("account__code")
    )
    records = [
        [r["account__code"], r["account__name"], r["account__kind"], r["total"]] for r in totals
    ]
    require(sum(row[3] for row in records) == 0, "Accounts do not balance. Review this period.")
    require(
        not any(r[0] == "3300" and r[3] for r in records),
        "Reconcile opening offsets in account 3300 before closing.",
    )
    return dict(day=str(day), balances=records)
