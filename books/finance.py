"""Finance workflows. All writes run inside execute's company lock and event transaction."""

import calendar
import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal

import nepali_datetime as bs
from django.db.models import Sum
from django.utils.timezone import localdate

from .engine import (
    CONTROL,
    LIMIT,
    amount,
    fetch,
    field,
    journal_lines,
    post,
    read_day,
    require,
    rounded,
)
from .models import Entry, JournalRequest, Party, Project, Schedule
from .reports import snapshot

finance_actions = {
    "pay_run",
    "journal_policy",
    "journal_review",
    "credit_limit",
    "schedule",
    "installment",
    "stop_schedule",
    "fiscal_close",
}


def balances(c, day, codes):
    return dict(
        Entry.objects.filter(document__company=c, document__day__lte=day, account__code__in=codes)
        .values("account__code")
        .annotate(net=Sum("amount"))
        .values_list("account__code", "net")
    )


def funds_entries(c, kind, data, day, cash):
    purpose = field(data, "purpose", 25)
    field(data, "memo", 350)
    value = amount(data.get("amount"))
    info = {"purpose": purpose}
    if kind == "tax_payment":
        require(purpose in ("VAT", "TDS", "TDS recovery"), "Select VAT or TDS.")
        require(
            not c.document_set.filter(
                kind="tax_payment", data__purpose=purpose, day__gt=day, reversal__isnull=True
            ).exists(),
            "Record tax settlements in date order.",
        )
        totals = balances(c, day, ["1300", "2100", "2200", "1310"])
        offset = amount(data.get("offset"))
        if purpose == "TDS recovery":
            require(
                not offset and 0 < value <= totals.get("1310", 0), "Amount exceeds TDS receivable."
            )
            info.update(offset=0, paid=value)
            return [(cash, value), ("1310", -value)], value, info
        require(
            not offset or (purpose == "VAT" and offset <= totals.get("1300", 0)),
            "Check the available input VAT credit.",
        )
        liability = "2100" if purpose == "VAT" else "2200"
        total = value + offset
        require(total <= -totals.get(liability, 0), "Amount exceeds tax payable on this date.")
        info.update(offset=offset, paid=value)
        return [(liability, total), ("1300", -offset), (cash, -value)], total, info
    require(value > 0, "Enter a positive amount.")
    if purpose == "Transfer":
        destination = field(data, "destination", 12)
        require(
            destination != cash
            and c.account_set.filter(code=destination, book__in=["cash", "bank"]).exists(),
            "Choose two different cash or bank accounts.",
        )
        entries = [(destination, value), (cash, -value)]
    elif purpose == "Deposit":
        entries = [("1010", value), ("1000", -value)]
    elif purpose == "Withdrawal":
        entries = [("1000", value), ("1010", -value)]
    elif purpose == "Borrow":
        entries = [(cash, value), ("2300", -value)]
    elif purpose == "Repay":
        require(
            not c.document_set.filter(
                kind="funds", data__purpose="Repay", day__gt=day, reversal__isnull=True
            ).exists(),
            "Record loan repayments in date order.",
        )
        require(
            value <= -balances(c, day, ["2300"]).get("2300", 0),
            "Principal exceeds the loan balance.",
        )
        interest = amount(data.get("interest"))
        code = data.get("account")
        require(
            not interest
            or (code not in CONTROL and c.account_set.filter(code=code, kind="Expense").exists()),
            "Choose an interest expense account.",
        )
        entries = [("2300", value), (code, interest), (cash, -value - interest)]
        info.update(interest=interest, principal=value)
        value += interest
    elif purpose == "Capital":
        entries = [(cash, value), ("3000", -value)]
    elif purpose == "Drawings":
        entries = [("3200", value), (cash, -value)]
    else:
        raise ValueError("Select a transfer type.")
    return entries, value, info


def installment_day(start, index):
    year, month = divmod(start.year * 12 + start.month - 1 + index, 12)
    return date(year, month + 1, min(start.day, calendar.monthrange(year, month + 1)[1]))


def installment_value(s):
    return rounded(s.total * (s.posted + 1), s.months) - rounded(s.total * s.posted, s.months)


