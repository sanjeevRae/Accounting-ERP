"""Read-only reconciliation independent of the posting service and UI."""

from collections import Counter
from decimal import ROUND_HALF_UP, Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from books.models import Company


def check(ok, where):
    if not ok:
        raise CommandError(f"Reconciliation failed at {where}")


def round_ratio(numerator, denominator):
    return int((Decimal(numerator) / denominator).to_integral_value(rounding=ROUND_HALF_UP))


def verify_reviews(company):
    from books.models import VoucherReview

    records = (
        VoucherReview.objects.filter(document__company=company)
        .select_related("document__journalrequest")
        .prefetch_related("notes")
    )
    for review in records.iterator(chunk_size=250):
        doc = review.document
        where = f"company {company.pk}, review {doc.number}"
        notes = sorted(review.notes.all(), key=lambda n: n.revision)
        check(len(notes) == review.revision > 0, where)
        status = "Pending"
        for i, n in enumerate(notes, 1):
            check(n.revision == i and n.role in ("Owner", "Accountant", "Auditor"), where)
            if n.decision == "Verify":
                check(n.role in ("Owner", "Auditor") and n.author_id != doc.author_id, where)
                check(
                    not hasattr(doc, "journalrequest")
                    or n.author_id
                    not in (doc.journalrequest.author_id, doc.journalrequest.first_approver_id),
                    where,
                )
                status = "Verified"
            else:
                check(bool(n.note), where)
                if n.decision == "Reply":
                    check(status in ("Flagged", "Replied"), where)
                    status = "Replied"
                else:
                    check(n.decision == "Flag", where)
                    status = "Flagged"
        check(
            status == review.status
            and review.last_file == notes[-1].last_file
            and review.reversal == notes[-1].reversal,
            where,
        )


def verify_periods(company):
    from books.periods import fingerprint

    for key, records in (
        ("period_file", company.periodfile_set),
        ("branch_sheet", company.branchworksheet_set),
        ("workpaper", company.workpaper_set),
        ("confirmation", company.balancecheck_set),
    ):
        linked = {
            e[key]: (uid, e["evidence_hash"])
            for uid, e in company.event_set.filter(result__has_key=key).values_list(
                "user_id", "result"
            )
        }
        for record in records.all().iterator():
            where = f"company {company.pk}, {key} #{record.pk}"
            check(linked.pop(record.pk, None) == (record.author_id, fingerprint(record)), where)
            if key == "period_file" and record.stage != "Prepare":
                p = record.prepared
                check(
                    p
                    and p.company_id == company.pk
                    and p.author_id != record.author_id
                    and p.stage == "Prepare"
                    and p.report == record.report,
                    where,
                )
        check(not linked, f"company {company.pk}, missing {key}")
    settlements = {
        r["doc"]: r["commission"]
        for r in company.event_set.filter(result__has_key="commission").values_list(
            "result", flat=True
        )
    }
    periods = {}
    for doc in (
        company.document_set.filter(kind="expense", data__has_key="commission")
        .order_by("day", "id")
        .select_related("reversal")
        .iterator()
    ):
        terms = doc.data["commission"]
        where = f"company {company.pk}, commission {doc.number}"
        check(settlements.pop(doc.id, None) == terms, where)
        check(terms["start"] <= terms["end"] < str(doc.day) and 0 < terms["rate"] <= 10000, where)
        check(round_ratio(terms["basis"] * terms["rate"], 10000) == doc.total > 0, where)
        if not hasattr(doc, "reversal"):
            periods.setdefault(terms["operator"], []).append((terms["start"], terms["end"]))
    check(not settlements, f"company {company.pk}, missing commission")
    for windows in periods.values():
        windows.sort()
        check(
            all(a[1] < b[0] for a, b in zip(windows, windows[1:])),
            f"company {company.pk}, commission overlap",
        )
    for req in company.journalrequest_set.filter(two_stage=True).iterator():
        where = f"company {company.pk}, approval #{req.pk}"
        check(bool(req.first_approver_id) == bool(req.first_approved_at), where)
        if req.status == "Approved":
            participants = {req.author_id, req.first_approver_id, req.reviewer_id}
            check(
                None not in participants
                and len(participants) == 3
                and req.voucher_id
                and req.voucher.author_id == req.reviewer_id,
                where,
            )


