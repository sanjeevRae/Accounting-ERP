"""Fixed-rate term loans. Each drawdown has its own controlled liability ledger."""

from decimal import ROUND_HALF_UP, Decimal, localcontext

from django.utils.timezone import localdate

from .engine import CONTROL, LIMIT, amount, fetch, field, read_day, require, rounded
from .finance import installment_day
from .models import Account, Document


def amortize(principal, terms):
    """Nominal annual rate in basis points, equal monthly periods, integer paisa."""
    first = read_day(terms["first_due"])
    rate, months = terms["annual_rate"], terms["months"]
    payment = None
    if terms["method"] == "emi" and rate:
        with localcontext() as ctx:
            ctx.prec = 40
            monthly = Decimal(rate) / 120000
            payment = int(
                (principal * monthly / (1 - (1 + monthly) ** -months)).to_integral_value(
                    rounding=ROUND_HALF_UP
                )
            )
    balance = principal
    rows = []
    for i in range(1, months + 1):
        interest = rounded(balance * rate, 120000)
        if i == months:
            portion = balance
        elif payment is not None:
            portion = payment - interest
        else:
            portion = rounded(principal * i, months) - rounded(principal * (i - 1), months)
        require(
            0 < portion <= balance and portion + interest <= LIMIT,
            "These terms produce an invalid installment. Check the rate, term and amount.",
        )
        balance -= portion
        rows.append(
            dict(
                number=i,
                due=str(installment_day(first, i - 1)),
                principal=portion,
                interest=interest,
                payment=portion + interest,
                remaining=balance,
            )
        )
    read_day(rows[-1]["due"])
    return rows


def terms_for(c, data, day):
    principal = amount(field(data, "amount", 25))
    months = amount(field(data, "months", 3), 1)
    rate = amount(field(data, "annual_rate", 8))
    method = data.get("method")
    first = read_day(data.get("first_due"))
    require(
        1 <= months <= 360 and principal >= months,
        "Choose 1–360 months and at least one paisa per month.",
    )
    require(
        rate <= 10000 and method in ("emi", "equal_principal"),
        "Select a repayment method and an annual rate from 0 to 100%.",
    )
    require(
        day < first <= installment_day(day, 1),
        "First payment must be after disbursement and within one calendar month.",
    )
    lender, ref = field(data, "lender", 80), field(data, "reference", 60)
    require(
        not c.document_set.filter(
            kind="loan", data__reference__iexact=ref, reversal__isnull=True
        ).exists(),
        "Loan reference already in use.",
    )
    terms = dict(
        lender=lender,
        reference=ref,
        annual_rate=rate,
        months=months,
        first_due=str(first),
        method=method,
    )
    return principal, terms, amortize(principal, terms)


def payments(c, loan):
    return c.document_set.filter(kind="loan_payment", data__loan=loan.pk)


def transfer_from(c, data, day, total):
    source = fetch(Document, c, data.get("replace"))
    require(
        source.kind == "loan" and source.day <= day and not hasattr(source, "reversal"),
        "Choose an active loan for refinancing.",
    )
    open_agreement(c, source.pk, day)
    past = payments(c, source)
    require(
        not past.filter(day__gt=day).exists() and not past.filter(reversal__day__gt=day).exists(),
        "Check the latest repayment date.",
    )
    balance = source.total - sum(p.data["principal"] for p in past.filter(reversal__isnull=True))
    require(
        total == balance, "Refinance the exact outstanding principal. Check the current balance."
    )
    return source


def open_agreement(c, pk, day):
    newer = c.document_set.filter(kind="loan", data__replaces=pk)
    require(
        not newer.filter(reversal__isnull=True).exists()
        and not newer.filter(reversal__day__gt=day).exists(),
        "Loan refinanced. Check the replacement agreement and reversal date.",
    )


def recast_terms(loan, day, data, remaining):
    rate = amount(field(data, "new_rate", 8))
    months = amount(field(data, "new_months", 3), 1)
    first = read_day(data.get("next_due"))
    require(
        rate <= 10000 and 1 <= months <= 360 and day < first <= installment_day(day, 1),
        "Check rate, remaining months and next due date within one month.",
    )
    terms = dict(annual_rate=rate, months=months, first_due=str(first), method=loan.data["method"])
    rows = amortize(remaining, terms)
    terms.update(dues=[[row["due"], row["payment"]] for row in rows])
    return terms


def schedule(c, data):
    if not data.get("loan"):
        day = read_day(data.get("day"))
        require(day <= localdate() and (not c.lock or day > c.lock), "Choose an open posting date.")
        principal, terms, rows = terms_for(c, data, day)
        if data.get("replace"):
            transfer_from(c, data, day, principal)
    else:
        loan = fetch(Document, c, data["loan"])
        require(loan.kind == "loan" and not hasattr(loan, "reversal"), "Select an active loan.")
        principal, terms = loan.total, loan.data
        rows = amortize(principal, terms)
        for p in payments(c, loan).filter(reversal__isnull=True).order_by("id"):
            if p.data.get("recast"):
                index = p.data["installment"]
                terms = p.data["recast"]
                rows = rows[:index]
                for row in amortize(p.data["remaining"], terms):
                    row["number"] += index
                    rows.append(row)
                rows[index - 1].update(
                    due=str(p.day),
                    principal=p.data["principal"],
                    interest=p.data["interest"],
                    remaining=p.data["remaining"],
                    payment=p.total,
                )
            if p.data.get("payoff"):
                rows = rows[: p.data["installment"]]
                rows[-1].update(
                    due=str(p.day),
                    principal=p.data["principal"],
                    interest=p.data["interest"],
                    remaining=0,
                    payment=p.total,
                )
            rows[p.data["installment"] - 1].update(doc=p.pk, paid=str(p.day), voucher=p.number)
        replacement = c.document_set.filter(
            kind="loan", data__replaces=loan.pk, reversal__isnull=True
        ).first()
        if replacement:
            rows = [row for row in rows if row.get("doc")]
            rows.append(
                dict(
                    number=len(rows) + 1,
                    due=str(replacement.day),
                    principal=replacement.total,
                    interest=0,
                    payment=replacement.total,
                    remaining=0,
                    doc=replacement.pk,
                    paid=str(replacement.day),
                    voucher=replacement.number + " · refinanced",
                )
            )
    return dict(
        rows=rows,
        principal=principal,
        interest=sum(r["interest"] for r in rows),
        annual_rate=terms["annual_rate"],
    )