def undo_installment(c, doc, day):
    s = fetch(Schedule, c, doc.data["schedule"])
    require(
        s.posted == doc.data["installment"] and not s.stopped,
        "Only the latest installment of an active schedule can be reversed.",
    )
    require(day == doc.day, "Reverse an installment on its original date.")
    s.posted -= 1
    s.automatic = None
    s.due = doc.day
    s.save()


def schedule_action(c, user, action, data):
    if action == "schedule":
        day = read_day(data.get("start"))
        months = amount(data.get("months"), 1)
        total = amount(data.get("total"))
        require(not c.lock or day > c.lock, "That period is locked.")
        require(
            1 <= months <= 120 and months <= total <= LIMIT,
            "Choose 1–120 months and at least one paisa per month.",
        )
        read_day(str(installment_day(day, months - 1)))
        debit, credit = [c.account_set.get(code=field(data, k, 12)) for k in ("debit", "credit")]
        require(
            debit != credit
            and not {debit.code, credit.code} & CONTROL
            and not any(a.code.startswith("LN") for a in (debit, credit)),
            "Select two different non-control accounts.",
        )
        method = data.get("method", "General")
        types = {
            "Prepaid expense": ("Expense", "Asset"),
            "Deferred income": ("Liability", "Income"),
            "Accrued expense": ("Expense", "Liability"),
            "Accrued income": ("Asset", "Income"),
        }
        if method != "General":
            require(
                method in types
                and types[method] == (debit.kind, credit.kind)
                and not debit.book
                and not credit.book,
                "Choose the matching non-cash ledger classes.",
            )
        memo = field(data, "memo", 250)
        if method != "General":
            memo = f"{method} · {memo}"
            require(len(memo) <= 250, "Shorten the schedule description.")
        s = Schedule.objects.create(
            automatic=user if data.get("automatic") == "yes" else None,
            company=c,
            start=day,
            due=day,
            memo=memo,
            total=total,
            months=months,
            debit=debit,
            credit=credit,
        )
        return f"Created schedule #{s.pk} · {months} installments", {"id": s.pk}
    s = fetch(Schedule, c, data.get("id"))
    require(
        not s.stopped and s.due and str(s.due) == data.get("due"),
        "Schedule changed. Refresh first.",
    )
    if action == "stop_schedule":
        s.stopped = True
        s.save()
        return f"Stopped schedule #{s.pk} · {field(data, 'reason', 250)}", {}
    value = str(Decimal(installment_value(s)) / 100)
    payload = dict(
        day=str(s.due),
        memo=f"{s.memo} · {s.posted + 1}/{s.months}",
        lines=[
            {"account": s.debit.code, "debit": value},
            {"account": s.credit.code, "credit": value},
        ],
    )
    doc = post(c, user, "journal", payload, schedule=s)
    s.posted += 1
    s.due = installment_day(s.start, s.posted) if s.posted < s.months else None
    s.save()
    return f"Schedule #{s.pk} · {doc.number}", {"doc": doc.pk}


def fiscal_end(day):
    current = bs.date.from_datetime_date(day)
    return bs.date(current.year + int(current.month >= 4), 4, 1).to_datetime_date() - timedelta(
        days=1
    )


def closing_preview(c):
    # The first unlocked fiscal end with activity is next. Include unappropriated
    # results from legacy locks, without rewriting locked dates.
    oldest = (
        c.document_set.exclude(kind="quote").order_by("day").values_list("day", flat=True).first()
    )
    require(oldest, "Post an accounting entry before closing.")
    start = max(oldest, c.lock + timedelta(days=1)) if c.lock else oldest
    day = fiscal_end(start)
    require(day < localdate(), f"The next fiscal year ends on {day}. Close after that date.")
    before = snapshot(c, day)
    rows = [
        [code, name, -v]
        for code, name, kind, v in before["balances"]
        if kind in ("Income", "Expense") and v
    ]
    net = sum(row[2] for row in rows)
    if net:
        rows.append(["3100", "Retained earnings", -net])
    token = hashlib.sha256(
        json.dumps([c.pk, str(c.lock), before, c.event_set.count()]).encode()
    ).hexdigest()
    return dict(day=str(day), net=net, rows=rows, token=token)


