"""Bounded account books with a stable posting cutoff across pages."""

from django.db import connection
from django.db.models import Case, Count, F, OuterRef, Q, Subquery, Sum, When
from django.utils.timezone import localdate

from .engine import field, read_day, require
from .models import Document, Entry

PAGE_SIZE = 75


def account_book(membership, data):
    company = membership.company
    start, end = read_day(data.get("start")), read_day(data.get("end"))
    require(start <= end <= localdate(), "Choose a valid period through today.")
    code = field(data, "account", 12)
    offset, cutoff = data.get("offset", 0), data.get("through")
    require(
        type(offset) is int and 0 <= offset < 2**31 and offset % PAGE_SIZE == 0, "Invalid page."
    )
    require(type(cutoff) is int and 0 <= cutoff < 2**53, "Invalid posting cutoff.")
    account = company.account_set.get(code=code)
    entries = Entry.objects.filter(account=account, document_id__lte=cutoff)
    if connection.vendor == "postgresql":
        # After bulk loading a nearly empty company PostgreSQL can estimate one row
        # and rescan every voucher per entry. Use a primary-key lookup even with
        # stale statistics. A foreign company's voucher yields a NULL date.
        # A company predicate in WHERE can choose the non-unique company
        # index instead. Keep the tenant check in the projected value.
        posted = Subquery(
            Document.objects.filter(pk=OuterRef("document_id"))
            .annotate(scoped_day=Case(When(company=company, then=F("day"))))
            .values("scoped_day")[:1]
        )
    else:
        entries = entries.filter(document__company=company)
        posted = F("document__day")
    entries = entries.annotate(posted=posted).filter(posted__lte=end)
    period = Q(posted__gte=start)
    bank_totals = (
        {"cleared": Sum("amount", filter=Q(cleared__lte=end), default=0)}
        if account.book == "bank"
        else {}
    )
    totals = entries.aggregate(
        opening=Sum("amount", filter=~period, default=0),
        debit=Sum("amount", filter=period & Q(amount__gt=0), default=0),
        credit=Sum("amount", filter=period & Q(amount__lt=0), default=0),
        closing=Sum("amount", default=0),
        count=Count("id", filter=period),
        **bank_totals,
    )
    require(not offset or offset < totals["count"], "Select a valid page.")
    totals["credit"] = -totals["credit"]
    if account.book == "bank":
        totals["uncleared"] = totals["closing"] - totals["cleared"]
    ordered = entries.filter(period).order_by("posted", "document_id", "id")
    # Fetch only ledger figures and document IDs. The client already has
    # role-filtered voucher descriptions, including payroll redactions.
    # Near the end of a large account, scan from the tail instead of skipping
    # thousands of ledger entries. Always display chronological order.
    stop = min(totals["count"], offset + PAGE_SIZE)
    tail = totals["count"] - stop
    fields = ordered.values("document_id", "amount", "id", "posted")
    if tail < offset:
        rows = list(reversed(list(fields.reverse()[tail : tail + stop - offset])))
    else:
        rows = list(fields[offset:stop])
    running = totals["opening"]
    if tail < offset:
        running = totals["closing"] - sum(r["amount"] for r in rows)
        if tail:
            row = rows[-1]
            later = Q(posted__gt=row["posted"]) | (
                Q(posted=row["posted"])
                & (
                    Q(document_id__gt=row["document_id"])
                    | Q(document_id=row["document_id"], id__gt=row["id"])
                )
            )
            running -= entries.filter(period, later).aggregate(net=Sum("amount", default=0))["net"]
    elif offset:
        row = rows[0]
        earlier = Q(posted__lt=row["posted"]) | (
            Q(posted=row["posted"])
            & (
                Q(document_id__lt=row["document_id"])
                | Q(document_id=row["document_id"], id__lt=row["id"])
            )
        )
        running += entries.filter(period, earlier).aggregate(net=Sum("amount", default=0))["net"]
    for row in rows:
        del row["id"], row["posted"]
        running += row["amount"]
        row["balance"] = running
    return dict(**totals, rows=rows, offset=offset, pageSize=PAGE_SIZE)
