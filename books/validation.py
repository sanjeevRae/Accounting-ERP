"""Compare independently prepared NPR figures to posted amounts at a period cutoff."""

import csv
import hashlib
import re
from collections import Counter
from decimal import Decimal
from io import StringIO

from django.db.models import Q, Sum
from django.utils.timezone import localdate

from .engine import require
from .models import Entry
from .periods import revision
from .review import period

CONTROL_KEYS = (
    "output_vat",
    "input_vat",
    "tds_withheld",
    "tds_received",
    "salary_gross",
    "salary_tds",
    "salary_net",
    "ssf_employee",
    "ssf_employer",
    "pf_employee",
    "pf_employer",
    "cit_employee",
    "cit_employer",
)


def controls(c, start, end):
    totals = Counter()
    docs = c.document_set.filter(
        Q(day__range=(start, end)) | Q(reversal__day__range=(start, end))
    ).filter(
        kind__in=(
            "sale",
            "pos",
            "credit",
            "purchase",
            "debit",
            "expense",
            "payment",
            "asset",
            "receipt",
            "payroll",
        )
    )
    for kind, day, undo, total, tax, tds, funds in docs.values_list(
        "kind", "day", "reversal__day", "total", "tax", "data__tds", "data__contributions"
    ).iterator(chunk_size=500):
        sign = int(start <= day <= end) - int(undo is not None and start <= undo <= end)
        if kind in ("sale", "pos", "credit"):
            totals["output_vat"] += sign * tax * (-1 if kind == "credit" else 1)
        if kind in ("expense", "purchase", "debit"):
            totals["input_vat"] += sign * tax * (-1 if kind == "debit" else 1)
        tds = tds or 0
        totals["tds_received" if kind == "receipt" else "tds_withheld"] += sign * tds
        if kind == "payroll":
            totals["salary_gross"] += sign * total
            totals["salary_tds"] += sign * tds
            net = total - tds
            for name, terms in (funds or {}).items():
                for side in ("employee", "employer"):
                    totals[name.lower() + "_" + side] += sign * terms[side]
                net -= terms["employee"]
            totals["salary_net"] += sign * net
    return {key: totals[key] for key in CONTROL_KEYS}


def parse_npr(value, signed=False):
    require(
        re.fullmatch(("-?" if signed else "") + r"[0-9]{1,13}(?:\.[0-9]{1,2})?", value),
        "Use NPR amounts with up to two decimal places.",
    )
    return int(Decimal(value) * 100)


def read_rows(raw, header):
    require(
        isinstance(raw, str) and 0 < len(raw) <= 1_500_000,
        "Provide a nonempty UTF-8 CSV up to 1.5 MB.",
    )
    reader = csv.reader(StringIO(raw.removeprefix("\ufeff")), strict=True)
    try:
        require(next(reader, None) == header, "Expected columns " + ", ".join(header))
        for n, row in enumerate(reader, 2):
            require(
                n <= 5001 and len(row) == len(header), f"Check CSV row {n}. Maximum 5,000 rows."
            )
            yield [s.strip() for s in row]
    except csv.Error as exc:
        raise ValueError("Invalid CSV quoting.") from exc


def compare(c, data):
    start, end = period(data)
    require(end <= localdate(), "Choose a period through today.")
    before = revision(c)
    expected = {}
    for code, dr, cr in read_rows(data.get("trial"), ["code", "debit", "credit"]):
        require(code and code not in expected, "Enter each account exactly once.")
        dr, cr = parse_npr(dr or "0"), parse_npr(cr or "0")
        require(
            not (dr and cr) and (dr or cr), "Use one positive balance per row. Omit zero balances."
        )
        expected[code] = dr - cr
    require(expected and sum(expected.values()) == 0, "Supply a balanced closing trial balance.")
    require(
        c.account_set.filter(code__in=expected).count() == len(expected), "Unknown ledger code."
    )
    given = {}
    for key, value in read_rows(data.get("controls"), ["metric", "npr"]):
        require(key in CONTROL_KEYS and key not in given, "Unknown or repeated control.")
        given[key] = parse_npr(value, True)
    require(len(given) == len(CONTROL_KEYS), "Fill every control. Use zero when absent.")
    balances = dict(
        Entry.objects.filter(document__company=c, account__company=c, document__day__lte=end)
        .values("account__code")
        .annotate(v=Sum("amount"))
        .values_list("account__code", "v")
    )
    rows = []
    for key in sorted(set(expected) | set(balances)):
        actual, target = balances.get(key, 0), expected.get(key, 0)
        if actual or target:
            rows.append(["Ledger", key, target, actual, actual - target])
    for key, actual in controls(c, start, end).items():
        rows.append(["Control", key, given[key], actual, actual - given[key]])
    require(before == revision(c), "Books changed. Run the comparison again.")
    return dict(
        company=c.pk,
        start=str(start),
        end=str(end),
        revision=before,
        rows=rows,
        differences=sum(r[-1] != 0 for r in rows),
        sources={k: hashlib.sha256(data[k].encode()).hexdigest() for k in ("trial", "controls")},
    )
