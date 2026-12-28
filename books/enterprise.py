"""Optional policies. Every mutation runs with the company row locked."""

import hashlib
import json
import re
from datetime import timedelta

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Q, Sum
from django.utils.timezone import localdate

from .engine import amount, fetch, field, read_day, require, rounded
from .models import (
    Account,
    Approval,
    BranchWorksheet,
    Company,
    Employee,
    Entry,
    Party,
    Product,
    TaxPolicy,
    book_memberships,
)

actions = {
    "fund_policy",
    "eligibility",
    "series",
    "tax_policy",
    "product_policy",
    "request_goods",
    "decide",
    "portal",
    "preferences",
    "permissions",
    "department_budget",
}


def rules_from(data):
    kind = field(data, "category", 16)
    require(kind in ("Salary", "Withholding"), "Select tax category.")
    bands = []
    floor = 0
    for line in field(data, "bands", 2000).splitlines():
        cap, sep, rate = line.partition(",")
        require(
            rate.strip() and floor is not None, "Check the rate and put the unlimited band last."
        )
        rate = amount(rate)
        cap = None if cap.strip() == "*" else amount(cap)
        require(
            sep and rate <= 10000 and (cap is None or cap > floor),
            "Use increasing annual upper bounds and rates up to 100%.",
        )
        bands.append([cap, rate])
        floor = cap
    require(
        floor is None and (kind == "Salary" or len(bands) == 1),
        "Finish with *,rate. Withholding uses a single rate.",
    )
    return dict(category=kind, bands=bands)


def apply_tax(c, day, kind, data, info, base):
    if not data.get("tax_policy"):
        return data
    policy = fetch(TaxPolicy, c, data["tax_policy"])
    current = (
        c.taxpolicy_set.filter(name=policy.name, effective__lte=day).order_by("-effective").first()
    )
    require(
        current == policy and not any(amount(data.get(k)) for k in ("tds", "tds_rate")),
        "Select the current tax rule and clear manual TDS.",
    )
    rules = policy.rules
    salary = kind == "payroll"
    require((rules["category"] == "Salary") == salary, "Check the tax category.")
    info.update(policy=policy.pk, policy_name=policy.name)
    if not salary:
        rate = rules["bands"][0][1]
        require(rate, "Use manual zero for an exempt transaction.")
        return {**data, "tds_rate": f"{rate // 100}.{rate % 100:02}"}
    deduction = amount(data.get("annual_deduction"))
    taxable = max(0, 12 * base - deduction)
    from .worksheets import progressive

    tax = progressive(taxable, rules["bands"])
    monthly = rounded(tax, 120000)
    info.update(annual_deduction=deduction, taxable_salary=taxable, annual_tax=rounded(tax, 10000))
    return {**data, "tds": f"{monthly // 100}.{monthly % 100:02}"}


def advance(c, accounts, data, cash, day):
    employee = fetch(Employee, c, data.get("employee"))
    code = "STAFF"
    accounts[code], _ = Account.objects.get_or_create(
        company=c, code=code, defaults={"name": "Employee advances and loans", "kind": "Asset"}
    )
    value = amount(data.get("amount"))
    require(value > 0, "Enter the advance or repayment.")
    docs = c.document_set.filter(kind="staff_advance", data__employee=employee.pk)
    require(
        not docs.filter(Q(day__gt=day) | Q(reversal__day__gt=day)).exists(),
        "Check later employee transactions.",
    )
    purpose = field(data, "purpose", 16)
    require(purpose in ("Loan", "Advance", "Recovery"), "Select an advance type.")
    if purpose == "Recovery":
        outstanding = sum(d.data["principal"] for d in docs.filter(reversal__isnull=True))
        require(value <= outstanding, "Recovery exceeds employee balance.")
        value = -value
    return (
        abs(value),
        [(code, value), (cash, -value)],
        dict(employee=employee.pk, principal=value, purpose=purpose),
    )


