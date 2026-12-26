"""Read-only balances and voucher lines without loading the posting workspace."""

from django.db.models import Max, Q, Sum
from django.utils.timezone import localdate

from .engine import field, read_day, require
from .models import Entry
from .review import PRIVATE, ROLES

LIMIT = 75
AUTO_AFTER = 5000


def projects_for(member):
    if member.access.get("requests_only"):
        ids = member.access.get("ledger_projects", [])
        require(member.role == "Accountant" and ids, "Department ledger unavailable.")
        projects = dict(
            member.company.project_set.filter(pk__in=ids).order_by("name").values_list("id", "name")
        )
        require(len(projects) == len(ids), "Permissions changed. Reload.")
        return projects
    require(member.role in (*ROLES, "Viewer"), "Ledger unavailable.")
    return {}


def desk(member):
    projects = projects_for(member)
    return dict(
        cid=member.company_id,
        name=member.company.name,
        department=member.access.get("department", "") if projects else "",
        projects=list(projects.values()),
    )


def ledger(member, data):
    projects = projects_for(member)
    c = member.company
    start, end = read_day(data.get("start")), read_day(data.get("end"))
    require(start <= end <= localdate(), "Choose a valid period through today.")
    if data.get("register"):
        require(not member.access.get("requests_only"), "Voucher search unavailable.")
        return voucher_page(c, start, end, data)
    code = field(data, "account", 12, False)
    lines = Entry.objects.filter(account__company=c, document__company=c, document__day__lte=end)
    if projects:
        # A split voucher may only be disclosed if all cost centres are authorized.
        lines = (
            lines.filter(document__data__project__in=list(projects))
            .filter(
                Q(document__data__second_project__isnull=True)
                | Q(document__data__second_project__in=list(projects))
            )
            .exclude(document__kind__in=PRIVATE)
            .exclude(document__reversal_of__kind__in=PRIVATE)
        )
    if code:
        lines = lines.filter(account__code=code)
    through = data.get("through")
    if through is None:
        through = lines.aggregate(v=Max("id"))["v"] or 0
    require(type(through) is int and 0 <= through < 2**53, "Invalid cutoff.")
    lines = lines.filter(pk__lte=through)
    if not code:
        # Use the last code as the cursor. Never send the entire chart to restricted users.
        after = field(data, "after", 12, False)
        if after:
            lines = lines.filter(account__code__gt=after)
        rows = list(
            lines.values("account__code", "account__name", "account__kind")
            .annotate(
                opening=Sum("amount", filter=Q(document__day__lt=start), default=0),
                debit=Sum("amount", filter=Q(document__day__gte=start, amount__gt=0), default=0),
                credit=Sum("amount", filter=Q(document__day__gte=start, amount__lt=0), default=0),
                balance=Sum("amount"),
            )
            .order_by("account__code")[: LIMIT + 1]
        )
        return dict(
            rows=rows[:LIMIT],
            through=through,
            more=rows[LIMIT - 1]["account__code"] if len(rows) > LIMIT else None,
        )
    current = lines.filter(document__day__gte=start)
    after = data.get("after")
    if after:
        require(
            isinstance(after, list)
            and len(after) == 2
            and type(after[1]) is int
            and 0 < after[1] < 2**53,
            "Invalid page.",
        )
        day = read_day(after[0])
        current = current.filter(Q(document__day__gt=day) | Q(document__day=day, id__gt=after[1]))
    rows = list(
        current.order_by("document__day", "id").values_list(
            "document__day", "id", "document__number", "document__kind", "amount"
        )[: LIMIT + 1]
    )
    return dict(
        rows=[[day, no, kind, value] for day, _, no, kind, value in rows[:LIMIT]],
        through=through,
        more=rows[LIMIT - 1][:2] if len(rows) > LIMIT else None,
    )


def voucher_page(c, start, end, data):
    """Bounded public voucher fields. Do not search hidden payroll text or raw JSON."""
    query = field(data, "query", 100, False)
    docs = (
        c.document_set.filter(day__range=(start, end))
        .exclude(kind__in=PRIVATE)
        .exclude(reversal_of__kind__in=PRIVATE)
    )
    through = data.get("through")
    if through is None:
        through = docs.aggregate(v=Max("id"))["v"] or 0
    require(type(through) is int and 0 <= through < 2**53, "Invalid cutoff.")
    docs = docs.filter(pk__lte=through)
    if query:
        docs = docs.filter(
            Q(number__icontains=query)
            | Q(party__name__icontains=query)
            | Q(memo__icontains=query)
            | Q(kind__icontains=query)
        )
    after = data.get("after")
    if after is not None:
        require(
            isinstance(after, list)
            and len(after) == 2
            and type(after[1]) is int
            and 0 < after[1] <= through,
            "Invalid page.",
        )
        day = read_day(after[0])
        docs = docs.filter(Q(day__lt=day) | Q(day=day, id__lt=after[1]))
    rows = list(
        docs.order_by("-day", "-id").values(
            "id",
            "day",
            "number",
            "kind",
            "memo",
            "party__name",
            "tax",
            "total",
            "reversal_of__number",
            "reversal__id",
        )[: LIMIT + 1]
    )
    for row in rows:
        undo = row.pop("reversal__id")
        row["reversed"] = bool(undo and undo <= through)
    return dict(
        rows=rows[:LIMIT],
        through=through,
        more=[str(rows[LIMIT - 1]["day"]), rows[LIMIT - 1]["id"]] if len(rows) > LIMIT else None,
    )
