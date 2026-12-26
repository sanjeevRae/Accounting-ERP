"""Post-entry review. Review decisions never post entries or unlock periods."""

from django.db.models import BigIntegerField, Case, Exists, F, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Coalesce
from django.utils.timezone import localtime

from .engine import fetch, field, read_day, require
from .models import Document, Entry, Evidence, JournalTemplate, ReviewNote, VoucherReview

ROLES = ("Owner", "Auditor", "Accountant")
PRIVATE = ("staff_advance", "payroll")
PAGE = 50
OPEN_STATES = ("Flagged", "Replied", "Changed")


def period(data):
    start, end = read_day(data.get("start")), read_day(data.get("end"))
    require(start <= end, "Check the date range.")
    return start, end


def reviewed(c):
    last = Evidence.objects.filter(document=OuterRef("pk")).order_by("-pk").values("pk")[:1]
    return c.document_set.annotate(
        last_file=Coalesce(Subquery(last), Value(0), output_field=BigIntegerField()),
        reversed_by=Coalesce(F("reversal__pk"), Value(0), output_field=BigIntegerField()),
        revision=Coalesce(F("review__revision"), Value(0)),
    ).annotate(
        state=Case(
            When(review__isnull=True, then=Value("Pending")),
            When(
                Q(review__status="Verified")
                & (~Q(review__last_file=F("last_file")) | ~Q(review__reversal=F("reversed_by"))),
                then=Value("Changed"),
            ),
            default=F("review__status"),
        )
    )


def available(m):
    require(m.role in ROLES and not m.access.get("requests_only"), "Review access denied.")
    return (
        reviewed(m.company)
        .exclude(kind__in=(*PRIVATE, "quote"))
        .exclude(reversal_of__kind__in=PRIVATE)
    )


def version(d):
    return f"{d.pk}/{d.revision}/{d.last_file}/{d.reversed_by}"


def decisions(m, d):
    options = ["Flag"]
    if d.state in ("Flagged", "Replied"):
        options.append("Reply")
    if (
        m.role in ("Owner", "Auditor")
        and d.state != "Verified"
        and m.user_id
        not in (
            d.author_id,
            getattr(getattr(d, "journalrequest", None), "author_id", None),
            getattr(getattr(d, "journalrequest", None), "first_approver_id", None),
        )
    ):
        options.append("Verify")
    return options


def desk(m, data):
    records = available(m)
    if data.get("id"):
        d = records.select_related("journalrequest").get(pk=data["id"])
        notes = (
            ReviewNote.objects.filter(review__document=d)
            .select_related("author")
            .order_by("-revision")
        )
        before = int(data.get("before", 0))
        if before:
            notes = notes.filter(revision__lt=before)
        rows = [
            dict(
                user=n.author.username,
                role=n.role,
                decision=n.decision,
                note=n.note,
                time=localtime(n.created).strftime("%Y-%m-%d %H:%M"),
                revision=n.revision,
            )
            for n in notes[: PAGE + 1]
        ]
        return dict(
            state=d.state,
            version=version(d),
            choices=decisions(m, d),
            notes=rows[:PAGE],
            more=len(rows) > PAGE,
            files=list(d.evidence_set.values("id", "name")),
            reversed_by=d.reversed_by,
        )
    start, end = period(data)
    records = records.filter(day__range=(start, end))
    query = field(data, "search", 100, False)
    if query:
        records = records.filter(
            Q(number__icontains=query)
            | Q(party__name__icontains=query)
            | Q(author__username__icontains=query)
        )
    mode = data.get("mode", "All")
    filters = {
        "All": Q(),
        "Pending": Q(state="Pending"),
        "Open": Q(state__in=OPEN_STATES),
        "Verified": Q(state="Verified"),
        "Missing files": Q(kind__in=["purchase", "expense", "asset"], last_file=0, reversed_by=0),
        "Journals": Q(kind="journal"),
        "Reversals": Q(kind="reversal"),
        "Uncleared": Q(
            Exists(
                Entry.objects.filter(document=OuterRef("pk"), account__book="bank").filter(
                    Q(cleared=None) | Q(cleared__gt=end)
                )
            )
        ),
    }
    require(mode in filters, "Invalid review filter.")
    offset = int(data.get("offset", 0))
    require(0 <= offset < 2**31, "Invalid page.")
    page = (
        records.filter(filters[mode])
        .order_by("-day", "-pk")
        .values("id", "state", "last_file")[offset : offset + PAGE + 1]
    )
    rows = list(page)
    return dict(rows=rows[:PAGE], more=len(rows) > PAGE, previous=max(0, offset - PAGE))


