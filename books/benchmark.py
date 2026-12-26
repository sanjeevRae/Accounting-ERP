"""Run with manage.py test books.benchmark on a disposable test database."""

from datetime import timedelta
from statistics import median
from time import perf_counter

from django.contrib.auth.models import User
from django.db import connection
from django.http import JsonResponse
from django.test import TestCase
from django.utils.timezone import localdate

from .engine import create_company
from .models import Document, Entry
from .registers import PAGE_SIZE, account_book


class RegisterBenchmark(TestCase):
    def test_bulk_import(self):
        from uuid import uuid4

        from django.test.utils import CaptureQueriesContext

        from .cutover import preview
        from .engine import execute

        user = User.objects.create_user("import-test")
        company = create_company(user, {"name": "Import test"})
        member = company.membership_set.get()
        csv = "name,kind\n" + "".join(f"Store {i},customer\n" for i in range(5000))
        data = dict(source="Spreadsheet", day=str(localdate()), files={"contacts": {"text": csv}})
        begin = perf_counter()
        with CaptureQueriesContext(connection) as queries:
            review = preview(member, data)
            self.assertEqual(review["counts"], {"contacts": 5000})
            execute(
                user,
                company.pk,
                dict(data, action="import_commit", key=str(uuid4()), ticket=review["ticket"]),
            )
        elapsed = perf_counter() - begin
        self.assertEqual(company.party_set.count(), 5000)
        self.assertLess(len(queries), 75)
        print(
            f"{connection.vendor} 5000 contacts · preview and commit {elapsed:.2f}s · {len(queries)} queries"
        )

    def test_book_pages(self):
        end = localdate()
        start = end - timedelta(days=364)
        owner = User.objects.create_user("load-test")
        company = create_company(owner, {"name": "Register test"})
        member = company.membership_set.get()
        bank = company.account_set.get(code="1010")
        capital = company.account_set.get(code="3000")
        if connection.vendor == "postgresql":
            # Reproduce a bulk load before autoanalyze gets its next opportunity.
            with connection.cursor() as cursor:
                cursor.execute("ANALYZE books_entry, books_document")
        # Isolate the report query from posting and startup costs.
        for batch in range(20):
            records = Document.objects.bulk_create(
                [
                    Document(
                        company=company,
                        author=owner,
                        day=start + timedelta(days=i % 365),
                        kind="journal",
                        number=f"TEST-{batch}-{i}",
                        total=100,
                    )
                    for i in range(500)
                ]
            )
            Entry.objects.bulk_create(
                [
                    Entry(document=d, account=a, amount=v)
                    for d in records
                    for a, v in ((bank, 100), (capital, -100))
                ]
            )
        from .review import PAGE, desk

        for mode in ("Pending", "Uncleared"):
            begin = perf_counter()
            with self.assertNumQueries(1):
                page = desk(member, dict(start=str(start), end=str(end), mode=mode))
            elapsed = (perf_counter() - begin) * 1000
            self.assertEqual(len(page["rows"]), PAGE)
            self.assertTrue(page["more"])
            print(f"{connection.vendor} review {mode} · {PAGE} rows of 10000 · {elapsed:.1f} ms")
        for offset in (0, 9900):
            timings = []
            for i in range(8):
                begin = perf_counter()
                data = account_book(
                    member,
                    dict(
                        account="1010",
                        start=str(start),
                        end=str(end),
                        offset=offset,
                        through=records[-1].id,
                    ),
                )
                size = len(JsonResponse(data).content)
                timings.append((perf_counter() - begin) * 1000)
                self.assertEqual(data["count"], 10000)
                self.assertEqual(data["closing"], 1000000)
                self.assertEqual(len(data["rows"]), PAGE_SIZE)
                self.assertEqual(data["rows"][-1]["balance"], (offset + PAGE_SIZE) * 100)
                self.assertLess(size, 16000)
            print(
                f"{connection.vendor} offset {offset} · {size} bytes · median {median(timings[1:]):.1f} ms"
            )

    def test_period_review_100k(self):
        from .periods import summary

        end = localdate()
        start = end - timedelta(days=364)
        owner = User.objects.create_user("period-benchmark")
        company = create_company(owner, dict(name="Annual volume check"))
        member = company.membership_set.get()
        accounts = list(company.account_set.filter(code__in=["1010", "3000"]).order_by("code"))
        for first in range(0, 100000, 1000):
            batch = Document.objects.bulk_create(
                [
                    Document(
                        company=company,
                        author=owner,
                        day=start + timedelta(days=i % 365),
                        kind="journal",
                        number=f"LOAD-{i}",
                        memo=str(i),
                        total=100,
                    )
                    for i in range(first, first + 1000)
                ]
            )
            Entry.objects.bulk_create(
                [
                    Entry(document=d, account=a, amount=v)
                    for d in batch
                    for a, v in zip(accounts, (100, -100))
                ]
            )
        if connection.vendor == "postgresql":
            with connection.cursor() as cur:
                cur.execute("ANALYZE books_entry, books_document, books_evidence")
        begin = perf_counter()
        report = summary(
            member, dict(start=str(start), end=str(end), size=40, seed="year end", materiality=500)
        )
        elapsed = perf_counter() - begin
        self.assertEqual(report["population"], 100000)
        self.assertEqual(report["debit"], 10000000)
        self.assertEqual(len(report["sample"]), 40)
        self.assertFalse(any(v for _, v in report["checks"]))
        size = len(JsonResponse(report).content)
        self.assertLess(size, 20000)
        print(
            f"{connection.vendor} review 100000 vouchers, 200000 entries · {elapsed:.2f}s · {size} bytes"
        )

        from .ledger_view import ledger

        begin = perf_counter()
        window = dict(start=str(start), end=str(end))
        quick = ledger(member, window)
        page = ledger(member, dict(window, account="1010", through=quick["through"]))
        self.assertEqual(quick["rows"][0]["balance"], 10000000)
        self.assertEqual(len(page["rows"]), 75)
        response_bytes = len(JsonResponse(quick).content) + len(JsonResponse(page).content)
        self.assertLess(response_bytes, 10000)
        print(
            f"{connection.vendor} quick ledger 100000 vouchers · {perf_counter() - begin:.2f}s · {response_bytes} bytes"
        )

        from .insights import insights

        begin = perf_counter()
        report = insights(
            member,
            dict(
                window,
                report="Statements",
                prior=str(start - timedelta(days=365)),
                through=str(start - timedelta(days=1)),
            ),
        )
        bank = next(r for r in report["rows"] if r["code"] == "1010")
        self.assertEqual((bank["current"], bank["prior"]), (10000000, 0))
        search = ledger(member, dict(window, register=True, query="LOAD-99"))
        self.assertEqual(len(search["rows"]), 75)
        self.assertTrue(search["more"])
        size = len(JsonResponse(report).content) + len(JsonResponse(search).content)
        self.assertLess(size, 30000)
        print(
            f"{connection.vendor} comparison and search 100000 vouchers · {perf_counter() - begin:.2f}s · {size} bytes"
        )