def verify_branches(c):
    from books.branches import DUE
    from books.models import Document

    refs = set()
    paired = {
        str(k): r
        for k, r in c.event_set.filter(result__has_key="branch_pair").values_list("key", "result")
    }
    for doc in (
        c.document_set.filter(data__has_key="branch")
        .prefetch_related("entries__account")
        .iterator(chunk_size=250)
    ):
        b = doc.data["branch"]
        where = f"company {c.pk}, paired voucher {doc.number}"
        link = paired.pop(b["pair"], {})
        check(
            link.get("doc") == doc.pk
            and link.get("branch_pair") == b["pair"]
            and b["reference"].lower() not in refs,
            where,
        )
        refs.add(b["reference"].lower())
        other = Document.objects.filter(
            pk=link.get("mirror"), company_id=b["peer"], data__branch__pair=b["pair"]
        ).first()
        check(
            other
            and other.company_id != c.pk
            and (doc.day, doc.kind, doc.total, doc.author_id)
            == (other.day, other.kind, other.total, other.author_id),
            where,
        )
        remote = other.data["branch"]
        check(
            remote["peer"] == c.pk
            and {remote["code"], b["code"]} == DUE.keys()
            and all(b.get(k) == remote.get(k) for k in ("root", "undo", "reference")),
            where,
        )
        if doc.kind == "reversal":
            check(doc.reversal_of.data["branch"]["pair"] == b["undo"], where)
            continue
        expected = doc.total if (b["code"] == "BRREC") != bool(b["root"]) else -doc.total
        lines = list(doc.entries.all())
        check(
            len(lines) == 2
            and sum(e.amount for e in lines if e.account.code == b["code"]) == expected
            and sum(e.amount for e in lines if e.account.book == "bank") == -expected,
            where,
        )
        if b["root"]:
            check(
                c.document_set.filter(
                    data__branch__pair=b["root"],
                    data__branch__root="",
                    day__lte=doc.day,
                    total=doc.total,
                    kind="journal",
                    data__branch__code=b["code"],
                ).exists(),
                where,
            )
    check(not paired, f"company {c.pk}, paired transfers")


def verify_bank(company):
    from books.models import Entry

    where = f"company {company.pk}, bank matching"
    groups = {}
    for row in company.statement_set.select_related("entry__account", "entry__document").iterator(
        chunk_size=250
    ):
        if row.entry_id:
            e = row.entry
            check(
                not row.match_group
                and not e.match_group
                and e.document.company_id == company.pk
                and e.account.code == row.bank
                and e.account.book == "bank"
                and e.amount == row.amount
                and e.document.day <= row.day == e.cleared,
                where,
            )
        elif row.match_group:
            group = groups.setdefault(row.match_group, [row.bank, row.day, 0])
            check(group[:2] == [row.bank, row.day] and group[2] * row.amount >= 0, where)
            group[2] += row.amount
    matched = Entry.objects.filter(
        document__company=company, match_group__isnull=False
    ).select_related("account", "document")
    for e in matched.iterator(chunk_size=250):
        d = e.document
        group = groups.get(e.match_group)
        check(
            group
            and group[:2] == [e.account.code, e.cleared]
            and e.account.book == "bank"
            and d.day <= e.cleared
            and group[2] * e.amount > 0
            and abs(group[2]) >= abs(e.amount),
            where,
        )
        group[2] -= e.amount
    check(all(total == 0 for _, _, total in groups.values()), where)


def verify_inventory(d, entries, quantities, at):
    moves = list(d.moves.all())
    check(moves and all(m.product.stock for m in moves), at)
    if d.kind == "count":
        key = moves[0].warehouse, moves[0].product_id
        check(all((m.warehouse, m.product_id) == key for m in moves), at)
        delta = sum(m.quantity for m in moves)
        cost = sum(m.value for m in moves)
        check(delta * cost > 0 and abs(cost) == d.total, at)
        codes = {e.account.code: e.amount for e in entries}
        check(
            len(entries) == 2
            and codes.get("1200") == cost
            and (codes.get("5800") == -cost or (codes.get("3300") == -cost and delta > 0)),
            at,
        )
        # Legacy vouchers and opening imports store just the movement.
        if "counted" in d.data:
            check(
                d.data.get("previous") == quantities[key]
                and d.data["counted"] == quantities[key] + delta
                and d.data.get("warehouse") == key[0]
                and d.data.get("product") == key[1],
                at,
            )
        return
    consumed = -sum(m.value for m in moves if m.quantity < 0)
    produced = sum(m.value for m in moves if m.quantity > 0)
    check(sum(e.amount for e in entries if e.account.code == "1200") == produced - consumed, at)
    if d.kind == "produce":
        check(produced == d.total == consumed + d.data.get("overhead", 0), at)
    elif d.kind == "wip_start":
        check(consumed == d.total and not produced, at)
    else:
        check(produced == d.total and not consumed, at)


