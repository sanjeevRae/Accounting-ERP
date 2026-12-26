"""Explicit employee and employer contribution rates, stored on each salary voucher."""

from .engine import LIMIT, amount, require, rounded
from .models import Account


def payroll_entries(c, accounts, data, info, cash, gross, tds):
    base = (
        amount(data.get("contribution_base"))
        if data.get("contribution_base") not in ("", None)
        else gross
    )
    require(0 < base <= gross, "Contribution base must be positive and within gross salary.")
    policies = c.preferences.get("fund_policies", [])
    require(
        not policies or str(data.get("fund_revision")) == str(len(policies)),
        "Contribution rules changed. Refresh payroll.",
    )
    employee = employer = 0
    payables = []
    rates = {}
    for fund in ("SSF", "PF", "CIT"):
        worker = amount(data.get(fund + "_employee"))
        company = amount(data.get(fund + "_employer"))
        require(worker <= 10000 and company <= 10000, "Contribution rate cannot exceed 100%.")
        rule = c.preferences.get("funds", {}).get(str(info.get("employee")), {}).get(fund)
        if rule == "Required":
            require(worker or company, f"Enter {fund} contributions for this employee.")
        if rule == "Excluded":
            require(
                not worker and not company, f"Employee excluded from {fund}. Clear those rates."
            )
        if not (worker or company):
            continue
        policy = max(
            (
                rule
                for rule in reversed(policies)
                if rule["fund"] == fund and rule["effective"] <= str(data["day"])
            ),
            key=lambda r: r["effective"],
            default=None,
        )
        basis = base
        if policy and policy["mode"] == "Fixed":
            require(
                (worker, company) == (policy["employee"], policy["employer"]),
                f"Use the approved {fund} rates from {policy['effective']}.",
            )
            if policy["cap"]:
                basis = min(base, policy["cap"])
        deduction = rounded(basis * worker, 10000)
        expense = rounded(basis * company, 10000)
        require(deduction + expense > 0, "Contribution rounds to zero.")
        code = "PAY" + fund
        ledger, _ = Account.objects.get_or_create(
            company=c,
            code=code,
            defaults={"name": fund + " contributions payable", "kind": "Liability"},
        )
        require(
            ledger.kind == "Liability" and not ledger.book, "Check contribution payable ledger."
        )
        accounts[code] = ledger
        payables.append((code, -deduction - expense))
        rates[fund] = dict(
            employee_rate=worker,
            employer_rate=company,
            employee=deduction,
            employer=expense,
            basis=basis,
            policy=policy,
        )
        employee += deduction
        employer += expense
    net = gross - tds - employee
    require(net > 0 and gross + employer <= LIMIT, "Check take-home pay and contributions.")
    if rates:
        info.update(
            contributions=rates, contribution_base=base, net_pay=net, employer_cost=employer
        )
    return [("5200", gross + employer), (cash, -net), ("2200", -tds), *payables]


def attendance(c, data):
    from django.utils.timezone import localdate

    from .engine import fetch, read_day
    from .models import Attendance, Employee

    day = read_day(data.get("day"))
    employee = fetch(Employee, c, data.get("employee"))
    status = data.get("status")
    overtime = amount(data.get("overtime"), 1)
    require(
        status in ("Present", "Paid leave", "Unpaid leave", "Absent")
        and overtime <= 1440
        and (status == "Present" or not overtime),
        "Only present staff may record overtime in minutes.",
    )
    require(day <= localdate() and (not c.lock or day > c.lock), "Use an open day through today.")
    require(
        not paid_month(c, employee, day, day),
        "Salary already posted for this period.",
    )
    Attendance.objects.update_or_create(
        company=c, employee=employee, day=day, defaults=dict(status=status, overtime=overtime)
    )
    return f"Recorded attendance · #{employee.pk} · {day} · {status} · overtime {overtime} min"