def finance(c, user, role, action, data):
    if action == "journal":
        day = read_day(data.get("day"))
        require(
            day <= localdate() and (not c.lock or day > c.lock),
            "Choose an open posting date through today.",
        )
        entries, total = journal_lines(c, data)
        payload = dict(
            day=str(day),
            memo=field(data, "memo", 350),
            lines=[
                dict(
                    account=code,
                    debit=str(Decimal(max(0, value)) / 100),
                    credit=str(Decimal(max(0, -value)) / 100),
                )
                for code, value in entries
            ],
        )
        if data.get("project"):
            payload["project"] = fetch(Project, c, data["project"]).pk
        from .engine import project_share

        if data.get("series"):
            from .models import Series

            payload["series"] = fetch(Series, c, data["series"]).pk
        payload.update(project_share(c, data))
        threshold = c.preferences.get("second_review", 0)
        two_stage = bool(threshold and total >= threshold)
        if two_stage:
            reviewers = [
                m
                for m in c.membership_set.filter(
                    role__in=["Owner", "Accountant"], user__is_active=True
                ).exclude(user=user)
                if not m.access.get("requests_only")
                and "journal_review" not in m.access.get("denied", [])
            ]
            require(len(reviewers) >= 2, "Two other authorized reviewers are required.")
        req = JournalRequest.objects.create(
            company=c, author=user, day=day, payload=payload, total=total, two_stage=two_stage
        )
        return f"Submitted journal #{req.pk} for review", {"pending": req.pk}
    if action == "journal_review":
        req = fetch(JournalRequest, c, data.get("id"))
        require(
            req.status == "Pending" and req.author != user,
            "A different reviewer must decide a pending journal.",
        )
        require(req.first_approver_id != user.pk, "Another reviewer must make the final decision.")
        if req.two_stage and not req.first_approver_id and data.get("decision") == "Approved":
            from django.utils.timezone import now

            req.first_approver = user
            req.first_approved_at = now()
            req.save(update_fields=["first_approver", "first_approved_at"])
            return f"First approval for journal #{req.pk}", {"pending": req.pk}
        if req.two_stage and data.get("decision") == "Approved":
            first = c.membership_set.filter(
                user_id=req.first_approver_id,
                role__in=["Owner", "Accountant"],
                user__is_active=True,
            ).first()
            require(
                first
                and not first.access.get("requests_only")
                and "journal_review" not in first.access.get("denied", []),
                "First approval expired. Reject and resubmit.",
            )
        req.reviewer = user
        req.status = field(data, "decision", 12)
        require(req.status in ("Approved", "Rejected"), "Choose an approval decision.")
        result = {}
        if req.status == "Approved":
            req.voucher = post(c, user, "journal", req.payload, approved=True)
            result["doc"] = req.voucher_id
        else:
            req.reason = field(data, "reason", 250)
        req.save()
        return (
            f"{req.status} journal #{req.pk} · {req.voucher.number if req.voucher else req.reason}",
            result,
        )

    require(role == "Owner", "Only the owner may perform this action.")
    if action == "pay_run":
        rows = data.get("employees")
        require(isinstance(rows, list) and 1 <= len(rows) <= 100, "Select 1–100 employees per run.")
        period = field(data, "period", 7)
        from .payroll import salary_window

        calendar_type = data.get("calendar", "AD")
        require(
            salary_window(period, calendar_type)[0] <= read_day(data.get("day")),
            "Salary month starts after the posting date.",
        )
        ids = []
        for row in rows:
            require(isinstance(row, dict) and row.get("employee"), "Select an employee.")
            doc = post(
                c,
                user,
                "payroll",
                dict(
                    day=data.get("day"),
                    period=period,
                    calendar=calendar_type,
                    fund_revision=data.get("fund_revision"),
                    cash=data.get("cash"),
                    employee=row["employee"],
                    pay_version=row.get("pay_version"),
                    amount=row.get("amount"),
                    tds=row.get("tds"),
                    **{
                        key: data.get(key)
                        for key in (
                            "SSF_employee",
                            "SSF_employer",
                            "PF_employee",
                            "PF_employer",
                            "CIT_employee",
                            "CIT_employer",
                        )
                    },
                ),
            )
            ids.append(doc.pk)
        return f"Salary batch · {period} · {len(ids)} payments", {"payments": ids}
    if action == "journal_policy":
        flag = data.get("review")
        require(flag in ("yes", "no"), "Choose a policy.")
        require(
            flag == "no"
            or any(
                not access.get("requests_only") and "journal_review" not in access.get("denied", [])
                for access in c.membership_set.filter(
                    role="Accountant", user__is_active=True
                ).values_list("access", flat=True)
            ),
            "Add an accountant authorized to approve journals first.",
        )
        threshold = (
            amount(data["second_review"])
            if "second_review" in data
            else c.preferences.get("second_review", 0)
        )
        require(
            flag == "yes" or not threshold or "second_review" not in data,
            "Enable journal review before setting a second approval.",
        )
        c.preferences["second_review"] = threshold if flag == "yes" else 0
        c.review_journals = flag == "yes"
        guard = data.get(
            "resolve_before_close", "yes" if c.preferences.get("resolve_before_close") else "no"
        )
        require(guard in ("yes", "no"), "Choose a closing policy.")
        c.preferences["resolve_before_close"] = guard == "yes"
        c.save(update_fields=["review_journals", "preferences"])
        return (
            f"Manual journal review {flag} · Second review threshold {c.preferences['second_review'] / 100:.2f} · Resolve before close {guard}",
            {},
        )
    if action == "credit_limit":
        party = fetch(Party, c, data.get("party"))
        require(party.kind == "customer", "Select a customer.")
        value = data.get("limit")
        require(isinstance(value, str), "Enter a limit or leave blank.")
        from .masters import check_revision

        if "revision" in data:
            check_revision(party, data)
        party.credit_limit = None if value == "" else amount(value)
        party.revision += 1
        party.save(update_fields=["credit_limit", "revision"])
        return f"Customer #{party.id} credit limit → {value or 'unlimited'}", {}
    if action == "fiscal_close":
        preview = closing_preview(c)
        require(
            data.get("token_id") == preview["token"] and data.get("confirm") == preview["day"],
            "Review the latest balances and enter the exact closing date.",
        )
        day = read_day(preview["day"])
        closing = [(code, value) for code, name, value in preview["rows"]]
        result = {}
        if closing:
            doc = post(
                c,
                user,
                "year_end",
                {"day": str(day), "memo": f"Fiscal close through {day}"},
                closing=closing,
            )
            result["doc"] = doc.pk
        result["closed"] = {**snapshot(c, day), "earnings": preview["net"], "annual": True}
        c.lock = day
        c.save(update_fields=["lock"])
        return f"Closed fiscal year through {day} · net NPR {preview['net'] / 100:,.2f}", result
    return schedule_action(c, user, action, data)