def verify_tax(d, entries, at):
    # Independently recompute tax using saved terms, never today's company rate.
    data = d.data
    if data.get("tds_rate"):
        check(round_ratio(data["tds_base"] * data["tds_rate"], 10000) == data.get("tds"), at)
    if d.kind in ("receipt", "payment", "payroll", "expense", "asset"):
        code, sign = ("1310", 1) if d.kind == "receipt" else ("2200", -1)
        check(
            sum(e.amount for e in entries if e.account.code == code) == sign * data.get("tds", 0),
            at,
        )
    if d.kind == "payroll" and data.get("contributions"):
        deductions = employer = 0
        for fund, terms in data["contributions"].items():
            basis = data["contribution_base"]
            rule = terms.get("policy")
            if rule and rule["mode"] == "Fixed":
                check(rule["effective"] <= str(d.day) and rule["fund"] == fund, at)
                check(
                    rule["employee"] == terms["employee_rate"]
                    and rule["employer"] == terms["employer_rate"],
                    at,
                )
                if rule["cap"]:
                    basis = min(basis, rule["cap"])
            check(terms.get("basis", basis) == basis, at)
            for side in ("employee", "employer"):
                check(
                    terms[side] == round_ratio(basis * terms[side + "_rate"], 10000),
                    at,
                )
            deductions += terms["employee"]
            employer += terms["employer"]
            check(
                sum(e.amount for e in entries if e.account.code == "PAY" + fund)
                == -terms["employee"] - terms["employer"],
                at,
            )
        check(
            d.total - deductions - data["tds"]
            == data["net_pay"]
            == -sum(e.amount for e in entries if e.account.book),
            at,
        )
        check(d.total + employer == sum(e.amount for e in entries if e.account.code == "5200"), at)
    if d.kind == "tax_payment" and data["purpose"] != "VAT":
        code, sign = ("1310", -1) if data["purpose"] == "TDS recovery" else ("2200", 1)
        check(sum(e.amount for e in entries if e.account.code == code) == sign * d.total, at)
    if d.kind == "expense" and data.get("pricing"):
        inclusive = data["pricing"] == "inclusive"
        check(data["net"] + d.tax == d.total, at)
        check(
            round_ratio(
                (d.total if inclusive else data["net"]) * data["vat"],
                10000 + (data["vat"] if inclusive else 0),
            )
            == d.tax,
            at,
        )
    if d.kind not in ("sale", "purchase", "quote", "pos") or data.get("opening"):
        return
    # Split order lines can carry a rounding paisa from prior installments.
    # Older orders did not save that basis and are checked at voucher level.
    if data.get("order") and "prior_qty" not in data["lines"][0]:
        return
    for row in data["lines"]:
        before = row.get("prior_qty", 0)
        carry = round_ratio(before * row["price"], 1000)
        gross = (
            round_ratio((before + row.get("billed_qty", row["qty"])) * row["price"], 1000)
            - carry
            - row.get("discount", 0)
        )
        local = round_ratio(gross * data.get("rate", 1000000), 1000000)
        rate = data["vat"] if row.get("taxable") else 0
        included = data.get("pricing") == "inclusive"
        denominator = 10000 + (rate if included else 0)
        tax = round_ratio((local + carry) * rate, denominator) - round_ratio(
            carry * rate, denominator
        )
        check(row["tax"] == tax and row["net"] == local - (tax if included else 0), at)


