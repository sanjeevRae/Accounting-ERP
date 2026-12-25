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
        deduction = rounded(base * worker, 10000)
        expense = rounded(base * company, 10000)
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
            employee_rate=worker, employer_rate=company, employee=deduction, employer=expense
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
        not c.document_set.filter(
            kind="payroll",
            data__employee=employee.pk,
            data__period=str(day)[:7],
            reversal__isnull=True,
        ).exists(),
        "Salary already posted for this period.",
    )
    Attendance.objects.update_or_create(
        company=c, employee=employee, day=day, defaults=dict(status=status, overtime=overtime)
    )
    return f"Recorded attendance · #{employee.pk} · {day} · {status} · overtime {overtime} min"


def earnings(c, employee, period, data, info):
    from django.db.models import Count, Q, Sum

    year, month = map(int, period.split("-"))
    rows = c.attendance_set.filter(employee=employee, day__year=year, day__month=month)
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
    gross = employee.salary + overtime + bonus + allowances - deduction
    require(0 < gross <= LIMIT, "Check salary and deductions.")
    require(
        gross == amount(data.get("amount")),
        "Salary or attendance changed. Review the current pay calculation.",
    )
    info.update(
        earnings=dict(
            basic=employee.salary,
            overtime=overtime,
            bonus=bonus,
            allowances=allowances,
            deduction=deduction,
            **totals,
        )
    )
    return gross
