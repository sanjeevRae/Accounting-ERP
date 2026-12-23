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

    def reconcile(self):
        from io import StringIO

        from django.core.management import call_command

        call_command("verify_books", stdout=StringIO())

    def test_partial_return_after_payment(self):
        bill = self.buy()
        inv = self.sale(2)
        self.do("receipt", party=self.customer, lines=[dict(invoice=inv.id, amount=200)])
        credit = self.do("credit", against=inv.id, product=self.item, qty=1, memo="Broken")
        self.assertEqual((remaining(inv), credit.tax, credit.data["refund"]), (0, 1300, 8700))
        self.assertEqual(self.balance("5000"), 4000)
        self.assertEqual(self.balance("1010"), 11300)
        with self.assertRaises(ValueError):
            self.do("credit", against=inv.id, product=self.item, qty=2, memo="Twice")
        self.reverse(credit)
        self.assertEqual(remaining(inv), 2600)
        self.do("debit", against=bill.id, product=self.item, qty=1, memo="Damaged")
        self.assertEqual((remaining(bill), self.balance("1200")), (40680, 28000))
        self.reconcile()

    def test_prorated_credit_notes(self):
        sale = self.do(
            "sale",
            party=self.customer,
            lines=[dict(product=self.service, qty=3, price=10, discount="0.01")],
        )
        for _ in range(3):
            self.do("credit", against=sale.pk, product=self.service, qty=1, memo="Adjustment")
        self.assertEqual(remaining(sale), 0)
        self.assertEqual(self.balance("4000"), 0)
        self.reconcile()

    def test_both_advance_directions(self):
        for party, code in [(self.customer, "2400"), (self.supplier, "1400")]:
            doc = self.do("opening", party=party, amount=90, reference="opening")
            deposit = self.do("advance", party=party, amount=100)
            apply = self.do("apply", advance=deposit.pk, invoice=doc.pk, amount=80)
            self.assertEqual((remaining(doc), remaining(deposit)), (1000, 2000))
            self.assertEqual(abs(self.balance(code)), 2000)
            self.reconcile()
            with self.assertRaises(ValueError):
                self.do("apply", advance=deposit.pk, invoice=doc.pk, amount=11)
            with self.assertRaises(ValueError):
                self.reverse(deposit)
            self.reverse(apply)
            self.assertEqual(remaining(doc), 9000)
        self.reconcile()

    def test_transfer_count_production(self):
        self.do("warehouse", name="Shop")
        self.do("count", product=self.item, qty=20, price=10, opening="yes", memo="Opening")
        product = self.c.product_set.get(pk=self.item)
        transfer = self.do("transfer", product=self.item, qty=4, target="Shop")
        self.assertEqual(stock(product, localdate(), "Shop"), (4000, 4000))
        with self.assertRaises(ValueError):
            self.do(
                "sale",
                party=self.customer,
                warehouse="Shop",
                lines=[dict(product=self.item, qty=5, price=10)],
            )
        self.do("count", warehouse="Shop", product=self.item, qty=3, memo="Damaged")
        with self.assertRaises(ValueError):
            self.reverse(transfer)
        self.assertEqual(self.balance("5800"), 1000)
        output = self.do("product", name="Book", sku="B", unit="pcs", stock="yes")["id"]
        run = self.do(
            "produce",
            warehouse="Shop",
            output=output,
            qty=1,
            lines=[dict(product=self.item, qty=3)],
        )
        self.assertEqual((run.total, self.balance("1200")), (3000, 19000))
        self.reconcile()
        self.reverse(run)
        self.reconcile()

    def test_independent_order_approval(self):
        reviewer = User.objects.create_user("reviewer")
        self.do("member", username="reviewer", role="Accountant")
        self.do("policy", require_po="yes")
        with self.assertRaises(ValueError):
            self.buy()
        order = self.do(
            "order", party=self.supplier, lines=[dict(product=self.item, qty=3, price=10)]
        )["id"]
        with self.assertRaises(ValueError):
            self.do("review", id=order, status="Approved")
        execute(
            reviewer,
            self.c.pk,
            dict(key=str(uuid4()), action="review", id=order, status="Approved"),
        )
        bill = self.do("fulfill", id=order, amount=1, reference="B1")
        self.assertEqual(bill.total, 3390)
        with self.assertRaises(ValueError):
            self.do("fulfill", id=order, reference="B2")
        self.reconcile()

    def test_bank_statement(self):
        expense = self.do("expense", account="5300", memo="Rent", amount=500)
        self.do("statement", csv=f"date,reference,amount\n{self.day},TX1,-500\n{self.day},TX2,500")
        bank = expense.entries.get(account__code="1010")
        line = self.c.statement_set.get(reference="TX1")
        with self.assertRaises(ValueError):
            self.do("match", id=self.c.statement_set.get(reference="TX2").id, entry=bank.pk)
        self.do("match", id=line.id, entry=bank.id)
        with self.assertRaises(ValueError):
            self.do("clear", id=bank.pk)
        self.do("unmatch", id=line.id)
        self.reverse(expense)
        self.reconcile()

    def test_disposal(self):
        asset = self.do(
            "asset",
            amount=1200,
            day=str(localdate() - timedelta(days=65)),
            life=12,
            memo="Equipment",
        )
        self.do("depreciation", asset=asset.id)
        sale = self.do("disposal", asset=asset.id, amount=1150)
        self.assertEqual(
            (self.balance("1500"), self.balance("1510"), self.balance("4200")), (0, 0, -5000)
        )
        with self.assertRaises(ValueError):
            self.do("depreciation", asset=asset.id)
        self.reverse(sale)
        self.assertEqual(self.balance("1500"), 120000)
        self.reconcile()

    def test_register_project_and_pipeline(self):
        self.do("lead", name="New prospect", value=1200, follow_up=self.day, contact="Contact")
        self.do("stage", id=self.c.lead_set.get().pk, stage="Won")
        self.assertTrue(self.c.party_set.filter(name="New prospect").exists())
        self.do("project", name="Desk", budget=500)
        self.do("open_shift", opening=100)
        project = self.c.project_set.get()
        sale = self.do(
            "pos",
            project=project.pk,
            cash="1000",
            lines=[dict(product=self.service, qty=1, price=20)],
        )
        self.assertEqual(sale.data["project"], project.pk)
        self.do("close_shift", counted="119")
        self.assertEqual(self.c.shift_set.get().expected, 12000)
        with self.assertRaises(ValueError):
            self.reverse(sale)
        self.reconcile()

    def test_privacy_and_evidence(self):
        self.do("employee", name="Sensitive Staff", code="EMP", department="Team", salary=123)
        d = self.do("payroll", amount=123, memo="Sensitive Staff")
        self.do("evidence", id=d.pk, filename="pay.pdf", content="JVBERi0xLjQ=")
        url = f"/evidence/{self.c.evidence_set.get().pk}/"
        viewer = User.objects.create_user("observer")
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.do("member", username=viewer.username, role="Viewer")
        state = self.client.post("/api/", {"action": "state"}, content_type="application/json")
        self.assertNotContains(state, "Sensitive Staff")
        self.assertEqual(state.json()["staff"], [])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_authenticator_and_throttling(self):
        from unittest.mock import patch

        import pyotp
        from django.test import override_settings

        def api(action, **values):
            return self.client.post(
                "/api/", {"action": action, **values}, content_type="application/json"
            )

        password = uuid4().hex
        self.user.set_password(password)
        self.user.save()
        with override_settings(DEMO=False):
            self.client.force_login(self.user)
            secret = api("begin_mfa", password=password).json()["secret"]
            totp = pyotp.TOTP(secret)
            with patch("books.security.time.time", return_value=2000000010):
                # Keep the enrollment window and the token clock in sync.
                secret = api("begin_mfa", password=password).json()["secret"]
                totp = pyotp.TOTP(secret)
                token = totp.at(2000000010)
                self.assertEqual(api("confirm_mfa", token=token).status_code, 200)
                api("logout")
                creds = dict(username=self.user.username, password=password)
                self.assertEqual(api("login", **creds, token=token).status_code, 400)
            with patch("books.security.time.time", return_value=2000000040):
                self.assertEqual(api("login", **creds, token=totp.at(2000000040)).status_code, 200)
            for _ in range(5):
                self.assertEqual(api("login", **creds).status_code, 400)
            self.assertIn("Too many", api("login", **creds).json()["error"])

    def test_checkpoint_isolation_discard_and_race(self):
        def api(action, **fields):
            return self.client.post(
                "/api/",
                dict(action=action, cid=self.c.pk, **fields),
                content_type="application/json",
            )

        self.client.force_login(self.user)
        scope = api("state").json()["scope"]
        key = str(uuid4())
        payload = dict(
            scope=scope,
            key=key,
            draft=dict(
                kind="expense", key=key, revision=2, fields=dict(memo="Pending rent"), rows=[]
            ),
        )
        self.assertTrue(api("checkpoint", **payload).json()["saved"])
        payload["draft"]["revision"] = 1
        self.assertTrue(api("checkpoint", **payload).json()["newer"])
        state = api("state").json()
        self.assertEqual(state["drafts"][0]["revision"], 2)
        member = User.objects.create_user("other")
        self.do("member", username=member.username, role="Accountant")
        self.client.force_login(member)
        self.assertEqual(api("checkpoint", **payload).status_code, 400)
        self.assertEqual(api("state").json()["drafts"], [])
        self.client.force_login(self.user)
        self.assertTrue(api("discard", key=key, scope=scope).json()["done"])
        self.assertTrue(api("checkpoint", **payload).json()["done"])
        self.assertEqual(api("state").json()["drafts"], [])
        self.assertFalse(Document.objects.exists())

    def test_incremental_sync_cleared_and_reversed(self):
        self.client.force_login(self.user)

        def api(**fields):
            return self.client.post(
                "/api/",
                dict(action="state", cid=self.c.pk, **fields),
                content_type="application/json",
            ).json()

        doc = self.do("expense", memo="Test", account="5300", amount=10)
        state = api()
        e = doc.entries.get(account__code="1010")
        self.do("clear", id=e.id)
        update = api(scope=state["scope"], after=doc.id)
        self.assertEqual(update["docs"], [])
        self.assertEqual(update["cleared"][str(e.id)], self.day)
        self.do("clear", id=e.id)
        self.reverse(doc)
        update = api(scope=state["scope"], after=doc.id)
        self.assertEqual(update["cleared"], {})
        self.assertEqual(update["docs"][0]["original"], doc.id)

    def test_foreign_currency_gain_and_portfolio(self):
        doc = self.do(
            "sale",
            party=self.customer,
            currency="USD",
            rate="132.015",
            lines=[dict(product=self.service, qty=2, price=10)],
        )
        self.assertEqual(doc.total, 264030)
        pay = self.do(
            "receipt",
            party=self.customer,
            actual=2650,
            lines=[dict(invoice=doc.id, amount="2640.30")],
        )
        self.assertEqual(pay.data["exchange"], -970)
        self.assertEqual(self.balance("4100"), -970)
        self.assertEqual(remaining(doc), 0)
        other = User.objects.create_user("invisible")
        create_company(other, dict(name="Outside"))
        self.client.force_login(self.user)
        report = self.client.post(
            "/api/",
            dict(action="portfolio", start=self.day, end=self.day),
            content_type="application/json",
        ).json()
        self.assertEqual(len(report["rows"]), 1)
        self.assertEqual(report["rows"][0]["income"], 265000)
        self.reconcile()

    def test_closing_snapshot(self):
        self.do("expense", amount=200, cash="1000", account="5300", memo="Rent")
        closing = self.do("lock")["closed"]
        self.assertEqual(sum(row[-1] for row in closing["balances"]), 0)
        self.assertEqual(len(closing["balances"]), 2)