def leave_used(c, employee, year):
    return sum(
        r["days"]
        for r in c.approval_set.filter(
            kind="Leave", details__employee=employee.pk, details__year=year
        )
        .exclude(status="Rejected")
        .values_list("details", flat=True)
    )


def entitlement(link, year, today):
    if not link.monthly:
        return link.allowance
    # Whole days available at the start of each AD month. No borrowing from future years.
    return link.allowance * today.month // 12 if year == today.year else 0


@transaction.atomic
def leave(user, data):
    c = Company.objects.select_for_update().get(pk=data["cid"])
    link = c.portal_set.get(user=user, employee__isnull=False)
    start, end = read_day(data.get("start")), read_day(data.get("end"))
    days = (end - start).days + 1
    require(
        start >= localdate()
        and start.year == end.year
        and 0
        < days
        <= entitlement(link, start.year, localdate()) - leave_used(c, link.employee, start.year),
        "Check dates and available leave in this calendar year.",
    )
    require(
        not c.approval_set.filter(
            kind="Leave",
            details__employee=link.employee_id,
            details__start__lte=str(end),
            details__end__gte=str(start),
        )
        .exclude(status="Rejected")
        .exists(),
        "Leave already requested for these dates.",
    )
    request = c.approval_set.create(
        author=user,
        kind="Leave",
        details=dict(
            employee=link.employee_id,
            name=link.employee.name,
            year=start.year,
            start=str(start),
            end=str(end),
            days=days,
            memo=field(data, "memo", 250),
        ),
    )
    return {"id": request.pk}


def portal_state(user):
    result = []
    for link in user.portal_set.select_related("company", "employee", "party"):
        c = link.company
        docs = c.document_set.filter(reversal__isnull=True).exclude(kind="reversal")
        row = dict(cid=c.pk, company=c.name)
        if link.employee_id:
            docs = docs.filter(kind="payroll", data__employee=link.employee_id)
            row.update(
                name=link.employee.name,
                leave=entitlement(link, localdate().year, localdate())
                - leave_used(c, link.employee, localdate().year),
                requests=list(
                    c.approval_set.filter(
                        author=user, kind="Leave", details__employee=link.employee_id
                    ).values("details", "status", "decision")
                ),
            )
        else:
            row.update(name=link.party.name)
            docs = docs.filter(
                party=link.party,
                kind__in=[
                    "sale",
                    "purchase",
                    "receipt",
                    "payment",
                    "credit",
                    "debit",
                    "advance",
                    "pos",
                ],
            )
        row["docs"] = list(
            docs.order_by("-day", "-pk").values("day", "number", "total", "tax", "kind", "due")[
                :250
            ]
        )
        result.append(row)
    return result