def record(m, data):
    d = available(m).select_related("journalrequest").get(pk=data["id"])
    require(data.get("version") == version(d), "Review changed. Reopen the voucher.")
    decision = field(data, "decision", 12)
    require(decision in decisions(m, d), "Independent review required or decision unavailable.")
    note = field(data, "note", 1000, required=decision != "Verify")
    review, _ = VoucherReview.objects.update_or_create(
        document=d,
        defaults=dict(
            revision=d.revision + 1,
            last_file=d.last_file,
            reversal=d.reversed_by,
            status={"Flag": "Flagged", "Reply": "Replied", "Verify": "Verified"}[decision],
        ),
    )
    ReviewNote.objects.create(
        review=review,
        author=m.user,
        role=m.role,
        decision=decision,
        note=note,
        revision=review.revision,
        last_file=d.last_file,
        reversal=d.reversed_by,
    )
    return f"{decision} · {d.number} · review {review.revision}", {"reviewed": d.pk}


def template(m, data):
    if data["action"] == "archive_template":
        t = fetch(JournalTemplate, m.company, data["id"])
        require(
            t.active and (m.role == "Owner" or t.author_id == m.user_id), "Template unavailable."
        )
        t.active = False
        t.save(update_fields=["active"])
        return f"Archived journal template · {t.name}", {}
    d = fetch(Document, m.company, data["id"])
    require(
        d.kind == "journal"
        and not hasattr(d, "reversal")
        and not any(d.data.get(k) for k in ("schedule", "migration", "source_id", "branch")),
        "Choose an active manual journal.",
    )
    name = field(data, "name", 80)
    require(
        not m.company.journaltemplate_set.filter(active=True, name__iexact=name).exists(),
        "Template name already exists.",
    )
    t = JournalTemplate.objects.create(company=m.company, source=d, author=m.user, name=name)
    return f"Saved template · {name} · {d.number}", {"template": t.pk}