class Command(BaseCommand):
    help = "Reconcile journal balances, party controls, stock and VAT across every company."

    def add_arguments(self, parser):
        parser.add_argument("--company", type=int)

    @transaction.atomic
    def handle(self, company=None, **kwargs):
        companies = Company.objects.select_for_update().order_by("id")
        if company is not None:
            companies = companies.filter(pk=company)
            check(companies.exists(), "unknown company")
        for c in companies:
            docs = (
                c.document_set.prefetch_related(
                    "entries__account", "moves__product", "moves__lot", "allocations__invoice"
                )
                .select_related("party")
                .order_by("day", "id")
            )
            reversed_ids = set(
                c.document_set.filter(reversal_of__isnull=False).values_list(
                    "reversal_of_id", flat=True
                )
            )
            notes = {}
            loans = {}
            agreements = {}
            principal = Counter()
            installments = Counter()
            verify_bank(c)
            verify_branches(c)
            exceptions = {
                result["doc"]: (user_id, result["credit_override"])
                for result, user_id in c.event_set.filter(
                    result__has_key="credit_override"
                ).values_list("result", "user_id")
            }
            verify_reviews(c)
            verify_periods(c)
            assets = c.document_set.filter(kind="asset").in_bulk()
            drawers = Counter()
            gl = Counter()
            expected = Counter()
            outstanding = Counter()
            quantities = Counter()
            values = Counter()
            lots = Counter()
            serials = Counter()
            count = 0
            for d in docs.iterator(chunk_size=250):
                count += 1
                at = f"company {c.pk}, {d.number}"
                check(not d.party_id or d.party.company_id == c.pk, at)
                entries = list(d.entries.all())
                check((d.kind == "quote") == (not entries), at)
                check(sum(e.amount for e in entries) == 0, at)
                if "credit_override" in d.data:
                    override = d.data["credit_override"]
                    check(
                        d.kind == "sale"
                        and exceptions.pop(d.pk, None) == (d.author_id, override)
                        and bool(override.get("reason"))
                        and override["outstanding"] + d.total - override["limit"]
                        == override["excess"]
                        > 0,
                        at,
                    )
                verify_tax(d, entries, at)
                if d.kind in ("count", "produce", "wip_start", "wip_finish"):
                    verify_inventory(d, entries, quantities, at)
                for e in entries:
                    check(e.account.company_id == c.id, at)
                    gl[e.account.code] += e.amount
                for m in d.moves.all():
                    check(m.product.company_id == c.id, at)
                    check(bool(m.lot_id) == (m.product.tracking != "none"), at)
                    if m.lot_id:
                        check(m.lot.company_id == c.pk and m.lot.product_id == m.product_id, at)
                        lots[m.lot_id, m.warehouse] += m.quantity
                        check(lots[m.lot_id, m.warehouse] >= 0, at)
                        if m.product.tracking == "serial":
                            serials[m.lot_id] += m.quantity
                            check(abs(m.quantity) == 1000, at)
                    key = (m.warehouse, m.product_id)
                    quantities[key] += m.quantity
                    values[key] += m.value
                    check(quantities[key] >= 0 and values[key] >= 0, at)
                    check(quantities[key] or not values[key], at)
                for m in d.moves.all():
                    if m.product.tracking == "serial":
                        check(serials[m.lot_id] in (0, 1000), at)
                if d.data.get("tenders"):
                    tenders = d.data["tenders"]
                    check(
                        sum(t["amount"] for t in tenders) == d.total
                        and all(t["amount"] > 0 for t in tenders)
                        and len({t["account"] for t in tenders}) == len(tenders),
                        at,
                    )
                    check(
                        [
                            (e.account.code, e.amount)
                            for e in sorted(entries, key=lambda x: x.pk)
                            if e.account.book
                        ]
                        == [(t["account"], t["amount"]) for t in d.data["tenders"]],
                        at,
                    )
                if d.pk in reversed_ids:
                    continue
                if d.data.get("shift"):
                    drawers[d.data["shift"]] += sum(
                        e.amount for e in entries if e.account.book == "cash"
                    )
                if d.kind in ("goods_in", "goods_out"):
                    notes[d.pk] = d
                    expected["GRNI" if d.kind == "goods_in" else "SHIPPED"] += (
                        -d.total if d.kind == "goods_in" else d.total
                    )
                    check(
                        sum(m.value for m in d.moves.all())
                        == (d.total if d.kind == "goods_in" else -d.total),
                        at,
                    )
                if d.data.get("note"):
                    note = notes.pop(d.data["note"], None)
                    check(
                        note
                        and note.data["dispatch_order"] == d.data["order"]
                        and d.data["lines"] == note.data["order_lines"]
                        and d.total == note.data["gross"]
                        and d.tax == note.data["expected_tax"]
                        and note.party_id == d.party_id,
                        at,
                    )
                    expected["GRNI" if d.kind == "purchase" else "SHIPPED"] += (
                        note.total if d.kind == "purchase" else -note.total
                    )
                if d.kind == "accrual":
                    from books.valuation import PAIRS

                    a, b = PAIRS[d.data["method"]]
                    change = d.data["target"] - d.data["previous"]
                    check(
                        d.total == abs(change)
                        and d.data["target"] == sum(row["value"] for row in d.data["rows"]),
                        at,
                    )
                    check(
                        {e.account.code: e.amount for e in entries}
                        == {a[0]: change, b[0]: -change},
                        at,
                    )
                    expected[a[0]] += change
                    expected[b[0]] -= change
                if d.kind == "interest_receipt":
                    expected["INTREC"] -= d.total
                    check(expected["INTREC"] >= 0, at)
                if d.kind == "staff_advance":
                    expected["STAFF"] += d.data["principal"]
                    check(
                        sum(e.amount for e in entries if e.account.code == "STAFF")
                        == d.data["principal"],
                        at,
                    )
                if d.kind in ("wip_start", "wip_finish"):
                    expected["WIP"] += (
                        d.total if d.kind == "wip_start" else -(d.total - d.data["overhead"])
                    )
                if d.kind == "loan":
                    code = d.data["ledger"]
                    check(code.startswith("LN") and code not in loans, at)
                    if d.data.get("replaces"):
                        source = next(
                            (k for k, v in loans.items() if v.pk == d.data["replaces"]), None
                        )
                        check(
                            source
                            and principal[source] == d.total
                            and sum(e.amount for e in entries if e.account.code == source)
                            == d.total,
                            at,
                        )
                        principal[source] = 0
                    agreements[code] = (0, d.data)
                    loans[code] = d
                    principal[code] = d.total
                    check(len(d.data["dues"]) == d.data["months"], at)
                    check(sum(e.amount for e in entries if e.account.code == code) == -d.total, at)
                elif d.kind == "loan_payment":
                    code = d.data["ledger"]
                    loan = loans.get(code)
                    check(loan and loan.pk == d.data["loan"], at)
                    installments[code] += 1
                    offset, terms = agreements[code]
                    expected_interest = round_ratio(principal[code] * terms["annual_rate"], 120000)
                    portion = sum(e.amount for e in entries if e.account.code == code)
                    expense = sum(e.amount for e in entries if e.account.kind == "Expense")
                    check(
                        installments[code] == d.data["installment"] <= offset + terms["months"], at
                    )
                    due, payment = terms["dues"][installments[code] - offset - 1]
                    if d.data.get("recast"):
                        from books.loans import amortize

                        updated = d.data["recast"]
                        check(
                            0 < portion < principal[code] and updated["first_due"] > str(d.day), at
                        )
                        check(
                            updated["dues"]
                            == [
                                [r["due"], r["payment"]]
                                for r in amortize(principal[code] - portion, updated)
                            ],
                            at,
                        )
                        agreements[code] = (installments[code], updated)
                        expected_interest = d.data["interest"]
                    elif d.data.get("payoff"):
                        check(d.day >= loan.day and portion == principal[code], at)
                        expected_interest = d.data["interest"]
                    else:
                        check(
                            due == d.data["scheduled_due"] <= str(d.day) and d.total == payment, at
                        )
                    check(0 < portion == d.data["principal"] <= principal[code], at)
                    check(
                        expense == expected_interest == d.data["interest"]
                        and portion + expense == d.total,
                        at,
                    )
                    principal[code] -= portion
                    check(principal[code] == d.data["remaining"], at)
                    check(
                        (principal[code] == 0)
                        == (
                            bool(d.data.get("payoff"))
                            or (
                                not d.data.get("recast")
                                and installments[code] == offset + terms["months"]
                            )
                        ),
                        at,
                    )
                if d.kind == "journal" and d.data.get("migration"):
                    for code, value in d.data["opening_tax"].items():
                        check(sum(e.amount for e in entries if e.account.code == code) == value, at)
                        expected[code] += value
                if d.kind == "asset":
                    expected["1500"] += d.total
                    expected["1510"] -= d.data.get("accumulated", 0)
                if d.kind == "depreciation":
                    asset = assets[d.data["asset"]]
                    n = d.data["installment"]
                    life = asset.data["life"]
                    base = asset.total - asset.data["residual"] - asset.data.get("accumulated", 0)
                    if asset.data.get("depreciation_method") == "Sum of digits":
                        denominator = life * (life + 1) // 2
                        prior = (n - 1) * (2 * life - n + 2) // 2
                        due = round_ratio(base * (prior + life - n + 1), denominator) - round_ratio(
                            base * prior, denominator
                        )
                    else:
                        due = round_ratio(base * n, life) - round_ratio(base * (n - 1), life)
                    check(d.total == due, at)
                    expected["1510"] -= d.total
                if d.kind == "disposal":
                    expected["1500"] -= d.total
                    expected["1510"] += d.data["gain"] + d.total - d.data["proceeds"]
                if d.kind == "expense" and d.tax:
                    check(d.data["net"] + d.tax == d.total, at)
                    expected["1300"] += d.tax
                if d.kind == "tax_payment" and d.data["purpose"] == "VAT":
                    expected["1300"] -= d.data["offset"]
                    expected["2100"] += d.total
                    check(sum(e.amount for e in entries if e.account.code == "2100") == d.total, at)
                    check(
                        sum(e.amount for e in entries if e.account.code == "1300")
                        == -d.data["offset"],
                        at,
                    )
                if d.kind in ("sale", "purchase", "advance"):
                    outstanding[d.id] += d.total
                if d.kind in ("sale", "pos", "purchase", "credit", "debit") and not d.data.get(
                    "opening"
                ):
                    base = sum(x["net"] + x["tax"] for x in d.data["lines"])
                    delta = d.data.get("rounding", 0)
                    check(
                        base + delta == d.total
                        and sum(x.get("rounding", 0) for x in d.data["lines"]) == delta,
                        at,
                    )
                    check(
                        sum(e.amount for e in entries if e.account.code == "RND")
                        == (delta if d.kind == "credit" else -delta),
                        at,
                    )
                    if d.data.get("round_step"):
                        step = d.data["round_step"]
                        check(round_ratio(base, step) * step == d.total, at)
                    check(sum(x["tax"] for x in d.data["lines"]) == d.tax, at)
                    if d.kind in ("purchase", "debit"):
                        expected["1300"] += d.tax if d.kind == "purchase" else -d.tax
                    else:
                        expected["2100"] += d.tax if d.kind == "credit" else -d.tax
                if d.kind in ("payment", "receipt", "credit", "debit", "apply", "writeoff"):
                    required = d.total * (2 if d.kind == "apply" else 1) - d.data.get("refund", 0)
                    check(sum(a.amount for a in d.allocations.all()) == required, at)
                    for a in d.allocations.all():
                        check(a.invoice.company_id == c.id and a.invoice.party_id == d.party_id, at)
                        outstanding[a.invoice_id] -= a.amount
                        check(outstanding[a.invoice_id] >= 0, at)
            controls = c.document_set.filter(kind__in=["advance", "sale", "purchase"]).values_list(
                "pk", "kind", "party__kind"
            )
            for pk, kind, party in controls.iterator():
                if kind == "advance":
                    if party == "customer":
                        expected["2400"] -= outstanding[pk]
                    else:
                        expected["1400"] += outstanding[pk]
                elif kind == "sale":
                    expected["1100"] += outstanding[pk]
                else:
                    expected["2000"] -= outstanding[pk]
            expected["1200"] = sum(values.values())
            for code, net in gl.items():
                if code.startswith("LN"):
                    check(-net == principal[code], f"company {c.pk}, loan principal {code}")
            for code in (
                "GRNI",
                "SHIPPED",
                "INTREC",
                "FXAR",
                "FXAP",
                "ALLOW",
                "STAFF",
                "WIP",
                "1100",
                "2000",
                "1200",
                "1300",
                "2100",
                "2400",
                "1400",
                "1500",
                "1510",
            ):
                check(gl[code] == expected[code], f"company {c.pk}, account {code}")
            for shift in c.shift_set.all():
                cash = shift.opening + drawers.pop(shift.pk, 0)
                if shift.ended:
                    check(
                        shift.expected == cash and shift.counted is not None,
                        f"company {c.pk}, register {shift.pk}",
                    )
            check(not drawers, f"company {c.pk}, missing register")
            check(not exceptions, f"company {c.pk}, credit approval history")
            self.stdout.write(f"Company {c.pk}: {count} documents reconciled.")