def finance_state(c, role):
    schedules = []
    for s in c.schedule_set.select_related("debit", "credit").order_by("due", "pk"):
        schedules.append(
            dict(
                id=s.pk,
                automatic=bool(s.automatic_id),
                start=s.start,
                due=s.due,
                memo=s.memo,
                posted=s.posted,
                months=s.months,
                total=s.total,
                stopped=s.stopped,
                debit=s.debit.code,
                credit=s.credit.code,
                amount=installment_value(s) if s.due else 0,
                remaining=s.total - rounded(s.total * s.posted, s.months),
            )
        )
    reviews = (
        []
        if role not in ("Owner", "Accountant")
        else list(
            c.journalrequest_set.order_by("-pk").values(
                "id",
                "day",
                "author__username",
                "reviewer__username",
                "first_approver__username",
                "two_stage",
                "status",
                "total",
                "payload",
                "reason",
                "voucher_id",
            )
        )
    )
    return dict(schedules=schedules, reviews=reviews, reviewJournals=c.review_journals)


def depreciation_value(info, basis, index):
    life = info["life"]

    def cumulative(n):
        if info.get("depreciation_method") == "Sum of digits":
            return rounded(basis * n * (2 * life - n + 1), life * (life + 1))
        return rounded(basis * n, life)

    return cumulative(index) - cumulative(index - 1)