def workbook(m, start, end):
    from tempfile import SpooledTemporaryFile

    from django.db.models import Sum
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font, PatternFill

    c = m.company
    wb = Workbook(write_only=True)
    bold = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="154C48")

    def add(sheet, values, header=False):
        cells = []
        for value in values:
            if isinstance(value, str):
                value = ILLEGAL_CHARACTERS_RE.sub("", value)
            cell = WriteOnlyCell(sheet, value)
            if isinstance(value, str):
                cell.data_type = "s"
            if isinstance(value, float):
                cell.number_format = "#,##0.00;[Red](#,##0.00);0.00"
            if header:
                cell.font = bold
                cell.fill = fill
            cells.append(cell)
        sheet.append(cells)

    def sheet(title, *labels):
        s = wb.create_sheet(title)
        s.freeze_panes = "B2"
        from openpyxl.utils import get_column_letter

        for i, label in enumerate(labels, 1):
            s.column_dimensions[get_column_letter(i)].width = (
                42 if label in ("Note", "Ledger", "File", "Value") else max(18, len(label) + 3)
            )
        add(s, labels, True)
        return s

    cover = sheet("Scope", "Field", "Value")
    for label, value in [
        ("Company", c.name),
        ("PAN", c.pan),
        ("From", start),
        ("Through", end),
        ("Currency", "NPR"),
        ("Exported by", m.user.username),
        ("Local time", localtime().isoformat()),
        ("Review status", "Current at export"),
        ("Ledger basis", "Posted entries by date including reversals"),
    ]:
        add(cover, [label, value])
    trial = sheet(
        "Trial balance",
        "Code",
        "Ledger",
        "Opening Dr",
        "Opening Cr",
        "Debit",
        "Credit",
        "Closing Dr",
        "Closing Cr",
    )
    entries = Entry.objects.filter(document__company=c, document__day__lte=end)
    current = Q(document__day__gte=start)
    amounts = entries.values("account_id").annotate(
        opening=Sum("amount", filter=~current, default=0),
        dr=Sum("amount", filter=current & Q(amount__gt=0), default=0),
        cr=Sum("amount", filter=current & Q(amount__lt=0), default=0),
    )
    index = {a.pk: a for a in c.account_set.all()}
    sums = [0] * 6
    for row in sorted(amounts, key=lambda r: index[r["account_id"]].code):
        a = index[row["account_id"]]
        op, dr, cr = row["opening"], row["dr"], -row["cr"]
        close = op + dr - cr
        values = [max(op, 0), max(-op, 0), dr, cr, max(close, 0), max(-close, 0)]
        sums = [a + b for a, b in zip(sums, values)]
        add(trial, [a.code, a.name, *[v / 100 for v in values]])
    add(trial, ["", "Total", *[v / 100 for v in sums]], True)
    add(cover, ["Balanced", "Yes" if sums[::2] == sums[1::2] else "No"])
    vouchers = sheet(
        "Vouchers",
        "Date",
        "Voucher",
        "Type",
        "Posted by",
        "Total",
        "Tax",
        "Review",
        "Reverses",
        "Reversed by",
        "Voucher ID",
    )
    ledger = sheet("Entries", "Date", "Voucher", "Code", "Ledger", "Debit", "Credit", "Cleared")
    for row in (
        entries.filter(current)
        .order_by("document__day", "document_id", "pk")
        .values_list("document__day", "document__number", "account_id", "amount", "cleared")
        .iterator()
    ):
        day, no, pk, value, cleared = row
        add(
            ledger,
            [
                day,
                no,
                index[pk].code,
                index[pk].name,
                max(0, value) / 100,
                max(0, -value) / 100,
                cleared,
            ],
        )
    docs = reviewed(c).filter(day__range=(start, end)).exclude(kind="quote")
    for day, no, kind, author, total, tax, status, orig, rev, orig_kind, doc_id in (
        docs.order_by("day", "pk")
        .values_list(
            "day",
            "number",
            "kind",
            "author__username",
            "total",
            "tax",
            "state",
            "reversal_of__number",
            "reversal__number",
            "reversal_of__kind",
            "pk",
        )
        .iterator()
    ):
        add(
            vouchers,
            [
                day,
                no,
                kind,
                author,
                total / 100,
                tax / 100,
                "Restricted" if kind in PRIVATE or orig_kind in PRIVATE else status,
                orig,
                rev,
                doc_id,
            ],
        )
    history = sheet(
        "Review history",
        "Voucher",
        "Revision",
        "Time",
        "User",
        "Role",
        "Action",
        "Note",
        "Last file ID",
        "Reversal ID",
    )
    notes = ReviewNote.objects.filter(
        review__document__company=c, review__document__day__range=(start, end)
    ).order_by("pk")
    for row in notes.values_list(
        "review__document__number",
        "revision",
        "created",
        "author__username",
        "role",
        "decision",
        "note",
        "last_file",
        "reversal",
    ).iterator():
        add(history, [*row[:2], localtime(row[2]).isoformat(), *row[3:]])
    files = sheet("Evidence", "Voucher", "File ID", "File", "SHA256")
    evidence = c.evidence_set.filter(document__day__range=(start, end)).order_by("pk")
    if m.role != "Owner":
        evidence = evidence.exclude(document__kind__in=PRIVATE).exclude(
            document__reversal_of__kind__in=PRIVATE
        )
    for row in evidence.values_list("document__number", "pk", "name", "digest").iterator():
        add(files, row)
    from .periods import revision

    current = revision(c)
    decision = sheet(
        "Sign-off",
        "From",
        "Through",
        "Stage",
        "User",
        "Time",
        "Version",
        "Sample size",
        "Materiality NPR",
        "Note",
        "File ID",
        "Preparation ID",
        "Sample reference",
    )
    selected = sheet("Samples", "File ID", "Voucher ID", "Review", "Indicators")
    for record in (
        c.periodfile_set.filter(start__gte=start, end__lte=end)
        .select_related("author")
        .order_by("pk")
        .iterator()
    ):
        add(
            decision,
            [
                record.start,
                record.end,
                record.stage,
                record.author.username,
                localtime(record.created).isoformat(),
                "Current" if record.revision == current else "Earlier",
                record.report["size"],
                record.report["materiality"] / 100,
                record.note,
                record.pk,
                record.prepared_id,
                record.report["seed"],
            ],
        )
        for pk, status, flags in record.report["sample"]:
            add(selected, [record.id, pk, status, ", ".join(flags)])
    confirmations = sheet(
        "Confirmations",
        "Date",
        "Contact",
        "Request ID",
        "Ledger NPR",
        "Response NPR",
        "Difference NPR",
        "User",
        "Note",
    )
    for check in (
        c.balancecheck_set.filter(day__range=(start, end))
        .order_by("pk")
        .select_related("author", "party")
        .iterator()
    ):
        response = check.answer
        add(
            confirmations,
            [
                check.day,
                check.party.name,
                check.request_id or check.pk,
                check.balance / 100,
                response / 100 if response is not None else None,
                (response - check.balance) / 100 if response is not None else None,
                check.author.username,
                check.note,
            ],
        )
    from .insights import relationships, trail

    papers = sheet(
        "Workpapers",
        "Thread",
        "Record",
        "Type",
        "Due",
        "User",
        "Recorded",
        "Ledger",
        "Contact",
        "Voucher",
        "Note",
    )
    for row in trail(c, start, end).iterator():
        add(
            papers,
            [
                row.root_id or row.pk,
                row.pk,
                row.kind,
                row.due,
                row.author.username,
                localtime(row.created).isoformat(),
                row.account.code if row.account else "",
                row.party.name if row.party else "",
                row.document.number if row.document else "",
                row.note,
            ],
        )
    related = sheet(
        "Related parties", "Contact", "Relationship", "Opening Dr", "Debit", "Credit", "Closing Dr"
    )
    for name, note, *figures in relationships(c, start, end):
        add(related, [name, note, *[v / 100 for v in figures]])
    output = SpooledTemporaryFile(max_size=1024 * 1024)
    wb.save(output)
    output.seek(0)
    return output