def borrow(c, accounts, data, day, cash):
    total, terms, rows = terms_for(c, data, day)
    # Normal and imported user accounts accept numeric codes only. LN is reserved.
    code = f"LN{c.document_set.filter(kind='loan').count() + 1:05d}"
    accounts[code] = Account.objects.create(
        company=c,
        code=code,
        kind="Liability",
        group="Term loans",
        name=f"{code} · {terms['lender']}",
    )
    terms["ledger"] = code
    terms["dues"] = [[row["due"], row["payment"]] for row in rows]
    if data.get("replace"):
        source = transfer_from(c, data, day, total)
        terms["replaces"] = source.pk
        return [(source.data["ledger"], total), (code, -total)], total, terms
    return [(cash, total), (code, -total)], total, terms


def repay(c, accounts, data, day, cash):
    loan = fetch(Document, c, data.get("loan"))
    require(loan.kind == "loan" and not hasattr(loan, "reversal"), "Select an active loan.")
    open_agreement(c, loan.pk, day)
    earlier = payments(c, loan)
    active = earlier.filter(reversal__isnull=True)
    require(not active.filter(data__payoff=True).exists(), "Loan already paid off.")
    payoff = data.get("payoff") == "yes"
    partial = data.get("partial") == "yes"
    require(not (partial and payoff), "Choose one payment method.")
    revised = active.filter(data__has_key="recast").order_by("-id").first()
    terms = revised.data["recast"] if revised else loan.data
    index = active.count()
    pos = index - (revised.data["installment"] if revised else 0)
    require(
        pos < terms["months"] and str(index + 1) == str(data.get("installment")),
        "Installment changed or paid. Refresh the loan schedule.",
    )
    row = amortize(revised.data["remaining"] if revised else loan.total, terms)[pos]
    require(
        terms["dues"][pos] == [row["due"], row["payment"]]
        and data.get("expected_due", row["due"]) == row["due"]
        and str(data.get("expected_payment", row["payment"])) == str(row["payment"]),
        "This installment differs from the original schedule. Review the agreement.",
    )
    require(
        day >= loan.day
        and (payoff or partial or str(day) >= row["due"])
        and not earlier.filter(day__gt=day).exists()
        and not earlier.filter(reversal__day__gt=day).exists(),
        "Use a date on or after the due date and latest payment or reversal.",
    )
    if payoff:
        principal = row["remaining"] + row["principal"]
        require(amount(data.get("principal")) == principal, "Review the current payoff balance.")
        interest = amount(field(data, "interest", 25))
        row.update(
            principal=principal, interest=interest, payment=principal + interest, remaining=0
        )
    if partial:
        outstanding = row["remaining"] + row["principal"]
        principal = amount(data.get("principal"))
        require(
            0 < principal < outstanding and amount(data.get("balance")) == outstanding,
            "Check the current balance and partial principal.",
        )
        require(data.get("interest") not in (None, ""), "Enter the interest paid.")
        interest = amount(data.get("interest"))
        row.update(
            principal=principal,
            interest=interest,
            payment=principal + interest,
            remaining=outstanding - principal,
        )
    expense = field(data, "account", 12)
    require(
        expense in accounts and expense not in CONTROL and accounts[expense].kind == "Expense",
        "Choose an interest expense account.",
    )
    info = dict(
        loan=loan.pk,
        ledger=loan.data["ledger"],
        reference=loan.data["reference"],
        principal=row["principal"],
        interest=row["interest"],
        installment=index + 1,
        scheduled_due=row["due"],
        remaining=row["remaining"],
    )
    if partial:
        info["recast"] = recast_terms(loan, day, data, row["remaining"])
    if payoff:
        info["payoff"] = True
    entries = [
        (info["ledger"], row["principal"]),
        (expense, row["interest"]),
        (cash, -row["payment"]),
    ]
    return entries, row["payment"], info


def check_reversal(c, doc, day):
    open_agreement(c, doc.pk if doc.kind == "loan" else doc.data["loan"], day)
    if doc.kind == "loan":
        related = payments(c, doc)
        require(
            not related.filter(reversal__isnull=True).exists()
            and not related.filter(reversal__day__gt=day).exists(),
            "Reverse this loan’s payments first and check the reversal date.",
        )
    else:
        later = c.document_set.filter(
            kind="loan_payment", data__loan=doc.data["loan"], pk__gt=doc.pk
        )
        require(
            not later.filter(reversal__isnull=True).exists()
            and not later.filter(reversal__day__gt=day).exists(),
            "Reverse the latest loan installment first, in date order.",
        )