def earnings(c, employee, period, data, info):
    from django.db.models import Count, Q, Sum

    start, end = salary_window(period, data.get("calendar", "AD"))
    rows = c.attendance_set.filter(employee=employee, day__range=(start, end))
    totals = rows.aggregate(
        minutes=Sum("overtime"),
        unpaid=Count("pk", filter=Q(status__in=["Unpaid leave", "Absent"])),
        recorded=Count("pk"),
    )
    require(totals["recorded"], "Record attendance before using attendance pay.")
    overtime = rounded((totals["minutes"] or 0) * amount(data.get("hour_rate")), 60)
    deduction = totals["unpaid"] * amount(data.get("day_rate"))
    bonus = amount(data.get("bonus"))
    allowances = amount(data.get("allowances"))
    basic = salary_at(employee, start)
    gross = basic + overtime + bonus + allowances - deduction
    require(0 < gross <= LIMIT, "Check salary and deductions.")
    require(
        gross == amount(data.get("amount")),
        "Salary or attendance changed. Review the current pay calculation.",
    )
    info.update(
        earnings=dict(
            basic=basic,
            overtime=overtime,
            bonus=bonus,
            allowances=allowances,
            deduction=deduction,
            **totals,
        )
    )
    return gross


def salary_window(period, calendar):
    import re
    from datetime import timedelta

    import nepali_datetime as bs

    from .engine import read_day

    require(
        calendar in ("AD", "BS") and re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", period),
        "Enter a salary month in YYYY-MM.",
    )
    y, m = map(int, period.split("-"))
    try:
        if calendar == "BS":
            start = bs.date(y, m, 1).to_datetime_date()
            following = bs.date(y + int(m == 12), m % 12 + 1, 1).to_datetime_date()
        else:
            start = read_day(period + "-01")
            following = read_day(f"{y + int(m == 12):04}-{m % 12 + 1:02}-01")
        return start, following - timedelta(days=1)
    except (ValueError, TypeError, IndexError, OverflowError, AssertionError):
        raise ValueError("Unsupported salary month.")


def paid_month(c, employee, start, end):
    # Prior AD vouchers have no calendar metadata. Both calendars must be checked at a transition.
    import nepali_datetime as bs
    from django.db.models import Q

    dates = (start, start + (end - start) // 2, end)
    months = {str(d)[:7] for d in dates}
    bs_months = {str(bs.date.from_datetime_date(d))[:7] for d in dates}
    return (
        c.document_set.filter(kind="payroll", data__employee=employee.pk, reversal__isnull=True)
        .filter(
            (
                Q(data__period__in=sorted(months))
                & (Q(data__calendar="AD") | Q(data__calendar__isnull=True))
            )
            | Q(data__calendar="BS", data__period__in=sorted(bs_months))
        )
        .exists()
    )


def salary_at(employee, start):
    salary = employee.salary
    for rev in reversed(employee.revisions):
        if rev["effective"] <= str(start):
            break
        salary = rev["before"]
    return salary


def revise(c, data):
    import nepali_datetime as bs
    from django.utils.timezone import localdate

    from .engine import fetch, field
    from .models import Employee

    employee = fetch(Employee, c, data.get("employee"))
    calendar = data.get("calendar", "AD")
    start, _ = salary_window(field(data, "period", 7), calendar)
    value = amount(data["salary"])
    require(
        value
        and value != employee.salary
        and str(data.get("pay_version")) == str(len(employee.revisions)),
        "Check the revised salary and current version.",
    )
    require(
        start <= localdate()
        and (not c.lock or start > c.lock)
        and (not employee.revisions or employee.revisions[-1]["effective"] < str(start)),
        "Choose a later effective month in the open period through today.",
    )
    for p in (
        c.document_set.filter(kind="payroll", data__employee=employee.pk, reversal__isnull=True)
        .values_list("data", flat=True)
        .iterator()
    ):
        require(
            salary_window(p["period"], p.get("calendar", "AD"))[1] < start,
            "Salary already posted for this or a later month.",
        )

    # Apply the new salary to the first full month of either calendar.
    def threshold(d):
        y, m = d.year, d.month
        if d.day > 1:
            y, m = y + int(m == 12), m % 12 + 1
        return f"{y:04}-{m:02}"

    employee.revisions.append(
        dict(
            effective=str(start),
            before=employee.salary,
            after=value,
            AD=threshold(start),
            BS=threshold(bs.date.from_datetime_date(start)),
            reason=field(data, "reason", 250),
        )
    )
    employee.salary = value
    employee.save(update_fields=["salary", "revisions"])
    return f"Revised pay · #{employee.pk} · {start}", {}