def enterprise(c, member, data):
    user = member.user
    a = data["action"]
    if a == "request_goods":
        require(
            not c.preferences.get("two") or member.role != "Owner",
            "Ask another user to submit the request so the owner can provide final approval.",
        )
        product = fetch(Product, c, data.get("product"))
        qty = amount(data.get("qty"), 1000)
        require(qty, "Enter a positive quantity.")
        req = c.approval_set.create(
            kind="Requisition",
            author=user,
            details=dict(
                product=product.pk,
                name=product.name,
                qty=qty,
                memo=field(data, "memo", 250),
                department=member.access.get("department", ""),
                two=c.preferences.get("two", False),
                by_owner=member.role == "Owner",
            ),
        )
        return f"Purchase requisition #{req.pk}", {"id": req.pk}
    if a == "decide":
        req = fetch(Approval, c, data.get("id"))
        require(
            req.author != user and req.reviewer != user and req.status in ("Pending", "Reviewed"),
            "A different reviewer is required.",
        )
        first = req.status == "Pending" and req.details.get("two")
        if first:
            require(member.role == "Accountant", "The owner must be reserved for final approval.")
        elif member.role != "Owner":
            require(
                req.kind == "Requisition"
                and not req.details.get("two")
                and c.membership_set.filter(user=req.author, role="Owner").exists(),
                "Owner approval required.",
            )
        decision = field(data, "status", 12)
        require(decision in ("Approved", "Rejected"), "Select a decision.")
        if first and decision == "Approved":
            req.reviewer = user
            decision = "Reviewed"
        req.status = decision
        req.decision += f"{user.username} · {decision} · {field(data, 'memo', 250)}\n"
        req.save()
        return f"{req.kind} #{req.pk} · {decision}", {}
    require(member.role == "Owner", "Only the owner can change policies.")
    if a == "series":
        prefix = field(data, "prefix", 8).upper()
        n = amount(data.get("start"), 1)
        require(
            re.fullmatch("[A-Z0-9]{1,8}", prefix) and 0 < n <= 999999999,
            "Check prefix and starting number.",
        )
        c.series_set.create(name=field(data, "name", 60), prefix=prefix, next_number=n)
        return "Added journal series " + prefix, {}
    if a == "product_policy":
        from .inventory import attributes

        product = fetch(Product, c, data.get("product"))
        fields = attributes({**data, "unit": product.unit})
        require(
            product.costing == fields["costing"] or not product.movement_set.exists(),
            "Costing is fixed after the first movement.",
        )
        for k, v in fields.items():
            setattr(product, k, v)
        if "revision" in data:
            require(
                str(data["revision"]) == str(product.revision),
                "Item changed. Reload before editing.",
            )
        product.revision += 1
        product.save(update_fields=[*fields, "revision"])
        return "Changed stock policy " + product.sku, {}
    if a == "tax_policy":
        name = field(data, "name", 80)
        c.taxpolicy_set.create(
            effective=read_day(data["effective"]), name=name, rules=rules_from(data)
        )
        return "Added tax rule " + name, {}
    if a == "portal":
        person = User.objects.get(username=field(data, "username", 100))
        if data.get("profile") == "remove":
            c.portal_set.filter(user=person).delete()
            return "Revoked portal access for " + person.username, {}
        require(
            not person.membership_set.exists(), "Use a dedicated portal login without book access."
        )
        key, pk = field(data, "profile", 32).split("-")
        require(key in ("employee", "party"), "Select a profile.")
        allowance = amount(data.get("allowance"), 1)
        require(allowance <= 366, "Check annual leave.")
        monthly = key == "employee" and data.get("monthly") == "yes"
        if key == "employee":
            employee = fetch(Employee, c, pk)
            require(
                not c.portal_set.filter(employee=employee).exclude(user=person).exists(),
                "This employee already has a portal login.",
            )
            today = localdate()
            limit = allowance * today.month // 12 if monthly else allowance
            require(
                leave_used(c, employee, today.year) <= limit
                and leave_used(c, employee, today.year + 1) <= (0 if monthly else allowance),
                "Leave already requested exceeds the new entitlement.",
            )
        c.portal_set.update_or_create(
            user=person,
            defaults=dict(
                employee=employee if key == "employee" else None,
                monthly=monthly,
                party=fetch(Party, c, pk) if key == "party" else None,
                allowance=allowance,
            ),
        )
        return "Updated portal access for " + person.username, {}
    if a == "permissions":
        target = c.membership_set.get(
            user__username=field(data, "username", 100), role="Accountant"
        )
        controls = {
            "journal_review",
            "journal",
            "funds",
            "clear",
            "reversal",
            "payment",
            "tax_payment",
            "statement",
            "voucher_review",
            "period_decision",
            "confirm_balance",
            "open_shift",
        }
        denied = data.get("denied", target.access.get("denied", []))
        require(
            isinstance(denied, list) and all(isinstance(k, str) and k in controls for k in denied),
            "Invalid permissions.",
        )
        mode = data.get(
            "requests_only",
            "department"
            if target.access.get("ledger_projects")
            else "yes"
            if target.access.get("requests_only")
            else "no",
        )
        require(mode in ("yes", "no", "department"), "Choose an access level.")
        department = (
            field(data, "department", 80, False)
            if "department" in data
            else target.access.get("department", "")
        )
        projects = []
        if mode == "department":
            projects = data.get("ledger_projects", target.access.get("ledger_projects"))
            require(
                department
                and isinstance(projects, list)
                and 1 <= len(projects) <= 100
                and all(type(p) is int and 0 < p < 2**53 for p in projects)
                and c.project_set.filter(pk__in=projects).count() == len(projects),
                "Name the department and select its projects.",
            )
        target.access = dict(
            denied=sorted(set(denied)),
            department=department,
            ledger_projects=sorted(projects),
            requests_only=mode != "no",
        )
        target.save(update_fields=["access"])
        return (
            f"Changed posting rights for {target.user.username} · Request restriction {mode} · Projects {len(projects)} · Restricted "
            + (", ".join(target.access["denied"]) or "none"),
            {},
        )
    prefs = c.preferences
    if a == "fund_policy":
        fund = field(data, "fund", 3)
        day = read_day(data.get("effective"))
        require(
            fund in ("SSF", "PF", "CIT") and (not c.lock or day > c.lock),
            "Choose a fund and an open effective date.",
        )
        require(
            not c.document_set.filter(kind="payroll", day__gte=day, reversal__isnull=True).exists(),
            "Use a date after posted salaries.",
        )
        manual = field(data, "mode", 12)
        require(manual in ("Manual", "Fixed"), "Choose a rate policy.")
        employee = amount(data.get("worker"))
        employer = amount(data.get("business"))
        cap = amount(data.get("cap"))
        if manual == "Fixed":
            require(
                max(employee, employer) <= 10000 and (employee or employer),
                "Enter at least one nonzero rate up to 100%.",
            )
        else:
            require(not (employee or employer or cap), "Clear the rates and cap for manual entry.")
        rules = prefs.setdefault("fund_policies", [])
        rules.append(
            dict(
                fund=fund,
                effective=str(day),
                mode=manual,
                employee=employee,
                employer=employer,
                cap=cap,
                reference=field(data, "reference", 100),
            )
        )
        c.save(update_fields=["preferences"])
        return f"Updated {fund} contribution policy #{len(rules)} from {day}", {}
    if a == "eligibility":
        staff = fetch(Employee, c, data.get("employee"))
        funds = {}
        for name in ("SSF", "PF", "CIT"):
            rule = field(data, name, 10)
            require(
                rule in ("Optional", "Required", "Excluded"), "Select eligibility for each fund."
            )
            funds[name] = rule
        prefs.setdefault("funds", {})[str(staff.pk)] = funds
    elif a == "department_budget":
        dept = field(data, "department", 80)
        year = amount(data["year"], 1)
        require(2000 <= year <= 2100, "Check AD year.")
        prefs.setdefault("budgets", {}).setdefault(str(year), {})[dept] = amount(data["amount"])
    else:
        prefs.update(two=data.get("two") == "yes", bilingual=data.get("bilingual") == "yes")
    c.save(update_fields=["preferences"])
    return "Updated company preferences", {}


