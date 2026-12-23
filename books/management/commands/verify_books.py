"""Read-only reconciliation independent of the posting service and UI."""

from collections import Counter

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from books.models import Company


def check(ok, where):
    if not ok:
        raise CommandError(f"Reconciliation failed at {where}")


class Command(BaseCommand):
    help = "Reconcile journal balances, party controls, stock and VAT across every company."

    @transaction.atomic
    def handle(self, **kwargs):
        for c in Company.objects.select_for_update():
            docs = list(
                c.document_set.prefetch_related(
                    "entries__account", "moves__product", "allocations__invoice"
                )
                .select_related("party")
                .order_by("day", "id")
            )
            reversed_ids = {d.reversal_of_id for d in docs if d.reversal_of_id}
            gl = Counter()
            expected = Counter()
            outstanding = Counter()
            quantities = Counter()
            values = Counter()
            for d in docs:
                at = f"company {c.pk}, {d.number}"
                check(not d.party_id or d.party.company_id == c.pk, at)
                entries = list(d.entries.all())
                check((d.kind == "quote") == (not entries), at)
                check(sum(e.amount for e in entries) == 0, at)
                for e in entries:
                    check(e.account.company_id == c.id, at)
                    gl[e.account.code] += e.amount
                for m in d.moves.all():
                    check(m.product.company_id == c.id, at)
                    key = (m.warehouse, m.product_id)
                    quantities[key] += m.quantity
                    values[key] += m.value
                    check(quantities[key] >= 0 and values[key] >= 0, at)
                    check(quantities[key] or not values[key], at)
                if d.pk in reversed_ids:
                    continue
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
                    check(sum(x["net"] + x["tax"] for x in d.data["lines"]) == d.total, at)
                    check(sum(x["tax"] for x in d.data["lines"]) == d.tax, at)
                    if d.kind in ("purchase", "debit"):
                        expected["1300"] += d.tax if d.kind == "purchase" else -d.tax
                    else:
                        expected["2100"] += d.tax if d.kind == "credit" else -d.tax
                if d.kind in ("payment", "receipt", "credit", "debit", "apply"):
                    required = d.total * (2 if d.kind == "apply" else 1) - d.data.get("refund", 0)
                    check(sum(a.amount for a in d.allocations.all()) == required, at)
                    for a in d.allocations.all():
                        check(a.invoice.company_id == c.id and a.invoice.party_id == d.party_id, at)
                        outstanding[a.invoice_id] -= a.amount
                        check(outstanding[a.invoice_id] >= 0, at)
            for d in docs:
                if d.kind == "advance":
                    if d.party.kind == "customer":
                        expected["2400"] -= outstanding[d.id]
                    else:
                        expected["1400"] += outstanding[d.id]
            expected["1100"] = sum(outstanding[d.pk] for d in docs if d.kind == "sale")
            expected["2000"] = -sum(outstanding[d.pk] for d in docs if d.kind == "purchase")
            expected["1200"] = sum(values.values())
            for code in ("1100", "2000", "1200", "1300", "2100", "2400", "1400"):
                check(gl[code] == expected[code], f"company {c.pk}, account {code}")
            self.stdout.write(f"Company {c.pk}: {len(docs)} documents reconciled.")
