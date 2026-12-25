"""Owner-only fiscal worksheets. No automatic journal or statutory rates."""

from datetime import timedelta

import nepali_datetime as bs
from django.db.models import Q
from django.utils.timezone import localdate

from .engine import amount, fetch, field, require, rounded
from .models import TaxPolicy


def progressive(taxable, bands):
    floor = tax = 0
    for cap, rate in bands:
        top = min(cap or taxable, taxable)
        tax += (top - floor) * rate
        floor = top
        if floor == taxable:
            break
    return tax


def boundaries(year):
    require(1975 <= year <= 2099, "Choose a supported BS fiscal year.")
    first = bs.date(year, 4, 1).to_datetime_date()
    end = bs.date(year + 1, 4, 1).to_datetime_date() - timedelta(days=1)
    require(first <= localdate(), "Fiscal year has not started.")
    return first, min(end, localdate()), end


def worksheet(c, data):
    year = amount(data.get("year"), 1)
    start, through, end = boundaries(year)
    active = (
        c.document_set.filter(day__range=(start, through))
        .filter(Q(reversal__isnull=True) | Q(reversal__day__gt=through))
        .order_by("day", "pk")
    )
    report = dict(year=year, start=str(start), through=str(through), complete=through == end)
    if data.get("method") == "salary":
        rule = fetch(TaxPolicy, c, data.get("policy"))
        require(
            rule.rules["category"] == "Salary" and rule.effective <= through,
            "Select an applicable salary rule.",
        )
        staff = {e.code: e for e in c.employee_set.all()}
        overrides = {}
        for line in field(data, "deductions", 20000, False).splitlines():
            code, sep, value = line.partition(",")
            require(
                sep and value.strip() and code in staff and code not in overrides,
                "Enter one employee code and deduction amount per line.",
            )
            overrides[code] = amount(value)
        gross = {}
        months = {}
        for d in active.filter(kind="payroll"):
            key = d.data.get("employee")
            row = gross.setdefault(key, [0, 0, 0])
            row[0] += d.total
            row[1] += d.data.get("tds", 0)
            row[2] += sum(r["employee"] for r in d.data.get("contributions", {}).values())
            month = str(bs.date.from_datetime_date(d.day))[:7]
            monthly = months.setdefault(month, [0, 0])
            monthly[0] += d.total
            monthly[1] += d.data.get("tds", 0)
        rows = []
        for code, e in staff.items():
            if e.pk not in gross:
                continue
            pay, withheld, funds = gross[e.pk]
            deduction = overrides.get(code, 0)
            taxable = max(pay - deduction, 0)
            liability = rounded(progressive(taxable, rule.rules["bands"]), 10000)
            rows.append(
                dict(
                    code=code,
                    name=e.name,
                    gross=pay,
                    tds=withheld,
                    funds=funds,
                    deduction=deduction,
                    taxable=taxable,
                    tax=liability,
                    difference=liability - withheld,
                )
            )
        report.update(rows=rows, unassigned=gross.get(None, [0, 0, 0]), months=months)
    else:
        require(data.get("method") == "pools", "Select worksheet.")
        # Each pool uses a separately supplied eligible portion of additions.
        pools = {}
        for line in field(data, "pools", 20000).splitlines():
            parts = [v.strip() for v in line.split(",")]
            require(
                len(parts) == 4 and all(parts) and parts[0] not in pools,
                "Use pool, opening, rate %, eligible additions %.",
            )
            key, opening, rate, weight = parts
            rate, weight = amount(rate), amount(weight)
            require(max(rate, weight) <= 10000, "Percentages must be between zero and 100.")
            pools[key] = dict(
                name=key,
                opening=amount(opening),
                rate=rate,
                weight=weight,
                additions=0,
                disposals=0,
            )
        assignments = {}
        for line in field(data, "assets", 50000, False).splitlines():
            ref, sep, key = line.partition(",")
            require(
                sep and ref not in assignments and key.strip() in pools,
                "Assign each asset voucher to a defined pool once.",
            )
            assignments[ref] = key.strip()
        assets = dict(
            c.document_set.filter(kind="asset", day__lte=through).values_list("id", "number")
        )
        require(set(assignments) <= set(assets.values()), "Unknown asset voucher.")
        unassigned = []
        for d in active.filter(kind__in=["asset", "disposal"]):
            if d.kind == "asset" and d.data.get("migration"):
                continue
            ref = d.number if d.kind == "asset" else assets[d.data["asset"]]
            key = assignments.get(ref)
            value = d.total if d.kind == "asset" else d.data["proceeds"]
            if not key:
                unassigned.append(dict(asset=ref, number=d.number, value=value))
            else:
                pools[key]["additions" if d.kind == "asset" else "disposals"] += value
        for p in pools.values():
            balance = p["opening"] + p["additions"] - p["disposals"]
            basis = balance - p["additions"] + rounded(p["additions"] * p["weight"], 10000)
            deduction = rounded(max(0, basis) * p["rate"], 10000)
            p.update(basis=basis, depreciation=deduction, closing=balance - deduction)
        report.update(rows=list(pools.values()), unassigned=unassigned)
    return report