def combined(user, data):
    """Combine selected branch books by code, checking classification and access."""
    start, end = read_day(data["start"]), read_day(data["end"])
    ids = data["branches"]
    require(
        start <= end
        and isinstance(ids, list)
        and 1 <= len(ids) <= 50
        and all(type(i) is int for i in ids),
        "Check branches and dates.",
    )
    names = dict(
        book_memberships(user)
        .filter(company_id__in=ids)
        .order_by("company_id")
        .values_list("company_id", "company__name")
    )
    require(len(names) == len(ids), "Duplicate or unavailable branch.")
    before = start - (end - start) - timedelta(days=1)
    cols = {}
    for code, name, kind, book in Account.objects.filter(company_id__in=ids).values_list(
        "code", "name", "kind", "book"
    ):
        row = cols.setdefault(
            code, dict(code=code, name=name, kind=kind, book=book, current=0, prior=0, closing=0)
        )
        require(
            (row["name"], row["kind"], row["book"]) == (name, kind, book),
            f"Align branch charts first. Account {code} differs.",
        )
    entries = Entry.objects.filter(document__company_id__in=ids, document__day__lte=end)
    operating = ~Q(document__kind="year_end")
    for r in entries.values("account__code").annotate(
        closing=Sum("amount"),
        current=Sum("amount", filter=operating & Q(document__day__gte=start)),
        prior=Sum(
            "amount", filter=operating & Q(document__day__gte=before, document__day__lt=start)
        ),
    ):
        cols[r.pop("account__code")].update({k: v or 0 for k, v in r.items()})
    # Worksheet only. A balanced intercompany entry changes the group result
    # without altering any branch's statutory books.
    from .branches import DUE, eliminate

    eliminations = eliminate(entries, cols, ids, start, before)
    for line in field(data, "eliminations", 6000, False).splitlines():
        parts = [v.strip() for v in line.split(",", 3)]
        require(
            len(parts) == 4 and parts[3], "Enter debit code, credit code, amount and explanation."
        )
        dr, cr, raw, note = parts
        value = amount(raw)
        require(
            len(ids) > 1
            and value
            and dr != cr
            and dr in cols
            and cr in cols
            and dr not in DUE
            and cr not in DUE,
            "Check branch selection, ledger codes and amounts.",
        )
        for code, n in ((dr, value), (cr, -value)):
            row = cols[code]
            row["closing"] += n
            row["current"] += n
            row["eliminated"] = row.get("eliminated", 0) + n
        eliminations.append(dict(debit=dr, credit=cr, amount=value, memo=note))
    report = dict(
        eliminations=eliminations,
        rows=sorted(cols.values(), key=lambda row: row["code"]),
        branches=list(names.values()),
        previous=str(before),
    )
    digest = json.dumps([sorted(ids), str(start), str(end), report], sort_keys=True)
    report["token"] = hashlib.sha256(digest.encode()).hexdigest()
    return report


