from datetime import timedelta
from uuid import uuid4

from django.contrib.auth.models import User
from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Sum
from django.test import Client, TestCase
from django.utils.timezone import localdate

from .engine import amount, create_company, execute, remaining, stock
from .models import Document, Entry, Event, Membership, Movement


class PostingTests(TestCase):
    def test_stale_vat(self):
        self.do("settings", name="New company name", vat=15)
        with self.assertRaises(ValueError):
            self.do(
                "sale",
                party=self.customer,
                expected_vat=1300,
                lines=[dict(product=self.service, qty=1, price=50)],
            )

    def test_csv_import_validation_and_rollback(self):
        from io import StringIO
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from django.core.management import CommandError, call_command

        with TemporaryDirectory() as folder:
            path = Path(folder) / "contacts.csv"
            args = ("import_records", str(self.c.pk), "party", str(path))
            path.write_text("name,kind,pan,contact,address\nAlice,customer,,,\n")
            call_command(*args, "--dry-run", stdout=StringIO())
            self.assertEqual(self.c.party_set.count(), 2)
            call_command(*args, stdout=StringIO())
            self.assertEqual(self.c.party_set.count(), 3)
            path.write_text("name,kind,pan,contact,address\nBob,customer,,,\nAlice,customer,,,\n")
            with self.assertRaises(CommandError):
                call_command(*args, stdout=StringIO())
            self.assertEqual(self.c.party_set.count(), 3)

    def test_reconciliation_detects_corruption(self):
        from io import StringIO

        from django.core.management import CommandError, call_command

        self.buy()
        self.sale()
        call_command("verify_books", stdout=StringIO())
        Movement.objects.filter(quantity__gt=0).update(value=11)
        with self.assertRaises(CommandError):
            call_command("verify_books", stdout=StringIO())

    def test_asset_installments_and_reversal(self):
        old = str(localdate() - timedelta(days=130))
        asset = self.do("asset", day=old, amount="10.01", residual="1", life=3, memo="Printer")
        with self.assertRaises(ValueError):
            self.do("depreciation", asset=asset.id, day=old)
        for _ in range(3):
            latest = self.do("depreciation", asset=asset.id)
        self.assertEqual(self.balance("1500") + self.balance("1510"), 100)
        self.assertEqual(self.balance("5700"), 901)
        with self.assertRaises(ValueError):
            self.do("depreciation", asset=asset.id)
        with self.assertRaises(ValueError):
            self.reverse(asset)
        self.reverse(latest)
        self.do("depreciation", asset=asset.id)
        self.assertEqual(self.balance("5700"), 901)

    def test_monthly_salary_and_budget(self):
        self.do("employee", name="Staff", code="ST01", department="Sales", salary=12000)
        self.do("budget", account="5200", amount=144000)
        self.assertEqual(self.c.budget_set.get().amount, 14400000)
        pay = dict(
            employee=self.c.employee_set.get().id, period=self.day[:7], amount=12000, tds=120
        )
        self.do("payroll", **pay)
        with self.assertRaises(ValueError):
            self.do("payroll", **pay)
        self.assertEqual(self.balance("1010"), -1188000)
        self.assertEqual(self.balance("2200"), -12000)

    def setUp(self):
        self.user = User.objects.create_user("test-owner")
        self.c = create_company(self.user, {"name": "Test", "vat": 13})
        self.day = str(localdate())
        self.supplier = self.do("party", kind="supplier", name="Supplier")["id"]
        self.customer = self.do("party", kind="customer", name="Customer")["id"]
        self.item = self.do(
            "product", name="Paper", sku="N1", price=100, unit="pcs", stock="yes", taxable="yes"
        )["id"]
        self.service = self.do(
            "product", name="Filing", sku="S1", price=50, unit="hr", stock="no", taxable="no"
        )["id"]

    def do(self, action, **fields):
        data = {"key": str(uuid4()), "day": self.day, "action": action, **fields}
        result = execute(self.user, self.c.id, data)
        if "doc" in result:
            doc = Document.objects.get(pk=result["doc"])
            self.assertEqual(doc.entries.aggregate(s=Sum("amount"))["s"] or 0, 0)
            return doc
        return result

    def buy(self, q=10, price=40, reference="B1"):
        return self.do(
            "purchase",
            party=self.supplier,
            reference=reference,
            lines=[dict(product=self.item, qty=q, price=price)],
        )

    def sale(self, q=1):
        return self.do(
            "sale", party=self.customer, lines=[dict(product=self.item, qty=q, price=100)]
        )

    def balance(self, code):
        return Entry.objects.filter(account__code=code).aggregate(s=Sum("amount"))["s"] or 0

    def reverse(self, doc):
        return self.do("reversal", original=doc.pk, memo="Error")

    def test_mixed_tax_discount_and_average_cost(self):
        self.buy()
        self.buy(10, 60, "B2")
        d = self.do(
            "sale",
            party=self.customer,
            lines=[
                dict(product=self.item, qty=2, price=100, discount="0.01"),
                dict(product=self.service, qty="1.5", price=50),
            ],
        )
        self.assertEqual((d.total, d.tax), (30099, 2600))
        self.assertEqual(self.balance("1200"), 90000)
        self.assertEqual(self.balance("5000"), 10000)
        self.assertEqual(self.balance("1100"), 30099)
        self.assertEqual(self.balance("4000"), -27499)
        self.assertEqual(self.balance("2100"), -2600)
        self.assertEqual(self.balance("1300"), 13000)
        self.assertEqual(self.balance("2000"), -113000)
        self.assertEqual(stock(self.c.product_set.get(pk=self.item), localdate()), (18000, 90000))

    def test_duplicate_bill(self):
        self.buy()
        with self.assertRaises(ValueError):
            self.buy(reference="b1")
        self.assertEqual(Document.objects.count(), 1)

    def test_oversell_atomic(self):
        self.buy()
        count = Event.objects.count()
        with self.assertRaises(ValueError):
            self.sale(11)
        self.assertEqual(Event.objects.count(), count)
        self.assertEqual(Movement.objects.count(), 1)
        self.assertEqual(Document.objects.count(), 1)

    def test_split_and_partial_payment_with_tds_and_reversals(self):
        self.buy()
        a, b = self.sale(), self.sale(2)
        paid = self.do(
            "receipt",
            party=self.customer,
            tds="1.20",
            lines=[dict(invoice=a.pk, amount=113), dict(invoice=b.pk, amount=100)],
        )
        self.assertEqual((remaining(a), remaining(b)), (0, 12600))
        self.assertEqual(self.balance("1310"), 120)
        self.assertEqual(self.balance("1010"), 21180)
        self.assertEqual(self.balance("1100"), 12600)
        with self.assertRaises(ValueError):
            self.reverse(b)
        with self.assertRaises(ValueError):
            self.do("receipt", party=self.customer, lines=[dict(invoice=b.pk, amount="126.01")])
        self.reverse(paid)
        self.assertEqual(remaining(b), 22600)
        self.reverse(b)
        self.assertEqual(self.balance("1100"), 11300)
        self.assertEqual(self.balance("1200"), 36000)
        with self.assertRaises(ValueError):
            self.reverse(Document.objects.get(pk=b.pk))
        self.assertEqual(self.balance("1310"), 0)

    def test_payment_and_clearance(self):
        bill = self.buy()
        payment = self.do(
            "payment", party=self.supplier, tds=2, lines=[dict(invoice=bill.pk, amount=452)]
        )
        self.assertEqual(self.balance("2000"), 0)
        self.assertEqual(self.balance("2200"), -200)
        e = payment.entries.get(account__code="1010")
        self.do("clear", id=e.pk)
        with self.assertRaises(ValueError):
            self.reverse(payment)
        self.do("clear", id=e.pk)
        self.reverse(payment)
        self.assertEqual(self.balance("2000"), -45200)

    def test_period_lock_and_stock_order(self):
        b = self.buy()
        self.sale()
        with self.assertRaises(ValueError):
            self.reverse(b)
        with self.assertRaises(ValueError):
            self.do(
                "pos",
                day=str(localdate() - timedelta(days=1)),
                lines=[dict(product=self.item, qty=1, price=3)],
            )
        self.do("lock")
        with self.assertRaises(ValueError):
            self.sale()
        with self.assertRaises(ValueError):
            self.do("lock", day=str(localdate() - timedelta(days=1)))

    def test_money_and_rounding(self):
        for value in ["NaN", "1.005", -1, "inf", "not money"]:
            with self.assertRaises(ValueError):
                amount(value)
        self.buy(3, "0.01")
        for _ in range(3):
            self.sale()
        self.assertEqual(self.balance("1200"), 0)
        self.assertEqual(self.balance("5000"), 3)

    def test_quote_conversion_once(self):
        fields = dict(party=self.customer, lines=[dict(product=self.item, qty=1, price=100)])
        q = self.do("quote", **fields)
        self.assertFalse(Entry.objects.exists())
        self.buy()
        self.do("sale", source=q.id, **fields)
        with self.assertRaises(ValueError):
            self.do("sale", source=q.id, **fields)

    def test_journal_validation_and_retry(self):
        lines = [dict(account="1000", debit=100), dict(account="3000", credit=99)]
        with self.assertRaises(ValueError):
            self.do("journal", memo="test", lines=lines)
        lines[1]["credit"] = 100
        key = str(uuid4())
        d = self.do("journal", memo="test", lines=lines, key=key)
        self.assertEqual(self.do("journal", memo="test", lines=lines, key=key), d)
        with self.assertRaises(ValueError):
            self.do("journal", memo="changed", lines=lines, key=key)
        lines[0]["account"] = "1100"
        with self.assertRaises(ValueError):
            self.do("journal", memo="test", lines=lines)
        self.assertEqual(self.balance("1000"), 10000)

    def test_access_and_company_isolation(self):
        visitor = User.objects.create_user("someone")
        c2 = create_company(visitor, dict(name="Second"))
        payload = dict(key=str(uuid4()), action="party", kind="customer", name="Secret")
        with self.assertRaises(ObjectDoesNotExist):
            execute(visitor, self.c.pk, payload)
        Membership.objects.create(user=visitor, company=self.c, role="Viewer")
        with self.assertRaises(ValueError):
            execute(visitor, self.c.pk, payload)
        party = execute(visitor, c2.pk, payload)["id"]
        with self.assertRaises(ValueError):
            self.do("sale", party=party, lines=[dict(product=self.service, qty=1, price=50)])
        self.client.force_login(self.user)
        result = self.client.post("/api/", {"action": "state"}, content_type="application/json")
        self.assertNotContains(result, "Secret")
        self.assertEqual(
            self.client.post(
                "/api/", {"action": "switch", "cid": c2.pk}, content_type="application/json"
            ).status_code,
            400,
        )
        self.assertEqual(
            Client(enforce_csrf_checks=True)
            .post("/api/", payload, content_type="application/json")
            .status_code,
            403,
        )