def retain_worksheet(m, data):
    from .periods import fingerprint

    report = combined(m.user, data)
    require(m.company_id in data["branches"], "Include this company when saving a worksheet.")
    require(data.get("token") == report["token"], "The comparison changed. Run it again.")
    obj = BranchWorksheet.objects.create(
        company=m.company,
        author=m.user,
        title=field(data, "title", 100),
        start=read_day(data["start"]),
        end=read_day(data["end"]),
        branches=sorted(data["branches"]),
        eliminations=field(data, "eliminations", 6000, False),
        report=report,
    )
    return f"Saved branch comparison #{obj.pk}", dict(
        branch_sheet=obj.pk, evidence_hash=fingerprint(obj)
    )


def worksheets(user, data):
    ids = set(book_memberships(user).values_list("company_id", flat=True))
    cid = int(data["cid"])
    require(cid in ids, "No access to this company.")
    sheets = BranchWorksheet.objects.filter(company_id=cid, author=user).order_by("-pk")
    if data.get("id"):
        sheet = sheets.filter(pk=int(data["id"])).first()
        require(sheet and ids.issuperset(sheet.branches), "Worksheet unavailable.")
        return dict(
            start=sheet.start,
            end=sheet.end,
            branches=sheet.branches,
            eliminations=sheet.eliminations,
            report=sheet.report,
            title=sheet.title,
        )
    rows = []
    for item in sheets.values("id", "title", "start", "end", "created", "branches").iterator(
        chunk_size=50
    ):
        if ids.issuperset(item.pop("branches")):
            rows.append(item)
            if len(rows) >= 50:
                break
    return dict(rows=rows)
