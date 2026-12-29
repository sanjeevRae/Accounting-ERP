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
    def adjustment(self, method, **kw):
        from .valuation import calculate

        data = dict(method=method, day=self.day, **kw)
        return self.do("valuation", **data, memo="Review", token=calculate(self.c, data)["token"])

    def test_period_adjustments_and_late_receipts(self):
        from .valuation import calculate

        start = str(localdate() - timedelta(days=10))
        mid = str(localdate() - timedelta(days=5))
        inv = self.do(
            "sale",
            day=start,
            party=self.customer,
            lines=[dict(product=self.service, price=1000, qty=1)],
        )
        data = dict(method="late", day=self.day, start=start, rate="36.5")
        plan = calculate(self.c, data)
        self.assertEqual(plan["change"], 1000)
        self.do("receipt", party=self.customer, day=mid, lines=[dict(invoice=inv.pk, amount=500)])
        with self.assertRaisesRegex(ValueError, "Preview"):
            self.do("valuation", **data, memo="Stale", token=plan["token"])
        adj = self.adjustment("late", rate="36.5", start=start)
        self.assertEqual((adj.total, self.balance("INTREC")), (750, 750))
        with self.assertRaisesRegex(ValueError, "overlaps"):
            calculate(self.c, data)
        receipt = self.do("interest_receipt", party=self.customer, amount="7.50", memo="Collected")
        with self.assertRaises(ValueError):
            self.reverse(adj)
        with self.assertRaises(ValueError):
            self.do("interest_receipt", party=self.customer, amount=1, memo="Extra")
        self.adjustment("provision", rate="10")
        self.assertEqual(self.balance("ALLOW"), -5000)
        self.adjustment("provision", rate="5")
        self.assertEqual(self.balance("ALLOW"), -2500)
        self.do("receipt", party=self.customer, lines=[dict(invoice=inv.pk, amount=500)])
        self.adjustment("provision", rate="5")
        self.assertEqual(self.balance("ALLOW"), 0)
        self.reconcile()
        self.reverse(receipt)
        self.reverse(adj)
        self.reconcile()

    def test_interest_only_for_days_payment_was_outstanding(self):
        from .valuation import calculate

        def ago(days):
            return str(localdate() - timedelta(days=days))

        inv = self.do(
            "sale",
            day=ago(10),
            party=self.customer,
            lines=[dict(product=self.service, qty=1, price=1000)],
        )
        paid = self.do(
            "receipt", day=ago(8), party=self.customer, lines=[dict(invoice=inv.id, amount=600)]
        )
        self.do("reversal", day=ago(3), original=paid.pk, memo="Returned")
        plan = calculate(self.c, dict(day=self.day, start=ago(10), rate="36.50", method="late"))
        self.assertEqual(plan["change"], 700)
        self.assertEqual(plan["rows"][0]["balance"], 100000)

    def test_automatic_interest_repeated_run(self):
        from django.core.management import call_command

        start = str(localdate() - timedelta(days=11))
        self.do(
            "sale",
            day=start,
            party=self.customer,
            lines=[dict(product=self.service, price=1000, qty=1)],
        )
        self.do("interest_policy", enabled="yes", start=start, rate="36.50")
        for _ in range(2):
            call_command("run_schedules")
        self.assertEqual(self.balance("INTREC"), 1000)
        self.assertEqual(self.c.document_set.filter(kind="accrual").count(), 1)
        self.reconcile()

    def test_fx_revaluation_and_releases(self):
        inv = self.do(
            "sale",
            party=self.customer,
            currency="USD",
            rate=125,
            lines=[dict(product=self.service, qty=1, price=10)],
        )
        bill = self.do(
            "purchase",
            party=self.supplier,
            reference="FX",
            currency="USD",
            rate=125,
            lines=[dict(product=self.service, qty=1, price=6)],
        )
        with self.assertRaises(ValueError):
            self.adjustment("fx_sale", rates={})
        self.adjustment("fx_sale", rates={"USD": "130"})
        self.adjustment("fx_purchase", rates={"USD": "130"})
        self.assertEqual(
            (self.balance("FXAR"), self.balance("FXAP"), self.balance("FXPL")), (5000, -3000, -2000)
        )
        self.do(
            "receipt", party=self.customer, lines=[dict(invoice=inv.pk, amount=1250)], actual=1310
        )
        self.do(
            "payment", party=self.supplier, lines=[dict(invoice=bill.pk, amount=750)], actual=785
        )
        for key in ("fx_sale", "fx_purchase"):
            self.adjustment(key, rates={})
        self.assertEqual(self.balance("FXPL"), 0)
        self.reconcile()

    def test_partial_reservation_and_invoice_rounding(self):
        self.buy()
        self.do(
            "reserve",
            product=self.item,
            party=self.customer,
            qty=6,
            warehouse="Main",
            until=self.day,
        )
        hold = self.c.reservation_set.get()
        sale = self.do(
            "sale",
            reservation=hold.pk,
            party=self.customer,
            round_step="100",
            lines=[dict(product=self.item, qty=2, price="10.10")],
        )
        hold.refresh_from_db()
        self.assertEqual((sale.total, hold.quantity, sale.tax), (2300, 4000, 263))
        self.assertEqual(self.balance("RND"), -17)
        for _ in range(2):
            self.do("credit", product=self.item, against=sale.pk, qty=1, memo="Return")
        self.assertEqual((self.balance("RND"), remaining(sale)), (0, 0))
        self.reconcile()

    def test_prepaid_and_refinanced_loan(self):
        from .loans import schedule

        loan = self.do("loan", **self.loan_terms())
        args = dict(loan=loan.pk, account="5900", memo="Service")
        pay = self.do(
            "loan_payment",
            **args,
            installment=1,
            partial="yes",
            principal=400,
            balance=1000,
            interest=8,
            new_rate="6",
            new_months="2",
            next_due="2024-02-01",
            day="2024-01-12",
        )
        plan = schedule(self.c, args)
        self.assertEqual([r["interest"] for r in plan["rows"]], [800, 300, 150])
        second = self.do("loan_payment", **args, installment=2, day="2024-02-02")
        cash = self.balance("1010")
        newer = self.do(
            "loan",
            **self.loan_terms(
                reference="Replacement",
                amount="300",
                replace=loan.pk,
                day="2024-02-04",
                first_due="2024-03-01",
            ),
        )
        self.assertEqual((self.balance(loan.data["ledger"]), self.balance("1010")), (0, cash))
        self.assertTrue(all(r.get("doc") for r in schedule(self.c, args)["rows"]))
        with self.assertRaisesRegex(ValueError, "refinanced"):
            self.reverse(second)
        with self.assertRaisesRegex(ValueError, "refinanced"):
            self.do("loan_payment", **args, installment=3)
        self.reconcile()
        self.reverse(newer)
        self.reverse(second)
        self.reverse(pay)
        self.assertEqual(schedule(self.c, args)["rows"][0]["principal"], 33333)
        self.reconcile()

    def test_receipt_dispatch_and_three_way_match(self):
        reviewer = User.objects.create_user("approver")
        self.do("member", username="approver", role="Accountant")
        p = self.do(
            "product",
            name="Tracked",
            sku="serial",
            unit="pc",
            stock="yes",
            tracking="serial",
            taxable="yes",
        )["id"]
        for party in (self.supplier, self.customer):
            order = self.do("order", party=party, lines=[dict(product=p, qty=2, price=100)])["id"]
            execute(
                reviewer,
                self.c.pk,
                dict(key=str(uuid4()), action="review", id=order, status="Approved"),
            )
            note = self.do("goods_note", id=order, memo="Physical", **{f"lot_{p}": "SN1,SN2"})
            self.assertEqual((note.tax, note.moves.count()), (0, 2))
            self.reconcile()
            with self.assertRaisesRegex(ValueError, "goods note"):
                self.do("fulfill", id=order)
            args = dict(id=order, note=note.id, bill_vat=26, reference="V1")
            with self.assertRaisesRegex(ValueError, "differs"):
                self.do("match_note", **args, bill_total=225)
            doc = self.do("match_note", **args, bill_total=226)
            self.assertFalse(doc.moves.exists())
            self.assertEqual(self.balance("GRNI"), 0)
            self.assertEqual(self.balance("SHIPPED"), 0)
            with self.assertRaisesRegex(ValueError, "matched"):
                self.reverse(note)
            self.reconcile()
        self.do("credit", against=doc.pk, product=p, qty=1, lot="SN1", memo="Return")
        self.reconcile()

    def test_paired_transfers_and_consolidation(self):
        from .enterprise import combined

        other = create_company(self.user, dict(name="Warehouse"))
        yesterday = str(localdate() - timedelta(days=1))
        transfer = dict(
            key=str(uuid4()),
            peer=other.pk,
            bank="1010",
            peer_bank="1010",
            amount=100,
            day=yesterday,
            memo="Warehouse funding",
            reference="WIRE1",
            action="branch_transfer",
        )

        def combined_due(ids, end):
            group = combined(self.user, dict(branches=ids, start=end, end=end))
            return {r["code"]: r["closing"] for r in group["rows"]}

        other.review_journals = True
        other.save()
        with self.assertRaisesRegex(ValueError, "journal review"):
            execute(self.user, self.c.pk, transfer)
        other.review_journals = False
        other.save()
        with self.assertRaisesRegex(ValueError, "bank"):
            execute(self.user, self.c.pk, dict(transfer, peer_bank="1000"))
        self.assertFalse(self.c.document_set.exists())
        self.assertFalse(self.c.account_set.filter(code="BRREC").exists())
        result = execute(self.user, self.c.pk, transfer)
        self.assertEqual(execute(self.user, self.c.pk, transfer), result)
        doc = self.c.document_set.get()
        peer = other.document_set.get()
        self.assertEqual(doc.entries.get(account__code="BRREC").amount, 10000)
        self.assertEqual(peer.entries.get(account__code="BRPAY").amount, -10000)
        with self.assertRaisesRegex(ValueError, "both journals"):
            self.reverse(doc)
        with self.assertRaisesRegex(ValueError, "reference"):
            execute(self.user, self.c.pk, dict(transfer, key=str(uuid4())))
        with self.assertRaisesRegex(ValueError, "control"):
            self.do(
                "journal",
                memo="Bypass",
                lines=[dict(account="BRREC", debit=10), dict(account="1010", credit=10)],
            )
        both = [self.c.pk, other.pk]
        self.assertEqual(combined_due([self.c.pk], self.day)["BRREC"], 10000)
        self.assertEqual(combined_due(both, self.day)["BRREC"], 0)
        self.assertEqual(combined_due(both, yesterday)["BRPAY"], 0)
        repay = dict(
            peer=other.pk, original=doc.pk, bank="1010", peer_bank="1010", memo="Repayment"
        )
        pay = self.do("branch_repay", **repay, reference="WIRE2")
        self.assertEqual(combined_due([self.c.pk], self.day)["BRREC"], 0)
        with self.assertRaisesRegex(ValueError, "settled"):
            self.do("branch_repay", **repay, reference="WIRE3")
        with self.assertRaisesRegex(ValueError, "settled"):
            self.do("branch_reverse", **repay, reference="WIRE4")
        self.do(
            "branch_reverse", peer=other.pk, original=pay.pk, memo="Bank error", reference="WIRE5"
        )
        self.assertEqual(combined_due([self.c.pk], self.day)["BRREC"], 10000)
        self.do("branch_reverse", **repay, reference="WIRE6")
        self.assertEqual(combined_due([other.pk], self.day)["BRPAY"], 0)
        self.reconcile()
        other.lock = localdate()
        other.save()
        with self.assertRaisesRegex(ValueError, "locked"):
            execute(self.user, self.c.pk, dict(transfer, key=str(uuid4()), reference="WIRE7"))
        self.assertEqual(self.c.document_set.count(), 4)
        other.membership_set.update(role="Accountant")
        with self.assertRaisesRegex(ValueError, "Owner access"):
            execute(self.user, self.c.pk, transfer)

    def test_branch_elimination_worksheet(self):
        from .enterprise import combined

        other = create_company(self.user, dict(name="Warehouse"))
        self.do("sale", party=self.customer, lines=[dict(product=self.service, qty=1, price=100)])
        result = combined(
            self.user,
            dict(
                start=self.day,
                end=self.day,
                branches=[self.c.pk, other.pk],
                eliminations="4000,5100,100,Branch sale",
            ),
        )
        rows = {r["code"]: r for r in result["rows"]}
        self.assertEqual(rows["4000"]["current"], 0)
        self.assertEqual(self.balance("4000"), -10000)
        self.assertEqual(sum(x["closing"] for x in rows.values()), 0)

    def test_saved_branch_workpaper(self):
        from .enterprise import combined, worksheets

        branch = create_company(self.user, dict(name="Warehouse"))
        opts = dict(
            start=self.day,
            end=self.day,
            branches=[self.c.pk, branch.pk],
            eliminations="4000,5100,90,Branch sale",
        )
        report = combined(self.user, opts)
        self.do("expense", amount=10, memo="Freight", account="5300")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.do("retain_worksheet", **opts, title="Before", token=report["token"])
        report = combined(self.user, opts)
        sheet = self.do("retain_worksheet", **opts, title="After", token=report["token"])[
            "branch_sheet"
        ]
        self.assertEqual(worksheets(self.user, dict(cid=self.c.pk, id=sheet))["report"], report)
        self.reconcile()
        other = User.objects.create_user("branch-viewer")
        self.do("member", username=other.username, role="Accountant")
        with self.assertRaisesRegex(ValueError, "unavailable"):
            worksheets(other, dict(cid=self.c.pk, id=sheet))
        branch.membership_set.update(access={"requests_only": True})
        self.assertFalse(worksheets(self.user, dict(cid=self.c.pk))["rows"])
        with self.assertRaisesRegex(ValueError, "unavailable"):
            worksheets(self.user, dict(cid=self.c.pk, id=sheet))

    def test_packs_fifo_freight_promotion_and_holds(self):
        self.do(
            "product_policy",
            product=self.item,
            costing="fifo",
            units="Box=2",
            minimum=70,
            mrp=120,
            buy=2,
            free=1,
        )
        self.do("expense", account="5600", amount=2, memo="Freight")
        self.do(
            "purchase",
            party=self.supplier,
            reference="P1",
            landed=2,
            landed_account="5600",
            lines=[dict(product=self.item, qty=1, pack="Box", price=80)],
        )
        self.buy(4, 50)
        self.assertEqual(self.balance("5600"), 0)
        self.do(
            "reserve",
            product=self.item,
            warehouse="Main",
            party=self.customer,
            qty=4,
            until=self.day,
        )
        hold = self.c.reservation_set.get()
        with self.assertRaisesRegex(ValueError, "Reserved"):
            self.sale(3)
        self.do("release_stock", id=hold.pk)
        self.do(
            "reserve",
            product=self.item,
            warehouse="Main",
            party=self.customer,
            qty=3,
            until=self.day,
        )
        hold = self.c.reservation_set.last()

        def invoice(price):
            return self.do(
                "sale",
                party=self.customer,
                reservation=hold.id,
                lines=[dict(product=self.item, qty=1, pack="Box", price=price, promotion="yes")],
            )

        for price in (100, 230):
            with self.assertRaises(ValueError):
                invoice(price)
        sale = invoice(200)
        self.assertEqual(
            (sale.total, sale.moves.get().value, sale.moves.get().quantity), (22600, -13200, -3000)
        )
        self.assertEqual(self.balance("1200"), 15000)
        self.reconcile()
        self.reverse(sale)
        hold.refresh_from_db()
        self.assertEqual(hold.status, "Active")
        with self.assertRaisesRegex(ValueError, "Reserved"):
            self.do("scrap", product=self.item, qty=4, reason="Damaged", memo="Spoilage")
        self.do("scrap", product=self.item, qty=2, reason="Damaged", memo="Spoilage")
        self.assertEqual(self.balance("1200"), 20000)
        self.reconcile()

    def test_multi_serial_and_batch_return_limits(self):
        for tracking, codes, qty in [("serial", "A,B,C", 3), ("batch", "A:1,B:3", 4)]:
            p = self.do(
                "product", name=tracking, sku=tracking, tracking=tracking, unit="pc", stock="yes"
            )["id"]
            lines = [dict(product=p, qty=qty, price="3.33", lot=codes)]
            bill = self.do("purchase", lines=lines, party=self.supplier, reference=tracking)
            with self.assertRaises(ValueError):
                self.do("pos", lines=[dict(product=p, qty=2, price=2, lot="A,A")])
            inv = self.do("pos", lines=lines)
            note = dict(product=p, qty=1, lot="A", against=inv.pk, memo="Return")
            credit = self.do("credit", **note)
            with self.assertRaisesRegex(ValueError, "exceeds"):
                self.do("credit", **note)
            self.reconcile()
            self.reverse(credit)
            self.reverse(inv)
            self.reverse(bill)
            self.reconcile()

    def test_tracked_production(self):
        self.edit_item(tracking="batch")
        out = self.do(
            "product", name="Notebook", sku="NB", unit="pc", stock="yes", tracking="serial"
        )["id"]
        self.do("count", product=self.item, qty=5, price=10, memo="Start", lot="A:3,B:2")
        materials = [dict(product=self.item, qty=4, lot="A:2,B:2")]
        recipe = self.do("recipe", output=out, outputQty=2, lines=materials)["id"]
        run = dict(recipe=recipe, output=out, qty=2, lines=materials)
        with self.assertRaisesRegex(ValueError, "serial"):
            self.do("produce", **run, lotOutput="S")
        self.assertEqual(self.c.document_set.count(), 1)
        doc = self.do("produce", **run, lotOutput="S1,S2")
        self.assertEqual(
            dict(doc.moves.values_list("lot__code", "value")),
            {"A": -2000, "B": -2000, "S1": 2000, "S2": 2000},
        )
        self.assertEqual(self.balance("1200"), 5000)
        self.reconcile()
        self.reverse(doc)
        start = self.do("wip_start", memo="Job", output=out, outputQty=2, lines=materials)
        self.assertEqual(self.balance("WIP"), 4000)
        job = self.c.job_set.get()
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.do("wip_finish", job=job.pk, lotOutput="S1,S1")
        finished = self.do("wip_finish", job=job.pk, lotOutput="S1,S2")
        self.assertEqual(finished.moves.count(), 2)
        self.assertEqual(self.balance("WIP"), 0)
        self.reconcile()
        self.reverse(finished)
        self.reverse(start)
        self.reconcile()

    def test_expired_production(self):
        self.edit_item(tracking="batch")
        self.do(
            "count",
            day="2023-02-01",
            product=self.item,
            qty=1,
            price=10,
            memo="Opening",
            lot="X",
            expiry="2023-03-01",
        )
        out = self.do("product", name="Book", sku="B", unit="pc", stock="yes")["id"]
        with self.assertRaisesRegex(ValueError, "expired"):
            self.do("produce", output=out, qty=1, lines=[dict(product=self.item, qty=1, lot="X")])
        self.reconcile()

    def test_work_in_progress_and_reversal(self):
        self.buy()
        out = self.do("product", name="Notebook", unit="pc", sku="Note", stock="yes")["id"]
        start = self.do(
            "wip_start",
            memo="Job 1",
            output=out,
            outputQty=2,
            lines=[dict(product=self.item, qty=5)],
        )
        self.assertEqual(self.balance("WIP"), 20000)
        self.reconcile()
        job = self.c.job_set.get()
        finished = self.do("wip_finish", job=job.pk, overhead=10, overhead_account="5500")
        self.assertEqual((self.balance("WIP"), finished.total), (0, 21000))
        with self.assertRaises(ValueError):
            self.reverse(start)
        with self.assertRaises(ValueError):
            self.do("wip_finish", job=job.pk)
        self.reconcile()
        self.reverse(finished)
        self.reverse(start)
        self.reconcile()

    def test_automatic_schedule_and_voucher_numbering(self):
        from django.core.management import call_command

        self.do("series", name="Petty cash", prefix="petty", start=41)
        series = self.c.series_set.get()
        doc = self.do(
            "journal",
            series=series.pk,
            memo="Expense",
            lines=[dict(account="5300", debit=20), dict(account="1000", credit=20)],
        )
        self.assertEqual(doc.number, "J-PETTY-00041")
        self.do(
            "schedule",
            automatic="yes",
            start=str(localdate() - timedelta(days=70)),
            months=3,
            total="100.01",
            debit="5300",
            credit="2300",
            memo="Accrual",
        )
        for _ in range(2):
            call_command("run_schedules")
        self.assertEqual(self.balance("5300"), 12001)
        latest = self.c.document_set.last()
        self.do("reversal", day=str(latest.day), original=latest.pk, memo="Incorrect allocation")
        call_command("run_schedules")
        self.assertIsNone(self.c.schedule_set.get().automatic)
        self.assertEqual(self.balance("5300"), 12001 - latest.total)
        self.reconcile()

    def test_opt_in_mail_queue(self):
        from django.core import mail
        from django.core.management import call_command

        from .models import MailJob

        address = "customer@example.org"
        self.c.party_set.filter(pk=self.customer).update(contact=address)
        inv = self.do(
            "sale",
            party=self.customer,
            day=str(localdate() - timedelta(days=1)),
            lines=[dict(product=self.service, price=100, qty=1)],
        )
        with self.settings(MAIL_ENABLED=False), self.assertRaises(ValueError):
            self.do("mail_invoice", id=inv.pk, recipient=address)
        with self.settings(
            MAIL_ENABLED=True,
            EMAIL_HOST="test",
            EMAIL_HOST_USER="test",
            EMAIL_HOST_PASSWORD="test",
            DEFAULT_FROM_EMAIL="test@example.org",
            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        ):
            with self.assertRaises(ValueError):
                self.do("mail_invoice", id=inv.pk, recipient="wrong@example.org")
            self.do("mail_invoice", id=inv.pk, recipient=address)
            self.do("mail_reminders", party=self.customer, enabled="yes", recipient=address)
            call_command("process_mail")
            self.assertFalse(mail.outbox)
            for _ in range(2):
                call_command("process_mail", send=True, reminders=True)
            self.assertEqual(len(mail.outbox), 2)
            self.assertEqual(mail.outbox[0].to, [address])
            self.assertIn("Filing", mail.outbox[0].body)
            self.assertIn(inv.number, mail.outbox[1].body)
            self.assertEqual(MailJob.objects.filter(state="accepted").count(), 2)
            self.do("mail_invoice", id=inv.pk, recipient=address)
            self.reverse(inv)
            call_command("process_mail", send=True)
            self.assertEqual(MailJob.objects.last().state, "cancelled")
            self.assertEqual(len(mail.outbox), 2)

    def test_new_ip_alert(self):
        from .models import MailJob

        self.user.set_password("Login-alert-test-427")
        self.user.save()
        with self.settings(MAIL_ENABLED=True, SECURITY_MAIL="security@example.org"):
            for ip in ("127.0.0.1", "127.0.0.1", "127.0.0.2"):
                resp = Client().post(
                    "/api/",
                    dict(
                        action="login", username=self.user.username, password="Login-alert-test-427"
                    ),
                    content_type="application/json",
                    REMOTE_ADDR=ip,
                )
                self.assertEqual(resp.status_code, 200)
        self.assertEqual(MailJob.objects.filter(kind="login").count(), 2)

    def test_fiscal_worksheets(self):
        from .views import dates
        from .worksheets import worksheet

        year = dates()["fyLabel"][:4]
        asset = self.do("asset", amount=1200, life=12, memo="Equipment")
        data = dict(method="pools", year=year, pools="A,100,10,50")
        self.assertEqual(worksheet(self.c, data)["unassigned"][0]["asset"], asset.number)
        data.update(assets=f"{asset.number},A")
        row = worksheet(self.c, data)["rows"][0]
        self.assertEqual((row["basis"], row["depreciation"], row["closing"]), (70000, 7000, 123000))
        disposal = self.do("disposal", asset=asset.id, amount=200)
        self.assertEqual(worksheet(self.c, data)["rows"][0]["closing"], 105000)
        self.reverse(disposal)
        self.assertEqual(worksheet(self.c, data)["rows"][0], row)
        with self.assertRaises(ValueError):
            worksheet(self.c, dict(data, assets=f"{asset.number},A\n{asset.number},A"))
        self.do("employee", code="E", name="Test", department="Sales", salary=10000)
        self.do(
            "tax_policy", effective=self.day, name="Annual", category="Salary", bands="5000,1\n*,10"
        )
        pay = self.do(
            "payroll",
            amount=10000,
            employee=self.c.employee_set.get().pk,
            period=self.day[:7],
            tds=250,
        )
        data = dict(
            method="salary", year=year, policy=self.c.taxpolicy_set.get().pk, deductions="E,1000"
        )
        report = worksheet(self.c, data)
        self.assertEqual(report["rows"][0]["difference"], 20000)
        self.assertEqual(list(report["months"].values()), [[1000000, 25000]])
        self.reverse(pay)
        self.assertEqual(worksheet(self.c, data)["rows"], [])

    def test_employee_advance_and_tax_rules(self):
        self.do("employee", code="E", name="Test", department="Sales", salary=10000)
        employee = self.c.employee_set.get().pk
        loan = self.do("staff_advance", employee=employee, purpose="Loan", amount=400)
        paid = self.do("staff_advance", employee=employee, purpose="Recovery", amount=250)
        with self.assertRaises(ValueError):
            self.reverse(loan)
        with self.assertRaises(ValueError):
            self.do("staff_advance", employee=employee, purpose="Recovery", amount=151)
        self.assertEqual(self.balance("STAFF"), 15000)
        self.do(
            "tax_policy", effective=self.day, name="Test", category="Salary", bands="60000,1\n*,10"
        )
        rule = self.c.taxpolicy_set.get()
        salary = self.do(
            "payroll",
            amount=10000,
            employee=employee,
            period=self.day[:7],
            tax_policy=rule.pk,
            annual_deduction=12000,
        )
        self.assertEqual(salary.data["tds"], 45000)
        self.do(
            "tax_policy", effective=self.day, name="Fees", category="Withholding", bands="*,1.5"
        )
        fee = self.do(
            "expense",
            memo="Fees",
            tax_policy=self.c.taxpolicy_set.last().pk,
            amount=100,
            account="5500",
        )
        self.assertEqual(fee.data["tds"], 150)
        self.reconcile()
        self.reverse(paid)
        self.reverse(loan)
        self.reconcile()

    def test_portal_privacy_leave_and_two_step_requisition(self):
        from .enterprise import leave, portal_state

        self.buy()
        invoice = self.sale()
        visitor = User.objects.create_user("visitor")
        self.do("portal", username="visitor", profile=f"party-{self.customer}")
        self.assertEqual([d["number"] for d in portal_state(visitor)[0]["docs"]], [invoice.number])
        with self.assertRaises(ObjectDoesNotExist):
            execute(visitor, self.c.id, {"action": "request_goods"})
        self.do("employee", code="E", name="Test", department="Sales", salary=300)
        employee = self.c.employee_set.get().pk
        self.do("portal", username="visitor", profile=f"employee-{employee}", allowance=2)
        args = dict(cid=self.c.pk, start=self.day, end=self.day, memo="Travel")
        req = leave(visitor, args)
        with self.assertRaises(ValueError):
            leave(visitor, args)
        self.do("decide", id=req["id"], status="Approved", memo="OK")
        self.assertEqual(portal_state(visitor)[0]["leave"], 1)
        self.do("portal", username="visitor", profile="remove")
        self.assertEqual(portal_state(visitor), [])
        author, reviewer = [User.objects.create_user(n) for n in ("sales", "reviewer")]
        for user in (author, reviewer):
            self.do("member", username=user.username, role="Accountant")
        self.do("preferences", two="yes")
        self.do("permissions", username="sales", requests_only="yes", department="Sales")

        def act(user, action, **kw):
            return execute(
                user, self.c.id, dict(key=str(uuid4()), action=action, memo="Review", **kw)
            )

        with self.assertRaisesRegex(ValueError, "limited"):
            act(author, "expense", account="5300", amount=1, day=self.day)
        req = act(author, "request_goods", product=self.item, qty=3)
        self.client.force_login(author)

        def read(action, **kwargs):
            return self.client.post(
                "/api/",
                dict(action=action, cid=self.c.pk, **kwargs),
                content_type="application/json",
            )

        state = read("state").json()
        self.assertNotIn("docs", state)
        self.assertNotIn("company", state)
        self.assertEqual(state["requestDesk"]["requests"][0]["id"], req["id"])
        self.assertEqual(read("portfolio", start=self.day, end=self.day).json()["rows"], [])
        self.assertEqual(
            read("combined", start=self.day, end=self.day, branches=[self.c.pk]).status_code, 400
        )
        self.assertEqual(read("fiscal_worksheet").status_code, 400)
        self.assertEqual(
            self.client.get(f"/api/v1/companies/{self.c.pk}/vouchers/?format=xlsx").status_code, 404
        )
        act(reviewer, "decide", id=req["id"], status="Approved")
        with self.assertRaises(ValueError):
            act(reviewer, "decide", id=req["id"], status="Approved")
        self.do("decide", id=req["id"], status="Approved", memo="OK")
        self.assertEqual(self.c.approval_set.get(pk=req["id"]).status, "Approved")

    def test_branch_report_device_revoke_and_export(self):
        from io import BytesIO

        from openpyxl import load_workbook

        from .enterprise import combined

        other = create_company(self.user, dict(name="Branch 2"))
        self.buy()
        data = dict(start=self.day, end=self.day, branches=[other.pk, self.c.pk])
        report = combined(self.user, data)
        self.assertEqual(sum(r["closing"] for r in report["rows"]), 0)
        with self.assertRaises(ValueError):
            combined(User.objects.create_user("other"), data)
        client = Client()
        second = Client()
        path = f"/api/v1/companies/{self.c.pk}/vouchers/"
        self.assertEqual(client.get(path).status_code, 401)
        for session in (client, second):
            session.force_login(self.user)
            self.assertEqual(len(session.get(path).json()["docs"]), 1)
        xlsx = client.get(path + "?format=xlsx")
        wb = load_workbook(BytesIO(b"".join(xlsx.streaming_content)))
        self.assertEqual(wb.active.cell(2, 6).value, 452)
        pk = self.user.device_set.get(identifier=second.session["device"]).pk
        client.post("/api/", dict(action="revoke", id=pk), content_type="application/json")
        self.assertEqual(second.get(path).status_code, 401)
        self.assertEqual(client.get(path).status_code, 200)

    def test_optional_scanner_and_idle_expiry(self):
        from django.utils.timezone import now

        from .security import scan

        with self.settings(CLAMD_SOCKET="/missing/clamd.sock"):
            with self.assertRaisesRegex(ValueError, "blocked"):
                scan(b"sample")
        self.client.force_login(self.user)
        path = f"/api/v1/companies/{self.c.pk}/vouchers/"
        self.assertEqual(self.client.get(path).status_code, 200)
        self.user.device_set.update(seen=now() - timedelta(minutes=35))
        with self.settings(IDLE_MINUTES=30):
            self.assertEqual(self.client.get(path).status_code, 401)
        self.assertTrue(
            self.client.post("/api/", dict(action="state"), content_type="application/json").json()[
                "guest"
            ]
        )

    def test_signed_event_archive(self):
        from io import StringIO
        from unittest.mock import patch

        from django.core.management import CommandError, call_command

        self.buy()
        output = StringIO()
        call_command("audit_archive", stdout=output)
        content = output.getvalue()
        self.sale()

        def check(text):
            with patch("sys.stdin", StringIO(text)):
                call_command("audit_archive", "--check", stdout=StringIO())

        check(content)
        with self.assertRaises(CommandError):
            check(content.splitlines(keepends=True)[0])
        self.c.event_set.filter(pk=self.c.event_set.first().pk).update(message="edited")
        with self.assertRaises(CommandError):
            check(content)

    def test_period_contribution_policy(self):
        self.do("employee", code="T", name="Test", department="Sales", salary=10000)
        employee = self.c.employee_set.get().pk
        rule = dict(
            effective=self.day,
            fund="PF",
            mode="Fixed",
            worker=4,
            business=6,
            cap=2500,
            reference="Test terms",
        )
        self.do("fund_policy", **rule)
        args = dict(
            cash="1010", period=self.day[:7], employees=[dict(employee=employee, amount=10000)]
        )
        with self.assertRaisesRegex(ValueError, "changed"):
            self.do("pay_run", **args, PF_employee=4, PF_employer=6)
        with self.assertRaisesRegex(ValueError, "approved"):
            self.do("pay_run", **args, PF_employee=5, PF_employer=6, fund_revision=1)
        self.do("pay_run", **args, PF_employee=4, PF_employer=6, fund_revision=1)
        self.assertEqual(self.balance("PAYPF"), -25000)
        self.assertEqual(self.balance("1010"), -990000)
        with self.assertRaisesRegex(ValueError, "posted"):
            self.do("fund_policy", **rule)
        self.reconcile()

    def test_fund_eligibility_blocks_batch(self):
        self.do("employee", code="E", name="Test", department="Sales", salary=10000)
        employee = self.c.employee_set.get().pk
        self.do("eligibility", employee=employee, SSF="Required", PF="Excluded", CIT="Optional")
        args = dict(
            cash="1010", period=self.day[:7], employees=[dict(employee=employee, amount=10000)]
        )
        with self.assertRaisesRegex(ValueError, "SSF"):
            self.do("pay_run", **args)
        with self.assertRaisesRegex(ValueError, "PF"):
            self.do("pay_run", **args, SSF_employee=1, PF_employee=2)
        self.do("pay_run", **args, SSF_employee=1)
        self.reconcile()

    def test_deposited_cheque_bounces(self):
        bill = self.buy()
        self.do("cheque", bill=bill.pk, amount=100, bank="1010", due=self.day, number="B4")
        pk = self.c.cheque_set.get().pk
        self.do("cheque_action", id=pk, status="Deposited")
        self.assertEqual(remaining(bill), bill.total - 10000)
        self.do("cheque_action", id=pk, status="Bounced")
        self.assertEqual(remaining(bill), bill.total)
        self.reconcile()

    def test_history_replay_controls(self):
        from .history import HEADERS, preview

        def row(**kw):
            return ",".join(str(kw.get(k, "")) for k in HEADERS)

        text = "\n".join(
            [
                ",".join(HEADERS),
                row(
                    id="PUR-1",
                    day=self.day,
                    kind="purchase",
                    total="113",
                    vat="13",
                    party="Supplier",
                    sku="N1",
                    qty=2,
                    price=50,
                ),
                row(
                    id="INV-4",
                    day=self.day,
                    kind="sale",
                    total="113",
                    vat="13",
                    party="Customer",
                    sku="N1",
                    qty=1,
                    price=100,
                ),
                row(
                    id="REC-5",
                    day=self.day,
                    kind="receipt",
                    total="99",
                    vat="0",
                    party="Customer",
                    cash="1010",
                    against="INV-4",
                    amount=99,
                ),
            ]
        )
        reviewer = User.objects.create_user("review-history")
        self.do("member", username=reviewer.username, role="Accountant")
        self.c.review_journals = True
        self.c.save()
        data = dict(action="history_preview", cid=self.c.pk, text=text)
        with self.assertRaisesRegex(ValueError, "Source total"):
            preview(self.user, {**data, "text": text.replace("113", "114")})
        plan = preview(self.user, data)
        self.assertFalse(self.c.document_set.exists())
        self.assertEqual(len(plan["vouchers"]), 3)
        with self.assertRaises(ValueError):
            self.do("history_commit", ticket=plan["ticket"], text=text)
        self.assertFalse(self.c.sourcevoucher_set.exists())
        review = preview(
            reviewer, {**data, "action": "history_approve", "reviewed": plan["digest"]}
        )
        payload = dict(
            ticket=plan["ticket"], approval=review["ticket"], text=text, key=str(uuid4())
        )
        with self.assertRaisesRegex(ValueError, "changed"):
            self.do("history_commit", **{**payload, "text": text.replace("REC-5", "REC-6")})
        self.assertFalse(self.c.document_set.exists())
        result = self.do("history_commit", **payload)
        self.assertEqual(self.do("history_commit", **payload), result)
        self.assertEqual(self.balance("1100"), 1400)
        self.assertEqual(self.balance("1200"), 5000)
        self.assertEqual(self.c.sourcevoucher_set.count(), 3)
        with self.assertRaisesRegex(ValueError, "already imported"):
            preview(self.user, data)
        self.reconcile()

        pk = self.c.event_set.get(result__has_key="imported").pk
        self.do("history_undo", id=pk, memo="Wrong company")
        self.assertEqual((self.balance("1100"), self.balance("1200")), (0, 0))
        self.assertEqual(self.c.sourcevoucher_set.count(), 3)
        with self.assertRaises(ValueError):
            self.do("history_undo", id=pk, memo="Again")
        self.reconcile()

    def test_layout_ownership_and_snapshot(self):
        import base64

        self.do(
            "bill_layout",
            heading="Original",
            paper="A5",
            pixels=base64.b64encode(bytes(160 * 64 * 4)).decode(),
        )
        d = self.do("pos", lines=[dict(product=self.service, price=30, qty=1)])
        self.do("bill_layout", heading="Changed", paper="thermal80", remove_logo="yes")
        d.refresh_from_db()
        self.assertEqual(d.data["layout"]["heading"], "Original")
        url = f"/logo/{d.data['layout']['logo']}/"
        other = User.objects.create_user("outsider")
        self.client.force_login(other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.user)
        self.assertTrue(
            b"".join(self.client.get(url).streaming_content).startswith(b"\x89PNG\r\n\x1a\n")
        )

    def test_queued_bill_requires_unchanged_scope_and_register(self):
        from .checkpoint import scope

        request = dict(
            queued_shift=0,
            queued_scope=scope(self.c.membership_set.get()),
            lines=[dict(product=self.service, price=10, qty=1)],
        )
        with self.assertRaisesRegex(ValueError, "original account"):
            self.do("pos", **{**request, "queued_scope": "wrong"})
        self.do("open_shift", opening=50)
        with self.assertRaisesRegex(ValueError, "Register changed"):
            self.do("pos", **request)
        self.assertEqual(self.c.document_set.count(), 0)

    def test_attendance_pay(self):
        self.do("employee", code="A", department="Sales", name="Team", salary=10000)
        employee = self.c.employee_set.get().pk
        self.do("attendance", day="2024-02-01", employee=employee, status="Present", overtime=90)
        self.do("attendance", day="2024-02-02", employee=employee, status="Unpaid leave")
        values = dict(
            employee=employee,
            period="2024-02",
            use_attendance="yes",
            hour_rate=200,
            day_rate=500,
            bonus=150,
            allowances=100,
        )
        with self.assertRaisesRegex(ValueError, "attendance changed"):
            self.do("payroll", amount=10000, **values)
        d = self.do("payroll", amount=10050, **values)
        self.assertEqual(d.data["earnings"]["overtime"], 30000)
        with self.assertRaisesRegex(ValueError, "already posted"):
            self.do("attendance", day="2024-02-02", employee=employee, status="Present")
        self.reconcile()

    def test_contributions_and_payslip(self):
        self.do("employee", code="ONE", department="Sales", name="Employee", salary=15000)
        data = dict(
            employee=self.c.employee_set.get().id,
            amount="15000",
            period=self.day[:7],
            tds="100",
            contribution_base="10000",
            SSF_employee="11",
            SSF_employer="20",
            CIT_employee="1",
        )
        pay = self.do("payroll", **data)
        self.assertEqual(pay.data["net_pay"], 1370000)
        self.assertEqual(self.balance("5200"), 1700000)
        self.assertEqual(self.balance("PAYSSF"), -310000)
        self.assertEqual(self.balance("PAYCIT"), -10000)
        self.assertEqual(self.balance("1010"), -1370000)
        self.reconcile()
        self.reverse(pay)
        self.assertEqual(self.balance("PAYSSF"), 0)
        with self.assertRaisesRegex(ValueError, "take-home"):
            self.do("payroll", **{**data, "PF_employee": "100", "contribution_base": "15000"})
        self.reconcile()

    def test_security_policy_and_password_rotation(self):
        self.user.set_password("current-Password-7823")
        self.user.save()
        self.client.force_login(self.user)
        other = Client()
        other.force_login(self.user)

        def api(action, **data):
            return self.client.post(
                "/api/", dict(action=action, cid=self.c.pk, **data), content_type="application/json"
            )

        with self.settings(REQUIRE_MFA=True):
            self.assertEqual(api("state").json(), {"enroll": True})
            self.assertEqual(api("portfolio").status_code, 400)
            self.assertEqual(api("begin_mfa", password="current-Password-7823").status_code, 200)
        new = uuid4().hex
        self.assertEqual(
            api(
                "change_password",
                password="current-Password-7823",
                new_password=new,
                repeat_password=new,
            ).status_code,
            200,
        )
        self.assertEqual(api("state").json()["company"]["id"], self.c.pk)
        self.assertTrue(
            other.post("/api/", {"action": "state"}, content_type="application/json").json()[
                "guest"
            ]
        )

    def test_split_discount_returns_and_drawer(self):
        self.buy()
        self.do("open_shift", opening=20)
        data = dict(
            cash="1000",
            split_account="1010",
            split_amount="46.70",
            payment_ref="pay-12",
            bill_discount=10,
            lines=[
                dict(product=self.item, price=105, qty=1, discount=5),
                dict(product=self.service, price=50, qty=1),
            ],
        )
        d = self.do("pos", **data)
        self.assertEqual((d.total, d.tax), (15213, 1213))
        self.assertEqual([line["discount"] for line in d.data["lines"]], [1167, 333])
        self.assertEqual(self.balance("1000"), 10543)
        self.assertEqual(self.balance("1010"), 4670)
        with self.assertRaisesRegex(ValueError, "already posted"):
            self.do("pos", **data)
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.do("pos", **{**data, "split_account": "1000"})
        self.do("credit", against=d.id, product=self.service, qty=1, cash="1000", memo="Return")
        with self.assertRaisesRegex(ValueError, "Denominations"):
            self.do("close_shift", counted="79", note_50=1)
        self.do("close_shift", counted="79", note_50=1, note_20=1, note_5=1, note_2=2)
        self.assertEqual(self.c.shift_set.get().expected, 7876)
        self.reconcile()

    def test_batch_transfer_and_return(self):
        item = self.do(
            "product", sku="B", name="Tracked", stock="yes", unit="pc", tracking="batch"
        )["id"]

        def row(code, qty=1, **kw):
            return [dict(product=item, price=10, qty=qty, lot=code, **kw)]

        self.do(
            "purchase",
            party=self.supplier,
            reference="old",
            day="2023-03-01",
            lines=row("old", expiry="2023-03-02"),
        )
        self.do("purchase", party=self.supplier, reference="fresh", lines=row("new", 3))
        with self.assertRaisesRegex(ValueError, "expired"):
            self.do("pos", lines=row("old"))
        with self.assertRaisesRegex(ValueError, "Insufficient"):
            self.do("pos", lines=row("new", 4))
        self.do("warehouse", name="Shop")
        self.do("transfer", product=item, qty=2, lot="new", target="Shop")
        inv = self.do("pos", warehouse="Shop", lines=row("new"))
        note = self.do("credit", against=inv.pk, product=item, qty=1, memo="Refund")
        self.assertEqual(inv.moves.get().lot, note.moves.get().lot)
        self.reverse(note)
        self.reverse(inv)
        self.reconcile()

    def test_serial_unique_and_prices(self):
        item = self.do(
            "product", sku="IMEI", name="Phone", stock="yes", unit="pc", tracking="serial"
        )["id"]
        self.do("price_rule", product=item, tier="Customer", customer=self.customer, price="150")
        self.assertEqual(self.c.pricerule_set.get().price, 15000)
        line = [dict(product=item, price=100, qty=1, lot="A1")]
        self.do("purchase", party=self.supplier, reference="in", lines=line)
        with self.assertRaisesRegex(ValueError, "already purchased"):
            self.do("purchase", party=self.supplier, reference="again", lines=line)
        self.do("pos", lines=line)
        self.reconcile()

    def test_postdated_cheques(self):
        self.buy()
        inv = self.sale()
        data = dict(
            bill=inv.pk,
            amount=90,
            bank="1010",
            number="Ch1",
            due=str(localdate() + timedelta(days=1)),
        )
        self.do("cheque", **data)
        cheque = self.c.cheque_set.get()
        with self.assertRaisesRegex(ValueError, "unreserved"):
            self.do("cheque", **{**data, "number": "Ch2"})
        with self.assertRaisesRegex(ValueError, "not due"):
            self.do("cheque_action", id=cheque.id, status="Deposited")
        self.assertEqual(remaining(inv), 11300)
        self.do("cheque_action", id=cheque.id, status="Cancelled")
        self.do("cheque", **{**data, "number": "Ch2", "due": self.day})
        pk = self.c.cheque_set.get(status="Pending").pk
        payment = self.do("cheque_action", id=pk, status="Deposited")
        self.assertEqual(remaining(inv), 2300)
        with self.assertRaisesRegex(ValueError, "processed"):
            self.do("cheque_action", id=pk, status="Deposited")
        self.reverse(payment)
        self.assertEqual(remaining(inv), 11300)
        self.assertEqual(self.c.cheque_set.get(pk=pk).status, "Reversed")
        self.reconcile()

    def loan_terms(self, **changes):
        return {
            "lender": "Nepal Test Bank",
            "reference": "N-123",
            "memo": "Term financing",
            "day": "2024-01-05",
            "first_due": "2024-01-31",
            "amount": "1000",
            "annual_rate": "12",
            "method": "equal_principal",
            "months": "3",
            **changes,
        }

    def test_recipe_overhead_and_project_split(self):
        self.buy()
        output = self.do("product", name="Pack", sku="P", stock="yes", unit="box")["id"]
        recipe = self.do(
            "recipe", output=output, outputQty=1, lines=[dict(product=self.item, qty=2)]
        )["id"]
        self.do("project", name="A")
        self.do("project", name="B")
        p, q = list(self.c.project_set.order_by("pk"))
        cost = self.do(
            "expense",
            amount=20,
            memo="Labour",
            account="5900",
            project=p.pk,
            second_project=q.pk,
            second_percent="20",
        )
        self.assertEqual(cost.data["second_project"], q.pk)
        run = dict(recipe=recipe, output=output, qty=2, overhead=20, overhead_account="5900")
        with self.assertRaisesRegex(ValueError, "scaled"):
            self.do("produce", lines=[dict(product=self.item, qty=3)], **run)
        doc = self.do("produce", lines=[dict(product=self.item, qty=4)], **run)
        self.assertEqual(doc.total, 18000)
        self.assertEqual(self.balance("5900"), 0)
        self.assertEqual(self.balance("1200"), 42000)
        self.reconcile()
        self.reverse(doc)
        self.assertEqual(self.reverse(cost).data["second_project"], q.pk)
        self.reconcile()

    def test_exact_match_rejects_ambiguity(self):
        exp = self.do("expense", amount=40, memo="Fuel", account="5900")
        row = self.c.statement_set.create(day=self.day, amount=-4000, reference="one")
        line = dict(id=row.pk, entry=exp.entries.get(account__code="1010").pk)
        self.do("match_exact", lines=[line])
        self.reconcile()
        self.do("unmatch", id=row.pk)
        self.c.statement_set.create(day=self.day, amount=-4000, reference="two")
        with self.assertRaisesRegex(ValueError, "matches changed"):
            self.do("match_exact", lines=[line])

    def test_payoff_before_due_and_reversal(self):
        from .loans import schedule

        loan = self.do("loan", **self.loan_terms())
        values = dict(
            loan=loan.pk,
            installment=1,
            payoff="yes",
            principal="1000",
            interest="4.15",
            day="2024-01-18",
            memo="Settlement",
            account="5900",
        )
        pay = self.do("loan_payment", **values)
        self.assertEqual(self.balance(loan.data["ledger"]), 0)
        self.assertEqual(pay.total, 100415)
        self.assertEqual(len(schedule(self.c, values)["rows"]), 1)
        with self.assertRaisesRegex(ValueError, "paid off"):
            self.do("loan_payment", **{**values, "installment": 2})
        self.reconcile()
        self.reverse(pay)
        self.assertEqual(len(schedule(self.c, values)["rows"]), 3)
        self.reconcile()

    def test_loan_schedule_rounding_and_controls(self):
        from .loans import schedule

        terms = self.loan_terms()
        preview = schedule(self.c, terms)
        self.assertFalse(self.c.document_set.exists())
        self.assertEqual(
            [r["due"] for r in preview["rows"]], ["2024-01-31", "2024-02-29", "2024-03-31"]
        )
        self.assertEqual([r["principal"] for r in preview["rows"]], [33333, 33334, 33333])
        self.assertEqual([r["interest"] for r in preview["rows"]], [1000, 667, 333])
        loan = self.do("loan", **terms)
        code = loan.data["ledger"]
        self.assertEqual(self.balance(code), -100000)
        self.assertEqual(self.balance("2300"), 0)
        with self.assertRaisesRegex(ValueError, "already in use"):
            self.do("loan", **self.loan_terms(reference="n-123"))
        with self.assertRaisesRegex(ValueError, "control"):
            self.do(
                "journal",
                memo="No",
                lines=[dict(account=code, debit=1), dict(account="1010", credit=1)],
            )
        with self.assertRaisesRegex(ValueError, "control"):
            self.do(
                "schedule", debit=code, credit="1010", total=1, months=1, start=self.day, memo="No"
            )
        with self.assertRaises(ValueError):
            self.do("funds", purpose="Repay", memo="Pooled", amount=1)
        payment = dict(loan=loan.id, installment=1, account="5900", memo="Servicing")
        with self.assertRaisesRegex(ValueError, "due date"):
            self.do("loan_payment", **payment, day="2024-01-30")
        first = self.do("loan_payment", **payment)
        self.assertEqual(first.total, 34333)
        self.assertEqual(self.balance(code), -66667)
        with self.assertRaisesRegex(ValueError, "Installment changed"):
            self.do("loan_payment", **payment)
        with self.assertRaisesRegex(ValueError, "payments first"):
            self.reverse(loan)
        second = self.do("loan_payment", **{**payment, "installment": 2})
        with self.assertRaisesRegex(ValueError, "latest loan"):
            self.reverse(first)
        self.reverse(second)
        self.assertEqual(self.balance(code), -66667)
        for n in (2, 3):
            self.do("loan_payment", **{**payment, "installment": n})
        self.assertEqual(self.balance(code), 0)
        self.assertEqual(self.balance("5900"), 2000)
        self.assertEqual(self.balance("1010"), -2000)
        self.reconcile()

    def test_loan_emi_and_isolation(self):
        from .loans import schedule

        rows = schedule(self.c, self.loan_terms(method="emi", months="12"))["rows"]
        self.assertEqual(rows[0]["payment"], 8885)
        self.assertEqual(sum(r["principal"] for r in rows), 100000)
        self.assertEqual(rows[-1]["remaining"], 0)
        zero = schedule(self.c, self.loan_terms(annual_rate="0", method="emi"))
        self.assertEqual(zero["interest"], 0)
        loan = self.do("loan", **self.loan_terms())
        other = create_company(self.user, dict(name="Another"))
        with self.assertRaises(ValueError):
            schedule(other, dict(loan=loan.id))
        with self.assertRaises(ValueError):
            execute(
                self.user,
                other.id,
                dict(
                    key=str(uuid4()),
                    action="loan_payment",
                    day=self.day,
                    loan=loan.id,
                    installment=1,
                    account="5900",
                    memo="Servicing",
                ),
            )
        self.reverse(loan)
        self.assertEqual(self.balance(loan.data["ledger"]), 0)
        self.reconcile()

    def test_loan_invalid_terms(self):
        for fields in [
            dict(months="0"),
            dict(months="361"),
            dict(annual_rate="100.01"),
            dict(first_due="2024-01-04"),
            dict(amount="0.02"),
            dict(method="other"),
        ]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.do("loan", **self.loan_terms(**fields))
        self.assertFalse(self.c.account_set.filter(code__startswith="LN").exists())

    def test_independent_recalculation_rejects_changed_rate(self):
        from django.core.management import CommandError

        doc = self.buy()
        doc.data["vat"] = 1200
        doc.save(update_fields=["data"])
        with self.assertRaises(CommandError):
            self.reconcile()

    def test_inclusive_fractional_order(self):
        reviewer = User.objects.create_user("checker")
        self.do("member", username=reviewer.username, role="Accountant")
        order = self.do(
            "order",
            party=self.supplier,
            pricing="inclusive",
            lines=[dict(product=self.item, qty="2.5", price="1.05")],
        )["id"]
        execute(
            reviewer,
            self.c.pk,
            dict(action="review", id=order, key=str(uuid4()), status="Approved"),
        )
        one = self.do("fulfill", id=order, reference="A", deliver={str(self.item): "1.25"})
        two = self.do("fulfill", id=order, reference="B")
        self.assertEqual(one.total + two.total, 263)
        self.assertEqual(one.tax + two.tax, 30)
        self.reconcile()

    def test_bank_books_and_matching(self):
        self.do("account", code="1020", kind="Asset", book="bank", name="Reserve", group="Deposits")
        with self.assertRaises(ValueError):
            self.do("account", code="4400", kind="Income", book="cash", name="Invalid")
        self.do("funds", purpose="Capital", amount=120, memo="Start")
        transfer = self.do(
            "funds", purpose="Transfer", cash="1010", destination="1020", amount=40, memo="Move"
        )
        self.assertEqual(self.balance("1010"), 8000)
        self.assertEqual(self.balance("1020"), 4000)
        for bank in ("1010", "1020"):
            self.do("statement", bank=bank, csv=f"date,reference,amount\n{self.day},R1,40")
        e = transfer.entries.get(account__code="1020")
        with self.assertRaises(ObjectDoesNotExist):
            self.do("match", id=self.c.statement_set.get(bank="1010").pk, entry=e.pk)
        self.do("match", id=self.c.statement_set.get(bank="1020").pk, entry=e.pk)
        from .registers import account_book

        book = account_book(
            self.c.membership_set.get(),
            dict(account="1020", start=self.day, end=self.day, through=transfer.pk),
        )
        self.assertEqual((book["cleared"], book["uncleared"]), (4000, 0))
        with self.assertRaises(ValueError):
            self.reverse(transfer)
        self.reconcile()

    def test_ledger_page_boundaries(self):
        from .checkpoint import scope
        from .registers import account_book

        yesterday = str(localdate() - timedelta(days=1))
        self.do("funds", purpose="Capital", amount=10, memo="Start", day=yesterday)
        # Two journals with repeated account lines span a page on the same day.
        for i in range(2):
            d = self.do(
                "journal",
                memo="Test",
                lines=[dict(account="1000", credit=40)] + [dict(account="1010", debit=1)] * 40,
            )
        m = self.c.membership_set.get()
        query = dict(account="1010", start=self.day, end=self.day, through=d.id)
        self.do("funds", purpose="Withdrawal", amount=1, memo="After cutoff")
        with self.assertNumQueries(3):
            first = account_book(m, query)
        self.assertEqual(first["opening"], 1000)
        self.assertEqual(first["rows"][-1]["balance"], 8500)
        with self.assertNumQueries(3):
            second = account_book(m, {**query, "offset": 75})
        self.assertEqual(len(second["rows"]), 5)
        self.assertEqual(second["rows"][0]["balance"], 8600)
        self.assertEqual(second["rows"][-1]["balance"], second["closing"])
        self.assertEqual(second["closing"], 9000)
        self.client.force_login(self.user)
        payload = dict(**query, action="account_book", scope=scope(m), cid=self.c.pk)
        self.assertEqual(
            self.client.post("/api/", payload, content_type="application/json").json()["count"], 80
        )
        other = create_company(User.objects.create_user("otherbook"), dict(name="Other"))
        # Even an inconsistent imported foreign key must never reveal another
        # company's voucher or add its amount to the account totals.
        foreign = other.document_set.create(
            author=other.membership_set.get().user,
            kind="journal",
            number="OTHER",
            total=5000,
            day=self.day,
        )
        Entry.objects.create(
            account=self.c.account_set.get(code="1010"), document=foreign, amount=5000
        )
        scoped = account_book(m, {**query, "through": foreign.pk})
        self.assertEqual((scoped["count"], scoped["closing"]), (81, 8900))
        payload["cid"] = other.pk
        self.assertEqual(
            self.client.post("/api/", payload, content_type="application/json").status_code, 400
        )

    def test_inclusive_vat_and_notes(self):
        zero = self.do("product", name="Zero rated", sku="Z", unit="ea", taxable="zero", price=1)[
            "id"
        ]
        purchase = self.do(
            "purchase",
            party=self.supplier,
            reference="inc",
            pricing="inclusive",
            lines=[dict(product=self.item, qty=3, price="113")],
        )
        self.assertEqual(purchase.tax, 3900)
        self.assertEqual(self.balance("1200"), 30000)
        sale = self.do(
            "sale",
            party=self.customer,
            pricing="inclusive",
            lines=[
                dict(product=self.item, qty=3, price="114", discount="3"),
                dict(product=zero, qty=1, price=10),
                dict(product=self.service, qty=1, price=20),
            ],
        )
        self.assertTrue(sale.data["lines"][1]["zero_rated"])
        self.assertEqual(sale.tax, 3900)
        self.assertEqual(sale.total, 36900)
        self.do("settings", name="Changed", vat=15)
        credit = self.do("credit", against=sale.id, qty=1, product=self.item, memo="Return")
        self.assertEqual(credit.tax, 1300)
        self.assertEqual(credit.data["pricing"], "inclusive")
        self.reverse(credit)
        self.reconcile()

    def test_tax_rate_dates_and_tds(self):
        self.do("vat_rate", effective=self.day, vat="15")
        old = str(localdate() - timedelta(days=1))
        exp = self.do(
            "expense",
            account="5300",
            day=old,
            pricing="exclusive",
            reference="B1",
            amount=100,
            memo="Rent",
            tds_rate="1.5",
        )
        self.assertEqual((exp.tax, exp.total, exp.data["tds"]), (1300, 11300, 150))
        self.assertEqual(self.balance("1010"), -11150)
        exp = self.do(
            "expense",
            account="5300",
            pricing="inclusive",
            reference="B2",
            amount=115,
            memo="Rent",
            tds_rate="2",
            tds_base=50,
        )
        self.assertEqual((exp.tax, exp.data["tds"]), (1500, 100))
        self.assertEqual(self.balance("5300"), 20000)
        with self.assertRaises(ValueError):
            self.do("vat_rate", effective=old, vat="6")
        self.reverse(exp)
        self.reconcile()

    def test_receivable_withholding_and_recovery(self):
        bill = self.do(
            "sale", party=self.customer, lines=[dict(product=self.service, qty=1, price="100.50")]
        )
        data = dict(party=self.customer, lines=[dict(invoice=bill.id, amount="100.50")], tds_rate=1)
        for bad in (dict(tds=10), dict(tds_base=101)):
            with self.assertRaises(ValueError):
                self.do("receipt", **data, **bad)
        receipt = self.do("receipt", **data)
        self.assertEqual(receipt.data["tds"], 101)
        self.do("tax_payment", purpose="TDS recovery", amount="1.01", memo="Received")
        self.assertEqual(self.balance("1310"), 0)
        self.assertEqual(self.balance("1010"), 10050)
        self.reconcile()

    def test_writeoffs_and_reversal_dates(self):
        old = str(localdate() - timedelta(days=1))
        sale = self.do(
            "sale",
            party=self.customer,
            day=old,
            lines=[dict(product=self.service, qty=2, price=20)],
        )
        adjustment = self.do(
            "writeoff", invoice=sale.id, day=old, account="5900", amount=40, memo="Uncollectable"
        )
        self.assertEqual(remaining(sale), 0)
        self.reconcile()
        self.reverse(adjustment)
        with self.assertRaisesRegex(ValueError, "settlement reversal"):
            self.do(
                "receipt", day=old, party=self.customer, lines=[dict(invoice=sale.id, amount=40)]
            )
        self.assertEqual(remaining(sale), 4000)
        purchase = self.buy()
        self.do("writeoff", invoice=purchase.id, account="4100", amount=2, memo="Supplier waiver")
        self.assertEqual(remaining(purchase), purchase.total - 200)
        self.reconcile()

    def test_fiscal_loss_and_next_year(self):
        from .finance import closing_preview

        self.do("expense", account="5300", amount=125, memo="Rent", day="2023-08-30")
        self.do(
            "sale",
            party=self.customer,
            day="2024-08-30",
            lines=[dict(product=self.service, qty=1, price=150)],
        )
        for expected in (-12500, 15000):
            self.c.refresh_from_db()
            preview = closing_preview(self.c)
            self.assertEqual(preview["net"], expected)
            self.do("fiscal_close", token_id=preview["token"], confirm=preview["day"])
        self.assertEqual(self.balance("3100"), -2500)
        self.reconcile()

    def test_schedule_and_closing_privileges(self):
        user = User.objects.create_user("auditor")
        self.do("member", username=user.username, role="Viewer")
        self.client.force_login(user)
        data = dict(action="closing_preview", cid=self.c.pk)
        response = self.client.post("/api/", data, content_type="application/json")
        self.assertEqual(response.status_code, 400)
        for action in ("credit_limit", "schedule", "fiscal_close", "journal_policy", "pay_run"):
            with self.assertRaisesRegex(ValueError, "Read-only"):
                execute(user, self.c.pk, {"action": action, "key": str(uuid4())})
        with self.assertRaisesRegex(ValueError, "control"):
            self.do(
                "schedule",
                start=self.day,
                months=2,
                total=500,
                memo="Invalid",
                debit="1100",
                credit="4000",
            )
        self.assertFalse(self.c.schedule_set.exists())

    def test_salary_batch_rolls_back_and_retries(self):
        for code in ("A", "B"):
            self.do("employee", code=code, department="Front", name=code, salary=25000)
        rows = [dict(employee=e.pk, amount=25000, tds=250) for e in self.c.employee_set.all()]
        run = dict(period=self.day[:7], cash="1010", key=str(uuid4()))
        with self.assertRaises(ValueError):
            self.do("pay_run", employees=[rows[0], rows[0]], **run)
        self.assertEqual(self.balance("5200"), 0)
        result = self.do("pay_run", employees=rows, **run)
        self.assertEqual(self.do("pay_run", employees=rows, **run), result)
        self.assertEqual(self.balance("5200"), 5000000)
        self.assertEqual(self.balance("2200"), -50000)
        self.assertEqual(self.balance("1010"), -4950000)
        self.reconcile()

    def test_split_fulfillment_and_reopen(self):
        reviewer = User.objects.create_user("reviewer")
        self.do("member", username="reviewer", role="Accountant")
        order = self.do(
            "order", party=self.supplier, lines=[dict(product=self.item, qty=3, price="1.04")]
        )["id"]
        execute(
            reviewer,
            self.c.pk,
            dict(key=str(uuid4()), action="review", id=order, status="Approved"),
        )
        first = self.do("fulfill", id=order, deliver={str(self.item): 1}, reference="one")
        self.assertEqual(self.c.order_set.get().status, "Partial")
        with self.assertRaises(ValueError):
            self.do("fulfill", id=order, deliver={str(self.item): 3}, reference="two")
        second = self.do("fulfill", id=order, reference="two")
        self.assertEqual(first.total + second.total, self.c.order_set.get().details["total"])
        with self.assertRaises(ValueError):
            self.reverse(first)
        self.reverse(second)
        self.assertEqual(self.c.order_set.get().status, "Partial")
        self.do("fulfill", id=order, reference="three")
        self.assertEqual(self.c.order_set.get().status, "Fulfilled")
        self.reconcile()

    def test_trade_through_close(self):
        from pathlib import Path

        from .validation import compare

        self.do("funds", purpose="Capital", cash="1010", amount=2000, memo="Opening capital")
        bill = self.buy(q=10, price=40)
        self.do("payment", party=self.supplier, lines=[dict(invoice=bill.id, amount=452)])
        self.do("credit_limit", party=self.customer, limit="600")
        invoice = self.do(
            "sale",
            party=self.customer,
            lines=[dict(product=self.item, price=100, qty=6)],
            credit_override=dict(
                party=self.customer,
                limit=60000,
                outstanding=0,
                total=67800,
                reason="Order authorized",
            ),
        )
        self.do("receipt", party=self.customer, lines=[dict(invoice=invoice.id, amount=200)])
        self.do("credit", against=invoice.pk, product=self.item, qty=1, memo="Resalable return")
        self.assertEqual(remaining(invoice), 36500)
        self.do("receipt", party=self.customer, lines=[dict(invoice=invoice.id, amount=365)])
        self.do("expense", account="5300", cash="1010", amount=50, memo="Rent")
        self.do("tax_payment", purpose="VAT", offset=52, amount=13, memo="VAT")
        self.assertEqual((remaining(invoice), remaining(bill)), (0, 0))
        self.assertEqual(stock(self.c.product_set.get(pk=self.item), localdate()), (5000, 20000))
        folder = Path(__file__).resolve().parents[1] / "docs" / "trading-example"
        payload = dict(
            start=self.day,
            end=self.day,
            trial=(folder / "trial.csv").read_text(),
            controls=(folder / "controls.csv").read_text(),
        )
        self.assertEqual(compare(self.c, payload)["differences"], 0)
        self.reconcile()
        self.do("lock")
        with self.assertRaises(ValueError):
            self.sale()
        self.assertEqual(compare(self.c, payload)["differences"], 0)

    def test_contact_edit_history_and_permissions(self):
        from .models import MailJob

        old = self.do(
            "sale", party=self.customer, lines=[dict(product=self.service, price=50, qty=1)]
        )
        change = dict(
            party=self.customer,
            revision=1,
            name="New Customer",
            pan="123456789",
            contact="old@example.org",
            address="Kathmandu",
        )
        with self.assertRaisesRegex(ValueError, "PAN"):
            self.do("edit_party", **{**change, "pan": "012"})
        with self.assertRaisesRegex(ValueError, "in use"):
            self.do("edit_party", **{**change, "name": "supplier"})
        with self.assertRaisesRegex(ValueError, "type"):
            self.do("edit_party", **change, kind="supplier")
        staff = User.objects.create_user("clerk")
        self.do("member", username=staff.username, role="Accountant")
        for action in ("edit_party", "edit_account"):
            with self.assertRaisesRegex(ValueError, "owner"):
                execute(staff, self.c.pk, dict(action=action, key=str(uuid4()), **change))
        other = create_company(self.user, dict(name="Unrelated"))
        with self.assertRaisesRegex(ValueError, "unavailable"):
            execute(self.user, other.pk, dict(action="edit_party", key=str(uuid4()), **change))
        key = str(uuid4())
        result = self.do("edit_party", key=key, **change)
        self.assertEqual(result["changes"]["name"], ["Customer", "New Customer"])
        self.assertEqual(self.do("edit_party", key=key, **change), result)
        with self.assertRaisesRegex(ValueError, "Reload"):
            self.do("edit_party", **change)
        with self.settings(MAIL_ENABLED=True):
            self.do("mail_invoice", id=old.id, recipient=change["contact"])
            self.do(
                "mail_reminders", party=self.customer, enabled="yes", recipient=change["contact"]
            )
        self.do("edit_party", **{**change, "revision": 2, "contact": "new@example.org"})
        self.assertEqual(MailJob.objects.get(invoice=old).state, "cancelled")
        self.c.refresh_from_db()
        self.assertNotIn(str(self.customer), self.c.preferences["reminders"])
        old.refresh_from_db()
        self.assertEqual(old.data["party"], ["Customer", "", ""])
        current = self.do(
            "sale", party=self.customer, lines=[dict(product=self.service, price=50, qty=1)]
        )
        self.assertEqual(current.data["party"], ["New Customer", "123456789", "Kathmandu"])
        self.do("receipt", party=self.customer, lines=[dict(invoice=old.id, amount=50)])
        self.assertEqual(self.balance("1100"), 5000)
        self.reconcile()

    def test_ledger_edit_guards(self):
        self.do("account", code="5930", name="Rentals", kind="Expense", group="Operations")
        ledger = self.c.account_set.get(code="5930")
        item = dict(id=ledger.pk, revision=1, name="Vehicles", group="Admin / Travel")
        with self.assertRaisesRegex(ValueError, "fixed"):
            self.do("edit_account", **item, kind="Asset")
        with self.assertRaisesRegex(ValueError, "Built-in"):
            self.do("edit_account", **{**item, "id": self.c.account_set.get(code="1200").pk})
        with self.assertRaisesRegex(ValueError, "every level"):
            self.do("edit_account", **{**item, "group": "A//B"})
        self.do("expense", account="5930", amount=20, memo="Taxi")
        self.do("edit_account", **item)
        with self.assertRaisesRegex(ValueError, "Reload"):
            self.do("ledger_group", account="5930", group="Test", revision=1)
        ledger.refresh_from_db()
        self.assertEqual(
            (ledger.name, ledger.group, ledger.revision), ("Vehicles", "Admin/Travel", 2)
        )
        self.assertEqual(self.balance("5930"), 2000)
        self.reconcile()

    def test_credit_exception_exact_and_one_time(self):
        from .views import document_page

        self.do("credit_limit", party=self.customer, limit="80", revision=1)
        self.buy()
        payload = dict(party=self.customer, lines=[dict(product=self.item, price=100, qty=1)])
        authorization = dict(
            party=self.customer,
            outstanding=0,
            limit=8000,
            total=11300,
            reason="Approved by manager",
        )
        with self.assertRaisesRegex(ValueError, "Reload"):
            self.do("credit_limit", party=self.customer, revision=1, limit="500")
        with self.assertRaisesRegex(ValueError, "Credit limit"):
            self.do("sale", **payload)
        with self.assertRaisesRegex(ValueError, "reason"):
            self.do("sale", **payload, credit_override={**authorization, "reason": " "})
        with self.assertRaisesRegex(ValueError, "exposure"):
            self.do("sale", **payload, credit_override={**authorization, "total": 10000})
        clerk = User.objects.create_user("clerk")
        self.do("member", username=clerk.username, role="Accountant")
        with self.assertRaisesRegex(ValueError, "owner"):
            execute(
                clerk,
                self.c.pk,
                dict(
                    action="sale",
                    key=str(uuid4()),
                    day=self.day,
                    **payload,
                    credit_override=authorization,
                ),
            )
        key = str(uuid4())
        inv = self.do("sale", key=key, **payload, credit_override=authorization)
        self.assertEqual(inv.data["credit_override"]["excess"], 3300)
        self.assertEqual(inv, self.do("sale", key=key, **payload, credit_override=authorization))
        self.assertEqual(self.c.party_set.get(pk=self.customer).credit_limit, 8000)
        self.assertNotIn(
            "credit_override",
            document_page(self.c.membership_set.get(user=clerk), 0)["docs"][-1]["data"],
        )
        with self.assertRaisesRegex(ValueError, "exposure"):
            self.do("sale", **payload, credit_override=authorization)
        self.assertEqual(self.balance("1100"), 11300)
        self.reverse(inv)
        self.reconcile()

    def test_credit_exception_audit_check(self):
        from django.core.management import CommandError

        self.do("credit_limit", party=self.customer, limit="5")
        inv = self.do(
            "sale",
            party=self.customer,
            lines=[dict(product=self.service, price=10, qty=1)],
            credit_override=dict(
                party=self.customer, limit=500, outstanding=0, total=1000, reason="Review"
            ),
        )
        self.reconcile()
        inv.data.pop("credit_override")
        inv.save(update_fields=["data"])
        with self.assertRaisesRegex(CommandError, "approval history"):
            self.reconcile()

    def test_finance_vouchers_and_credit(self):
        self.do("funds", purpose="Capital", amount=500, memo="Capital")
        self.do("funds", purpose="Withdrawal", amount=50, memo="Till")
        self.do("funds", purpose="Deposit", amount=20, memo="Deposit")
        loan = self.do("funds", purpose="Borrow", amount=100, memo="Loan")
        self.do("funds", purpose="Repay", amount=30, interest=5, account="5900", memo="Servicing")
        self.assertEqual(self.balance("1000"), 3000)
        self.assertEqual(self.balance("1010"), 53500)
        self.assertEqual(self.balance("2300"), -7000)
        with self.assertRaisesRegex(ValueError, "loan repayments"):
            self.reverse(loan)
        with self.assertRaises(ValueError):
            self.do("funds", purpose="Repay", amount=71, memo="Overpay")
        self.do("credit_limit", party=self.customer, limit="113")
        self.buy()
        first = self.sale()
        with self.assertRaisesRegex(ValueError, "Credit limit"):
            self.sale()
        self.do("receipt", party=self.customer, lines=[dict(invoice=first.id, amount=113)])
        self.sale()
        self.reconcile()

    def test_tax_settlement_reversal(self):
        self.buy(q=1)
        self.sale()
        with self.assertRaises(ValueError):
            self.do("tax_payment", purpose="VAT", offset=6, amount=7, memo="VAT")
        d = self.do("tax_payment", purpose="VAT", offset="5.20", amount="7.80", memo="VAT")
        self.assertEqual(self.balance("2100"), 0)
        self.assertEqual(self.balance("1300"), 0)
        from .periods import summary

        def review_tax():
            report = summary(self.c.membership_set.get(), dict(start=self.day, end=self.day))
            self.assertFalse(any(value for _, value in report["checks"]))
            return report["tax_activity"]

        self.assertFalse(any(review_tax().values()))
        self.reconcile()
        self.reverse(d)
        self.assertEqual(self.balance("1300"), 520)
        self.do("expense", amount=100, tds=10, memo="Rent", account="5300")
        self.assertEqual(review_tax(), {"1300": 520, "2100": -1300, "1310": 0, "2200": -1000})
        self.do("tax_payment", purpose="TDS", amount=10, memo="Withholding")
        self.assertEqual(review_tax()["2200"], 0)
        self.assertEqual(self.balance("2200"), 0)
        self.reconcile()

    def test_journal_review_separation(self):
        other = User.objects.create_user("reviewer")
        self.do("member", username=other.username, role="Accountant")
        self.do("journal_policy", review="yes")
        lines = [dict(account="1010", debit=30), dict(account="3000", credit=30)]
        request = self.do("journal", memo="Capital", lines=lines)["pending"]
        self.assertFalse(self.c.document_set.exists())
        with self.assertRaisesRegex(ValueError, "different reviewer"):
            self.do("journal_review", decision="Approved", id=request)
        with self.assertRaisesRegex(ValueError, "pending journals"):
            self.do("lock")
        decision = dict(
            action="journal_review", key=str(uuid4()), decision="Approved", id=request, lines=[]
        )
        result = execute(other, self.c.pk, decision)
        self.assertEqual(execute(other, self.c.pk, decision), result)
        with self.assertRaises(ValueError):
            execute(other, self.c.pk, {**decision, "key": str(uuid4())})
        self.assertEqual(self.balance("1010"), 3000)
        with self.assertRaises(ValueError):
            execute(other, self.c.pk, dict(action="schedule", key=str(uuid4())))
        rejected = self.do("journal", memo="Wrong", lines=lines)["pending"]
        execute(
            other,
            self.c.pk,
            {
                **decision,
                "id": rejected,
                "key": str(uuid4()),
                "decision": "Rejected",
                "reason": "Duplicate",
            },
        )
        self.assertEqual(self.c.document_set.count(), 1)
        self.reconcile()

    def test_schedule_rounding_month_end_and_retry(self):
        self.do(
            "schedule",
            start="2024-01-31",
            months=3,
            total=10,
            debit="5300",
            credit="1010",
            memo="Rent",
        )
        s = self.c.schedule_set.get()
        with self.assertRaisesRegex(ValueError, "overdue schedules"):
            self.do("lock")
        first = self.do("installment", id=s.id, due="2024-01-31")
        with self.assertRaisesRegex(ValueError, "Schedule changed"):
            self.do("installment", id=s.id, due="2024-01-31")
        second = self.do("installment", id=s.id, due="2024-02-29")
        with self.assertRaises(ValueError):
            self.do("reversal", original=first.pk, day="2024-01-31", memo="Wrong order")
        self.do("reversal", original=second.pk, day="2024-02-29", memo="Correction")
        self.do("installment", id=s.id, due="2024-02-29")
        self.do("installment", id=s.id, due="2024-03-31")
        self.assertEqual(self.balance("5300"), 1000)
        self.assertIsNone(self.c.schedule_set.get().due)
        self.reconcile()

    def test_fiscal_close_preserves_operating_result(self):
        from .finance import closing_preview
        from .reports import portfolio

        day = "2024-01-01"
        self.do(
            "sale",
            party=self.customer,
            day=day,
            lines=[dict(product=self.service, qty=1, price=75)],
        )
        stale = closing_preview(self.c)
        self.do("expense", account="5300", memo="Rent", amount=20, day=day)
        preview = closing_preview(self.c)
        self.assertEqual(preview["net"], 5500)
        with self.assertRaises(ValueError):
            self.do("fiscal_close", confirm=preview["day"], token_id=stale["token"])
        close = self.do("fiscal_close", confirm=preview["day"], token_id=preview["token"])
        self.assertEqual(close.kind, "year_end")
        self.assertEqual(self.balance("3100"), -5500)
        self.assertEqual(self.balance("5300"), 0)
        self.assertEqual(self.balance("4000"), 0)
        results = portfolio(self.user, dict(start=day, end=preview["day"]))["rows"][0]
        self.assertEqual(results["income"] - results["expenses"], 5500)
        with self.assertRaises(ValueError):
            self.reverse(close)
        with self.assertRaises(ValueError):
            self.do("expense", account="5300", memo="Rent", amount=10, day=day)
        self.reconcile()

    def test_late_bank_clearance(self):
        old = str(localdate() - timedelta(days=2))
        d = self.do("funds", purpose="Capital", amount=20, day=old, memo="Seed")
        entry = d.entries.get(account__code="1010")
        self.do("lock", day=old)
        with self.assertRaises(ValueError):
            self.do("clear", id=entry.id, day=old)
        self.do("clear", id=entry.id)
        self.do("lock")
        with self.assertRaises(ValueError):
            self.do("clear", id=entry.id)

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

    def test_count_reconciliation(self):
        from django.core.management import CommandError

        count = self.do("count", product=self.item, qty=4, price=20, memo="Recount")
        self.reconcile()
        count.moves.update(quantity=3000)
        with self.assertRaises(CommandError):
            self.reconcile()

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

    def test_desk_independence_history_and_changes(self):
        from .review import desk

        auditor = User.objects.create_user("audit-team")
        self.do("member", username=auditor.username, role="Auditor")
        m = self.c.membership_set.get(user=auditor)
        bill = self.buy()

        def read():
            return desk(m, dict(id=bill.pk))

        def action(decision, **fields):
            return dict(
                id=bill.pk,
                action="voucher_review",
                decision=decision,
                key=str(uuid4()),
                version=read()["version"],
                **fields,
            )

        def queue(mode):
            return desk(m, dict(start=self.day, end=self.day, mode=mode, search="Supplier"))["rows"]

        self.assertEqual(queue("Missing files")[0]["id"], bill.pk)
        with self.assertRaisesRegex(ValueError, "Independent"):
            execute(self.user, self.c.pk, action("Verify"))
        with self.assertRaisesRegex(ValueError, "Check note"):
            execute(auditor, self.c.pk, action("Flag"))
        old = action("Verify")
        flag = action("Flag", note="Receipt missing")
        for _ in range(2):
            execute(auditor, self.c.pk, flag)
        self.assertEqual(len(read()["notes"]), 1)
        with self.assertRaisesRegex(ValueError, "changed"):
            execute(auditor, self.c.pk, old)
        execute(self.user, self.c.pk, action("Reply", note="Requested"))
        self.assertEqual(queue("Open")[0]["state"], "Replied")
        execute(auditor, self.c.pk, action("Verify"))
        self.assertEqual(len(queue("Verified")), 1)
        self.do("evidence", id=bill.pk, filename="tax.pdf", content="JVBERi0xLjQ=")
        self.assertFalse(queue("Missing files"))
        self.assertEqual(read()["state"], "Changed")
        execute(auditor, self.c.pk, action("Verify"))
        self.reverse(bill)
        self.assertEqual(queue("Open")[0]["state"], "Changed")
        self.assertEqual(len(read()["notes"]), 4)
        self.reconcile()

    def test_counter_access_and_prices(self):
        clerk = User.objects.create_user("clerk")
        self.do("member", username=clerk.username, role="Cashier")
        self.do("payroll", amount=200, memo="Restricted staff")
        doc = self.buy()
        self.do("evidence", id=doc.pk, filename="cost.pdf", content="JVBERi0xLjQ=")
        self.do(
            "pos",
            cash="1000",
            lines=[dict(product=self.item, qty=1, price=100)],
            memo="Another sale",
        )
        self.client.force_login(clerk)

        def api(action, **kw):
            return self.client.post(
                "/api/", dict(cid=self.c.id, action=action, **kw), content_type="application/json"
            )

        def post(action, **kw):
            return execute(
                clerk, self.c.id, dict(action=action, key=str(uuid4()), day=self.day, **kw)
            )

        s = api("state").json()
        self.assertEqual(s["docs"], [])
        self.assertEqual(set(s["draftKinds"]), {"pos", "open_shift", "close_shift"})
        self.assertEqual(s["parties"], [])
        for k in ("events", "staff", "orders", "statements", "files", "budgets", "loans"):
            self.assertNotIn(k, s)
        for action in (
            "audit",
            "account_book",
            "review_desk",
            "history",
            "loan_schedule",
            "import_queue",
            "closing_preview",
        ):
            self.assertEqual(api(action, scope=s["scope"], after=0).status_code, 400)
        self.assertFalse(api("portfolio", start=self.day, end=self.day).json()["rows"])
        for path in ("vouchers", "workpapers"):
            self.assertEqual(
                self.client.get(
                    f"/api/v1/companies/{self.c.pk}/{path}/", dict(start=self.day, end=self.day)
                ).status_code,
                404,
            )
        self.assertEqual(
            self.client.get(f"/evidence/{self.c.evidence_set.get().pk}/").status_code, 404
        )
        for action in (
            "journal",
            "evidence",
            "reversal",
            "member",
            "sale",
            "credit",
            "voucher_review",
        ):
            with self.assertRaisesRegex(ValueError, "Read-only"):
                post(action)
        row = dict(product=self.item, qty=1, price=100)
        with self.assertRaisesRegex(ValueError, "register"):
            post("pos", lines=[row])
        post("open_shift", opening=20)
        shift = self.c.shift_set.get()
        for changes in [
            dict(party=self.customer),
            dict(round_step=500),
            dict(bill_discount=20),
            dict(currency="USD"),
            dict(pricing="inclusive"),
            dict(lines=[dict(row, discount=10)]),
            dict(lines=[dict(row, price=90)]),
        ]:
            with self.assertRaises(ValueError):
                post("pos", counter_shift=shift.pk, **{"lines": [row], **changes})
        receipt = post("pos", cash="1000", lines=[row], counter_shift=shift.pk)
        result = api("state", scope=s["scope"])
        self.assertNotContains(result, "Restricted staff")
        self.assertNotContains(result, "Another sale")
        state = result.json()
        self.assertEqual(state["shifts"][0]["expected"], 13300)
        self.assertEqual(len(state["docs"]), 1)
        self.assertEqual(state["docs"][0]["id"], receipt["doc"])
        self.assertEqual(state["docs"][0]["moves"], [])
        self.assertEqual(state["docs"][0]["entries"], [])
        post("close_shift", counted="133", expected_shift=shift.id, expected_drawer=133)
        with self.assertRaisesRegex(ValueError, "register"):
            post("pos", cash="1000", lines=[row], counter_shift=shift.pk)
        self.reconcile()

    def test_desk_reconcile_detects_missing_history(self):
        from django.core.management.base import CommandError

        from .review import desk

        d = self.buy()
        m = self.c.membership_set.get(user=self.user)
        self.do(
            "voucher_review",
            id=d.pk,
            version=desk(m, dict(id=d.pk))["version"],
            decision="Flag",
            note="VAT",
        )
        self.reconcile()
        d.review.notes.all().delete()
        with self.assertRaisesRegex(CommandError, "review"):
            self.reconcile()

    def test_desk_period_guard(self):
        from .review import desk

        reviewer = User.objects.create_user("audit-team")
        self.do("member", username=reviewer.username, role="Auditor")
        m = self.c.membership_set.get(user=reviewer)
        doc = self.buy()
        self.do("journal_policy", review="no", resolve_before_close="yes")
        self.do(
            "voucher_review",
            id=doc.pk,
            version=desk(m, dict(id=doc.pk))["version"],
            note="Check tax",
            decision="Flag",
        )

        def verify():
            execute(
                reviewer,
                self.c.pk,
                dict(
                    action="voucher_review",
                    key=str(uuid4()),
                    id=doc.pk,
                    version=desk(m, dict(id=doc.pk))["version"],
                    decision="Verify",
                ),
            )

        with self.assertRaisesRegex(ValueError, "Resolve"):
            self.do("lock")
        verify()
        self.do("evidence", id=doc.pk, filename="changed.pdf", content="JVBERi0xLjQ=")
        with self.assertRaisesRegex(ValueError, "Resolve"):
            self.do("lock")
        verify()
        self.do("lock")
        self.reconcile()

    def test_desk_access_and_payroll(self):
        from .checkpoint import scope
        from .review import desk

        auditor = User.objects.create_user("audit-team")
        self.do("member", username=auditor.username, role="Auditor")
        m = self.c.membership_set.get(user=auditor)
        other = create_company(self.user, dict(name="Other"))
        bill = self.buy()
        salary = self.do("payroll", amount=80, memo="Sensitive")
        rev = self.reverse(salary)
        self.client.force_login(auditor)

        def read(cid, **kw):
            return self.client.post(
                "/api/",
                dict(action="review_desk", cid=cid, scope=scope(m), **kw),
                content_type="application/json",
            )

        self.assertEqual(read(other.pk, id=bill.pk).status_code, 400)
        for doc in [salary, rev]:
            self.assertEqual(read(self.c.pk, id=doc.pk).status_code, 400)
        self.assertEqual(read(self.c.pk, id=bill.pk).status_code, 200)
        for action in [
            "member",
            "receipt",
            "evidence",
            "journal",
            "journal_review",
            "save_template",
            "reversal",
            "lock",
            "archive_template",
        ]:
            with self.assertRaisesRegex(ValueError, "Read-only"):
                execute(auditor, self.c.pk, dict(action=action, key=str(uuid4())))
        period = dict(start=self.day, end=self.day)
        url = "/api/v1/companies/%s/workpapers/"
        self.assertEqual(self.client.get(url % other.pk, period).status_code, 404)
        self.do("member", username=auditor.username, role="Viewer")
        m.refresh_from_db()
        self.assertEqual(read(self.c.pk, id=bill.pk).status_code, 400)
        self.assertEqual(self.client.get(url % self.c.pk, period).status_code, 404)
        m.role = "Accountant"
        m.access = {"requests_only": True}
        m.save()
        with self.assertRaisesRegex(ValueError, "denied"):
            desk(m, period)
        self.assertEqual(self.client.get(url % self.c.pk, period).status_code, 404)

    def test_desk_workbook_totals_and_safe_cells(self):
        from io import BytesIO

        from openpyxl import load_workbook

        from .review import desk

        auditor = User.objects.create_user("audit-team")
        self.do("member", username=auditor.username, role="Auditor")
        m = self.c.membership_set.get(user=auditor)
        yesterday = str(localdate() - timedelta(days=1))
        self.do(
            "journal",
            day=yesterday,
            memo="Opening",
            lines=[dict(account="1000", debit=150), dict(account="3000", credit=150)],
        )
        d = self.do(
            "journal",
            memo="Pay",
            lines=[dict(account="1010", debit="11.25"), dict(account="1000", credit="11.25")],
        )
        self.do(
            "voucher_review",
            id=d.pk,
            decision="Flag",
            note="=1+1",
            version=desk(m, dict(id=d.pk))["version"],
        )
        self.assertEqual(
            desk(m, dict(start=self.day, end=self.day, mode="Uncleared"))["rows"][0]["id"], d.pk
        )
        pay = self.do("payroll", amount=10, memo="Sensitive", cash="1010")
        self.do("evidence", id=pay.pk, filename="Sensitive.pdf", content="JVBERi0xLjQ=")
        self.client.force_login(auditor)
        url = f"/api/v1/companies/{self.c.pk}/workpapers/"
        self.assertEqual(self.client.get(url, dict(start=self.day, end=yesterday)).status_code, 400)
        response = self.client.get(url, dict(start=self.day, end=self.day))
        wb = load_workbook(BytesIO(b"".join(response.streaming_content)))
        self.assertEqual(dict(list(wb["Scope"].values))["Balanced"], "Yes")
        self.assertEqual(list(wb["Trial balance"].values)[1][2:], (150, 0, 0, 11.25, 138.75, 0))
        self.assertEqual(len(list(wb["Entries"].values)), 5)
        self.assertEqual(wb["Review history"]["G2"].data_type, "s")
        self.assertEqual(wb["Review history"]["G2"].value, "=1+1")
        for sheet in wb:
            self.assertNotIn("Sensitive", str(list(sheet.values)))
        wb.close()

    def test_desk_templates_and_reviewed_journal(self):
        from .review import desk

        lines = [dict(account="1010", debit=20), dict(account="3000", credit=20)]
        d = self.do("journal", memo="Capital", lines=lines)
        t = self.do("save_template", id=d.pk, name="Capital")["template"]
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.do("save_template", id=d.pk, name="capital")
        self.assertEqual(self.c.document_set.count(), 1)
        other = User.objects.create_user("checker")
        self.do("member", username=other.username, role="Accountant")
        with self.assertRaisesRegex(ValueError, "unavailable"):
            execute(other, self.c.pk, dict(action="archive_template", id=t, key=str(uuid4())))
        self.do("archive_template", id=t)
        self.do("journal_policy", review="yes")
        pending = self.do("journal", memo="Capital", lines=lines)["pending"]
        doc = execute(
            other,
            self.c.pk,
            dict(action="journal_review", decision="Approved", id=pending, key=str(uuid4())),
        )["doc"]
        owner = self.c.membership_set.get(user=self.user)
        self.assertNotIn("Verify", desk(owner, dict(id=doc))["choices"])
        self.reconcile()

    def test_desk_multi_tender_and_register_recount(self):
        self.do("account", code="1022", kind="Asset", name="Wallet", book="bank")
        self.do("open_shift", opening=25)
        data = dict(
            cash="1000",
            split_account="1010",
            split_amount=10,
            payment_ref="TRX1",
            lines=[dict(product=self.service, qty=1, price=50)],
        )
        for code, value in [
            ("1000", 1),
            ("1010", 5),
            ("3000", 2),
            ("1022", 0),
            ("1022", 40),
            ("1022", -1),
            ("1022", "1.001"),
        ]:
            with self.assertRaises(ValueError):
                self.do("pos", **data, extra_tenders=[dict(account=code, amount=value)])
        d = self.do("pos", **data, extra_tenders=[dict(account="1022", amount="20.25")])
        self.assertEqual([v["amount"] for v in d.data["tenders"]], [1975, 1000, 2025])
        self.assertEqual(self.balance("1022"), 2025)
        shift = self.c.shift_set.get()
        with self.assertRaisesRegex(ValueError, "Cash changed"):
            self.do("close_shift", counted="44.75", expected_shift=shift.id, expected_drawer=25)
        with self.assertRaisesRegex(ValueError, "Register changed"):
            self.do("close_shift", counted="44.75", expected_shift=shift.id + 1)
        self.do("close_shift", counted="44.75", expected_shift=shift.id, expected_drawer="44.75")
        shift.refresh_from_db()
        self.assertEqual(shift.expected, 4475)
        self.reconcile()

    def test_period_independent_signoff_stale_and_duplicates(self):
        from .periods import files, summary
        from .review import desk

        auditor = User.objects.create_user("period-auditor")
        self.do("member", username=auditor.username, role="Auditor")
        m = self.c.membership_set.get(user=auditor)
        docs = [
            self.do("expense", account="5300", cash="1000", amount="123.45", memo="Rent")
            for i in range(2)
        ]
        options = dict(start=self.day, end=self.day, size="1", materiality="120", seed="A")
        report = summary(m, options)
        self.assertEqual(report["counts"]["flag_Possible duplicate"], 2)
        self.assertEqual(report["lows"]["1000"][0], -24690)
        self.assertEqual(report["sample"], summary(m, options)["sample"])
        self.assertEqual(report["debit"], 24690)

        def decide(user, stage, opts=options):
            hist = files(m, opts)
            return execute(
                user,
                self.c.id,
                dict(
                    opts,
                    action="period_decision",
                    key=str(uuid4()),
                    revision=summary(m, opts)["revision"],
                    latest=hist[0]["id"] if hist else 0,
                    note="Reviewed",
                    stage=stage,
                ),
            )

        decide(self.user, "Prepare")
        with self.assertRaisesRegex(ValueError, "material"):
            decide(auditor, "Sign")
        for doc in docs:
            execute(
                auditor,
                self.c.id,
                dict(
                    action="voucher_review",
                    key=str(uuid4()),
                    id=doc.pk,
                    decision="Verify",
                    version=desk(m, dict(id=doc.pk))["version"],
                ),
            )
        self.assertFalse(files(m, options)[0]["current"])
        with self.assertRaisesRegex(ValueError, "changed"):
            decide(auditor, "Sign")
        decide(self.user, "Prepare")
        with self.assertRaisesRegex(ValueError, "independent"):
            decide(self.user, "Sign")
        with self.assertRaisesRegex(ValueError, "changed"):
            decide(auditor, "Sign", dict(options, seed="another"))
        result = decide(auditor, "Sign")
        self.assertEqual(files(m, options)[0]["id"], result["period_file"])
        self.assertIsNone(self.c.lock)
        with self.assertRaises(ValueError):
            decide(auditor, "Sign")
        self.reconcile()
        from django.core.management import CommandError

        self.c.periodfile_set.filter(pk=result["period_file"]).update(note="Altered")
        with self.assertRaisesRegex(CommandError, "period_file"):
            self.reconcile()

    def test_period_confirmations_and_cutoff(self):
        from .periods import confirmation, summary

        member = self.c.membership_set.get()
        earlier = str(localdate() - timedelta(days=1))
        data = dict(start=earlier, end=self.day, party=self.customer)
        d = self.do(
            "sale",
            day=earlier,
            party=self.customer,
            lines=[dict(product=self.service, qty=2, price=110)],
        )
        receipt = self.do("receipt", party=self.customer, lines=[dict(invoice=d.pk, amount=20)])
        r = confirmation(member, data)
        self.assertEqual(r["balance"], 20000)
        check = self.do("confirm_balance", **data, balance=20000, note="Requested")["confirmation"]
        with self.assertRaisesRegex(ValueError, "already open"):
            self.do("confirm_balance", **data, balance=20000, note="Again")
        self.do(
            "confirm_balance",
            **data,
            balance=20000,
            note="Letter",
            request=check,
            side="Dr",
            answer="200",
        )
        self.assertEqual(confirmation(member, data)["checks"][0]["answer"], 20000)
        self.reverse(receipt)
        with self.assertRaisesRegex(ValueError, "Balance changed"):
            self.do("confirm_balance", **data, balance=20000, note="Wrong balance")
        self.assertEqual(confirmation(member, data)["balance"], 22000)
        for day in [earlier, self.day]:
            self.assertFalse(
                any(v for k, v in summary(member, dict(start=earlier, end=day))["checks"])
            )
        self.reconcile()

    def test_period_two_stage_and_permissions(self):
        from .review import desk

        users = [User.objects.create_user(f"review{i}") for i in range(2)]
        for user in users:
            self.do("member", username=user.username, role="Accountant")
        self.do("journal_policy", review="yes", second_review=50)

        def submit(n):
            return self.do(
                "journal",
                memo="Capital",
                lines=[dict(account="1010", debit=n), dict(account="3000", credit=n)],
            )["pending"]

        def decide(user, pk):
            return execute(
                user,
                self.c.pk,
                dict(key=str(uuid4()), action="journal_review", id=pk, decision="Approved"),
            )

        small = submit(49)
        self.assertIn("doc", decide(users[0], small))
        big = submit(50)
        self.assertIn("pending", decide(users[0], big))
        self.assertEqual(self.balance("1010"), 4900)
        with self.assertRaisesRegex(ValueError, "Another reviewer"):
            decide(users[0], big)
        self.do("permissions", username=users[0].username, denied=["journal_review", "reversal"])
        with self.assertRaisesRegex(ValueError, "expired"):
            decide(users[1], big)
        with self.assertRaisesRegex(ValueError, "restricted"):
            decide(users[0], big)
        self.do("permissions", username=users[0].username, denied=[])
        d = decide(users[1], big)
        self.assertEqual(self.balance("1010"), 9900)
        self.do("member", username=users[0].username, role="Auditor")
        self.assertNotIn(
            "Verify", desk(self.c.membership_set.get(user=users[0]), dict(id=d["doc"]))["choices"]
        )
        self.reconcile()

    def test_period_register_transfers(self):
        self.do("open_shift", opening=100)
        shift = self.c.shift_set.get()

        def move(src, dest, n):
            return self.do(
                "funds",
                purpose="Transfer",
                cash=src,
                destination=dest,
                amount=n,
                drawer=shift.pk,
                memo="Safe",
            )

        drop = move("1000", "1010", 60)
        self.reverse(drop)
        move("1010", "1000", 12)
        move("1000", "1010", 20)
        self.do("close_shift", counted="92", expected_drawer=92)
        self.assertEqual(self.c.shift_set.get().expected, 9200)
        with self.assertRaises(ValueError):
            move("1000", "1010", 10)
        self.reconcile()

    def test_period_bs_attendance_and_overlap(self):
        from .payroll import salary_window

        self.do("employee", code="P", name="Team", department="Office", salary=1000)
        emp = self.c.employee_set.get()
        start, end = salary_window("2081-04", "BS")
        for day in (start, end):
            self.do("attendance", employee=emp.pk, status="Present", day=str(day), overtime=30)
        d = self.do(
            "payroll",
            employee=emp.pk,
            calendar="BS",
            period="2081-04",
            day=str(end),
            use_attendance="yes",
            hour_rate=50,
            amount=1050,
        )
        self.assertEqual(d.total, 105000)
        self.assertEqual(d.data["period_start"], str(start))
        with self.assertRaisesRegex(ValueError, "already paid"):
            self.do("payroll", employee=emp.pk, period=str(end)[:7], amount=1000)
        with self.assertRaisesRegex(ValueError, "already posted"):
            self.do("attendance", employee=emp.pk, day=str(start), status="Absent")
        with self.assertRaises(ValueError):
            salary_window("2081-13", "BS")
        self.reconcile()

    def test_period_accelerated_and_deferrals(self):
        asset = self.do(
            "asset",
            depreciation_method="Sum of digits",
            life=3,
            amount=700,
            residual=100,
            day="2023-01-01",
            memo="Press",
        )
        for i, want in enumerate([30000, 20000, 10000], 2):
            d = self.do("depreciation", asset=asset.id, day=f"2023-0{i}-01")
            self.assertEqual(d.total, want)
        self.do("account", name="Deferred revenue", code="2550", kind="Liability")
        schedule = dict(
            start=self.day,
            method="Deferred income",
            months=3,
            total=100,
            debit="2550",
            credit="4100",
            memo="Retainer",
        )
        with self.assertRaisesRegex(ValueError, "ledger classes"):
            self.do("schedule", **dict(schedule, debit="1000"))
        sid = self.do("schedule", **schedule)["id"]
        self.do("installment", id=sid, due=self.day)
        self.assertEqual(self.balance("4100"), -3333)
        self.reconcile()

    def test_period_console_recovery(self):
        from unittest.mock import patch

        import pyotp
        from django.core.management import CommandError, call_command

        from .management.commands import rotate_authenticator as console
        from .models import AuthFactor, Device
        from .security import vault

        self.user.set_password("Example-Password-324!")
        self.user.save()
        old = AuthFactor.objects.create(
            user=self.user, encrypted=vault().encrypt(pyotp.random_base32().encode()), counter=-1
        )
        device = Device.objects.create(user=self.user, identifier="test", agent="test")

        def rotate():
            call_command(
                "rotate_authenticator", self.user.username, reason="Ticket 42", verbosity=0
            )

        with (
            self.settings(DEMO=False),
            patch.object(console, "getpass", return_value="Example-Password-324!"),
        ):
            with (
                patch.object(console, "enroll", return_value="bad"),
                self.assertRaises(CommandError),
            ):
                rotate()
            self.assertTrue(AuthFactor.objects.filter(pk=old.pk).exists())
            with patch.object(console, "enroll", side_effect=lambda s: pyotp.TOTP(s).now()):
                rotate()
        self.assertNotEqual(AuthFactor.objects.get(user=self.user).pk, old.pk)
        device.refresh_from_db()
        self.assertTrue(device.revoked)
        self.assertIn("Ticket 42", self.c.event_set.latest("pk").message)

    def test_essential_department_and_paging(self):
        from .ledger_view import LIMIT
        from .models import Project

        limited = User.objects.create_user("department")
        self.do("member", username=limited.username, role="Department")
        self.client.force_login(limited)

        def read(action, **data):
            return self.client.post(
                "/api/",
                dict(action=action, cid=self.c.pk, start=self.day, end=self.day, **data),
                content_type="application/json",
            )

        self.assertEqual(read("ledger_page").status_code, 400)
        a, b = [
            Project.objects.create(company=self.c, name=name, budget=0)
            for name in ("Retail", "Private")
        ]
        outside = Project.objects.create(
            company=create_company(self.user, dict(name="Elsewhere")), name="Other", budget=0
        )

        def grant(ids):
            self.do(
                "permissions",
                username="department",
                department="Shop",
                requests_only="department",
                ledger_projects=ids,
            )

        for ids in [[], [outside.pk], [a.pk, a.pk]]:
            with self.assertRaises(ValueError):
                grant(ids)
        grant([a.pk])
        with self.assertRaisesRegex(ValueError, "authorized"):
            self.do("journal_policy", review="yes")
        for n in range(LIMIT + 1):
            self.do("expense", account="5300", memo="No narrative", amount=10, project=a.pk)
        self.do("expense", account="5300", memo="Restricted", amount=992, project=b.pk)
        self.do(
            "expense",
            account="5300",
            memo="Split",
            amount=33,
            project=a.pk,
            second_project=b.pk,
            second_percent=25,
        )
        self.do("expense", account="5300", memo="Unassigned", amount=999)
        state = read("state", view="full").json()
        self.assertNotIn("docs", state)
        self.assertEqual(state["ledgerDesk"]["projects"], ["Retail"])
        self.assertFalse(read("portfolio").json()["rows"])
        self.assertEqual(read("combined", branches=[self.c.pk]).status_code, 400)
        for action in (
            "period_summary",
            "audit",
            "compare_close",
            "review_desk",
            "history",
            "account_book",
            "import_schema",
        ):
            self.assertEqual(read(action).status_code, 400, action)
        for url in ("vouchers", "workpapers"):
            self.assertEqual(
                self.client.get(
                    f"/api/v1/companies/{self.c.pk}/{url}/", dict(start=self.day, end=self.day)
                ).status_code,
                404,
            )
        with self.assertRaisesRegex(ValueError, "limited"):
            execute(limited, self.c.pk, dict(action="journal", key=str(uuid4())))
        overview = read("ledger_page").json()
        self.assertEqual(len(overview["rows"]), 2)
        self.assertEqual(overview["rows"][-1]["debit"], (LIMIT + 1) * 1000)
        page = read("ledger_page", account="5300").json()
        self.assertEqual(len(page["rows"]), LIMIT)
        self.assertNotIn("narrative", str(page))
        self.do("expense", account="5300", memo="Later", amount=11, project=a.pk)
        args = dict(account="5300", after=page["more"], through=page["through"])
        last = read("ledger_page", **args).json()
        self.assertEqual(len(last["rows"]), 1)
        self.assertIsNone(last["more"])
        grant([a.pk, b.pk])
        self.assertEqual(
            read("ledger_page").json()["rows"][-1]["debit"], (LIMIT + 1) * 1000 + 103600
        )
        self.do("permissions", username="department", requests_only="yes")
        self.assertEqual(read("ledger_page", **args).status_code, 400)
        self.client.force_login(self.user)
        from unittest.mock import patch

        with patch("books.ledger_view.AUTO_AFTER", 10):
            self.assertIn("ledgerDesk", read("state", view="auto").json())
            self.assertIn("docs", read("state", view="full").json())

    def test_essential_external_close(self):
        from io import StringIO
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from django.core.management import CommandError, call_command

        from .validation import CONTROL_KEYS, compare

        self.do("employee", name="Staff", code="ST", department="Admin", salary=1000)
        self.do(
            "payroll",
            employee=self.c.employee_set.get().id,
            period=self.day[:7],
            amount=1000,
            tds=20,
            PF_employee=5,
            PF_employer=5,
            cash="1010",
        )
        self.do(
            "expense",
            memo="Rent",
            account="5300",
            cash="1010",
            amount=100,
            pricing="exclusive",
            reference="EXP-1",
            tds=10,
        )
        data = dict(
            start=self.day,
            end=self.day,
            trial="code,debit,credit\n5200,1050,\n5300,100,\n1300,13,\n2200,,30\n1010,,1033\nPAYPF,,100\n",
        )
        expected = dict(
            input_vat=13,
            tds_withheld=30,
            salary_gross=1000,
            salary_net=930,
            salary_tds=20,
            pf_employee=50,
            pf_employer=50,
        )
        data["controls"] = "metric,npr\n" + "".join(
            f"{k},{expected.get(k, 0)}\n" for k in CONTROL_KEYS
        )
        self.assertEqual(compare(self.c, data)["differences"], 0)
        with self.assertRaises(ValueError):
            compare(self.c, dict(data, controls="metric,npr\nsalary_net,930"))
        wrong = data["trial"].replace("1050", "1049").replace("5300,100", "5300,101")
        self.assertEqual(compare(self.c, dict(data, trial=wrong))["differences"], 2)
        with TemporaryDirectory() as directory:
            trial = Path(directory) / "trial.csv"
            tax = Path(directory) / "controls.csv"
            tax.write_text(data["controls"])
            trial.write_text(data["trial"])

            def run():
                call_command(
                    "compare_close",
                    str(self.c.pk),
                    self.day,
                    self.day,
                    str(trial),
                    str(tax),
                    stdout=StringIO(),
                )

            run()
            trial.write_text(wrong)
            with self.assertRaises(CommandError):
                run()
        self.reconcile()

    def test_essential_vendor_rehearsal(self):
        import json
        from io import StringIO
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from django.core.management import CommandError, call_command

        from .profiles import PROFILES

        with TemporaryDirectory() as directory:
            history = Path(directory) / "history.csv"
            trial = Path(directory) / "trial.csv"
            trial.write_text("code,debit,credit\n1010,10,\n3000,,10\n")

            def run(source, n=1):
                output = StringIO()
                call_command(
                    "rehearse_migration",
                    str(self.c.pk),
                    source,
                    str(history),
                    str(trial),
                    count=n,
                    stdout=output,
                )
                return json.loads(output.getvalue())

            for source, profile in PROFILES.items():
                history.write_text(
                    f"Voucher No,Date,Type,Total,VAT,Account,Debit,Credit,Memo,{profile['sku'][0]}\nJ1,{self.day},journal,10,0,1010,10,,Seed,\nJ1,{self.day},journal,10,0,3000,,10,Seed,\n"
                )
                self.assertEqual(run(source)["vouchers"], 1)
                self.assertFalse(self.c.document_set.exists())
                self.assertFalse(self.c.importrun_set.exists())
            with self.assertRaisesRegex(CommandError, "count"):
                run("Tigg", 2)
            trial.write_text("code,debit,credit\n1010,11,\n3000,,11\n")
            with self.assertRaisesRegex(CommandError, "Closing differences"):
                run("Tigg")
            self.assertFalse(self.c.document_set.exists())

    def test_essential_security_report(self):
        from io import StringIO

        from django.core.management import CommandError, call_command

        stream = StringIO()
        with self.assertRaises(CommandError):
            call_command("security_review", stdout=stream)
        self.assertIn("users_without_mfa", stream.getvalue())
        self.assertNotIn(self.user.username, stream.getvalue())
        call_command("security_review", report_only=True, stdout=StringIO())

    def test_period_full_fiscal_year(self):
        import nepali_datetime as bs

        from .finance import closing_preview
        from .periods import summary
        from .worksheets import boundaries

        start, end, _ = boundaries(2080)
        for n in range(12):
            day = str(bs.date(2080 + (n + 3) // 12, (n + 3) % 12 + 1, 1).to_datetime_date())
            bill = self.do(
                "sale",
                day=day,
                party=self.customer,
                lines=[dict(product=self.service, price=500, qty=1)],
            )
            self.do(
                "receipt", day=day, party=self.customer, lines=[dict(invoice=bill.pk, amount=500)]
            )
            self.do("expense", day=day, memo=f"Rent {n}", account="5300", amount=125)
        report = summary(self.c.membership_set.get(), dict(start=str(start), end=str(end)))
        self.assertFalse(any(v for k, v in report["checks"]))
        self.assertEqual(report["population"], 36)
        preview = closing_preview(self.c)
        self.assertEqual(preview["net"], 450000)
        self.do("fiscal_close", token_id=preview["token"], confirm=preview["day"])
        self.assertEqual(self.balance("3100"), -450000)
        from .insights import comparison, trends

        rows = {row["code"]: row for row in comparison(self.c, start, end, start, start)}
        self.assertEqual(rows["4000"]["current"], 600000)
        self.assertEqual(rows["3100"]["current"], 450000)
        self.assertEqual(rows[""]["current"], 0)
        self.assertEqual(rows[""]["prior"], 37500)
        self.assertEqual(sum(row[-1] for row in trends(self.c, start, end)), 450000)
        self.reconcile()

    def test_salary_changes_and_earned_leave(self):
        from datetime import date
        from unittest.mock import patch

        from .enterprise import leave, portal_state

        self.do("employee", code="A", department="Sales", name="Team", salary=10000)
        employee = self.c.employee_set.get().id
        args = dict(employee=employee, reason="Annual raise", salary=12000)
        self.do("revise_pay", **args, period="2024-03", pay_version=0)
        with self.assertRaisesRegex(ValueError, "version"):
            self.do("revise_pay", **args, period="2024-04", pay_version=0)
        for period, salary in [("2024-02", 10000), ("2024-04", 12000)]:
            self.do("attendance", employee=employee, day=period + "-01", status="Present")
            pay = dict(employee=employee, period=period, amount=salary, use_attendance="yes")
            with self.assertRaisesRegex(ValueError, "Pay terms changed"):
                self.do("payroll", **pay)
            doc = self.do("payroll", **pay, pay_version=1)
            self.assertEqual(doc.data["earnings"]["basic"], salary * 100)
        with self.assertRaisesRegex(ValueError, "already posted"):
            self.do("revise_pay", **{**args, "salary": 15000}, period="2024-04", pay_version=1)
        user = User.objects.create_user("worker")
        portal = dict(username=user.username, profile=f"employee-{employee}", monthly="yes")
        with patch("books.enterprise.localdate", return_value=date(2025, 3, 1)):
            self.do("portal", **portal, allowance=18)
            self.assertEqual(portal_state(user)[0]["leave"], 4)
            leave(user, dict(cid=self.c.pk, start="2025-03-02", end="2025-03-05", memo="Trip"))
            with self.assertRaisesRegex(ValueError, "available leave"):
                leave(user, dict(cid=self.c.pk, start="2025-12-01", end="2025-12-01", memo="Trip"))
            with self.assertRaisesRegex(ValueError, "entitlement"):
                self.do("portal", **portal, allowance=12)
        with patch("books.enterprise.localdate", return_value=date(2025, 4, 1)):
            self.assertEqual(portal_state(user)[0]["leave"], 2)
        self.reconcile()

    def test_manufacturing_shortage_preview(self):
        from .inventory import material_plan

        self.buy()
        output = self.do("product", name="Pack", sku="P", stock="yes", unit="box")["id"]
        recipe = self.do(
            "recipe", output=output, outputQty=1, lines=[dict(product=self.item, qty=2)]
        )["id"]
        m = self.c.membership_set.get()
        data = dict(day=self.day, warehouse="Main", recipe=recipe, outputQty=4, overhead=20)
        self.assertEqual(material_plan(m, data)["cost"], 34000)
        self.do(
            "reserve",
            party=self.customer,
            product=self.item,
            warehouse="Main",
            until=self.day,
            qty=3,
        )
        plan = material_plan(m, data)
        self.assertIsNone(plan["cost"])
        self.assertEqual(plan["rows"][0][3:7], [8000, 10000, 3000, 1000])
        self.assertEqual(self.c.document_set.count(), 1)
        m.access = {"requests_only": True}
        with self.assertRaisesRegex(ValueError, "access"):
            material_plan(m, data)

    def test_search_pages_and_access(self):
        from unittest.mock import patch

        from .checkpoint import scope
        from .ledger_view import ledger

        member = self.c.membership_set.get()
        args = dict(register=True, start=self.day, end=self.day)
        self.buy()
        bill = self.sale()
        pay = self.do("payroll", amount=500, memo="Secret")
        self.reverse(pay)
        self.assertEqual(ledger(member, dict(**args, query="Secret"))["rows"], [])
        self.assertEqual(
            ledger(member, dict(**args, query="CUSTOMER"))["rows"][0]["number"], bill.number
        )
        with patch("books.ledger_view.LIMIT", 1):
            first = ledger(member, args)
            self.sale()
            second = ledger(member, dict(**args, after=first["more"], through=first["through"]))
            self.assertEqual(second["rows"][0]["kind"], "purchase")
            self.assertIsNone(second["more"])
        self.client.force_login(self.user)
        payload = dict(action="insights", report="Monthly", cid=self.c.pk, **args)
        self.assertEqual(
            self.client.post("/api/", payload, content_type="application/json").status_code, 400
        )
        payload["scope"] = scope(member)
        self.assertEqual(
            self.client.post("/api/", payload, content_type="application/json").status_code, 200
        )
        member.access = {"requests_only": True}
        with self.assertRaises(ValueError):
            ledger(member, args)

    def test_locked_sales_commission_and_tds(self):
        day = str(localdate() - timedelta(days=1))
        self.do(
            "purchase",
            day=day,
            party=self.supplier,
            reference="B",
            lines=[dict(product=self.item, qty=5, price=20)],
        )
        sale = self.do(
            "sale", day=day, party=self.customer, lines=[dict(product=self.item, qty=4, price=100)]
        )
        accountant = User.objects.create_user("staff")
        self.do("member", username=accountant.username, role="Accountant")

        def as_staff(action, **kwargs):
            return execute(
                accountant, self.c.pk, dict(key=str(uuid4()), action=action, day=day, **kwargs)
            )

        as_staff("credit", against=sale.id, product=self.item, qty=1, memo="Return")
        args = dict(
            start=day,
            end=day,
            operator=self.user.username,
            rate="7.5",
            cash="1010",
            account="5900",
            tds_rate="10",
        )
        with self.assertRaisesRegex(ValueError, "locked sales"):
            self.do("commission", **args, amount="22.50")
        self.do("lock", day=day)
        with self.assertRaisesRegex(ValueError, "net sales"):
            self.do("commission", **args, amount=30)
        with self.assertRaisesRegex(ValueError, "owner"):
            as_staff("commission", **args, amount="22.50")
        doc = self.do("commission", **args, amount="22.50")
        self.assertEqual(
            (doc.data["commission"]["basis"], doc.total, doc.data["tds"]), (30000, 2250, 225)
        )
        self.assertEqual(self.balance("1010"), -2025)
        with self.assertRaisesRegex(ValueError, "overlapping"):
            self.do("commission", **args, amount="22.50")
        self.reverse(doc)
        self.do("commission", **args, amount="22.50")
        self.reconcile()

    def test_forecast_includes_term_loan(self):
        from .insights import forecast

        loan = self.do("loan", **self.loan_terms())
        weekly = forecast(self.c, {})["rows"]
        self.assertEqual(weekly[0][4], 102000)
        self.do(
            "loan_payment",
            loan=loan.pk,
            day="2024-01-31",
            installment=1,
            account="5900",
            cash="1010",
            memo="Paid",
        )
        self.assertEqual(forecast(self.c, {})["rows"][0][4], 67667)

    def test_multiple_shipments_and_rounding(self):
        reviewer = User.objects.create_user("reviewer")
        self.do("member", username=reviewer.username, role="Accountant")
        for party in (self.supplier, self.customer):
            order = self.do(
                "order", party=party, lines=[dict(product=self.item, qty=1, price="100.03")]
            )["id"]
            execute(
                reviewer,
                self.c.pk,
                dict(key=str(uuid4()), action="review", id=order, status="Approved"),
            )

            def move(q):
                return self.do("goods_note", id=order, memo="Physical", deliver={str(self.item): q})

            first = move("0.5")
            with self.assertRaisesRegex(ValueError, "remaining"):
                move("0.501")
            second = move("0.5")
            with self.assertRaisesRegex(ValueError, "most recent"):
                self.reverse(first)

            def invoice(note):
                return self.do(
                    "match_note",
                    id=order,
                    note=note.pk,
                    bill_total=note.data["gross"] / 100,
                    bill_vat=note.data["expected_tax"] / 100,
                    reference=f"B{note.pk}",
                )

            with self.assertRaisesRegex(ValueError, "goods note"):
                invoice(second)
            a = invoice(first)
            b = invoice(second)
            self.assertEqual(a.total + b.total, 11303)
            self.assertEqual(a.tax + b.tax, 1300)
            self.assertFalse(a.moves.exists() or b.moves.exists())
            self.reverse(b)
            with self.assertRaisesRegex(ValueError, "remaining"):
                move("0.1")
            self.reverse(second)
            invoice(move("0.5"))
            self.assertEqual(self.c.order_set.get(pk=order).status, "Fulfilled")
            self.reconcile()

    def test_financial_schedules_and_collection_assumptions(self):
        from .insights import insights

        m = self.c.membership_set.get()
        yesterday = str(localdate() - timedelta(days=1))
        self.buy()
        sale = self.sale(2)
        receipt = self.do("receipt", party=self.customer, lines=[dict(invoice=sale.id, amount=26)])

        def report(name, **args):
            return insights(
                m,
                dict(
                    report=name,
                    start=self.day,
                    end=self.day,
                    prior=yesterday,
                    through=yesterday,
                    **args,
                ),
            )

        report_id = self.do("save_layout", name="Cash", sections="Cash and bank = 1000, 1010")[
            "layout"
        ]
        with self.assertRaisesRegex(ValueError, "only once"):
            self.do("save_layout", name="Other", sections="Cash = 1000, 1000")
        with self.assertRaisesRegex(ValueError, "one ledger type"):
            self.do("save_layout", name="Other", sections="Cash = 1000, 4000")
        rows = report("Statements")
        self.assertEqual(rows["layouts"][0]["id"], report_id)
        balances = {r["code"]: r["current"] for r in rows["rows"]}
        self.assertEqual((balances[""], balances["1100"], balances["2000"]), (12000, 20000, 45200))
        with self.assertRaisesRegex(ValueError, "100%"):
            report("Forecast", collect=101)
        weekly = report("Forecast", collect=75, reserve=25)
        self.assertEqual(weekly["opening"], 2600)
        self.assertEqual(weekly["rows"][-1][-2:], [-27600, -30100])
        self.reverse(receipt)
        self.assertEqual(report("Forecast")["rows"][-1][-2], -22600)
        self.reverse(sale)
        self.assertEqual(report("Forecast")["rows"][-1][-2], -45200)
        self.do("delete_layout", layout=report_id)
        self.assertFalse(report("Statements")["layouts"])
        m.access = {"requests_only": True}
        with self.assertRaisesRegex(ValueError, "access"):
            report("Forecast")

    def test_workpaper_permissions_version_and_export(self):
        from openpyxl import load_workbook

        from .insights import insights, unresolved
        from .reports import snapshot
        from .review import workbook

        reviewer = User.objects.create_user("auditor")
        self.do("member", username=reviewer.username, role="Auditor")
        self.buy()
        sale = self.sale()
        scope = dict(start=self.day, end=self.day)

        def post(user, kind, **fields):
            return execute(
                user,
                self.c.pk,
                dict(action="workpaper", key=str(uuid4()), **scope, kind=kind, **fields),
            )["workpaper"]

        t = post(reviewer, "Finding", due=self.day, note="=Review", number=sale.number)
        args = dict(root=t, version=t, note="See bill")
        with self.assertRaisesRegex(ValueError, "permissions"):
            post(reviewer, "Response", **args)
        self.c.preferences["resolve_before_close"] = True
        with self.assertRaisesRegex(ValueError, "audit tasks"):
            snapshot(self.c, localdate())
        with self.assertRaisesRegex(ValueError, "reviewable"):
            post(self.user, "Response", number="Missing", **args)
        response = post(self.user, "Response", number=sale.number, **args)
        with self.assertRaisesRegex(ValueError, "permissions"):
            post(self.user, "Response", **args)
        with self.assertRaisesRegex(ValueError, "permissions"):
            post(reviewer, "Resolved", **args)
        args.update(version=response)
        with self.assertRaisesRegex(ValueError, "permissions"):
            post(self.user, "Resolved", **args)
        args.update(version=post(reviewer, "Reopened", **args))
        args.update(version=post(self.user, "Response", **args))
        m = self.c.membership_set.get(user=reviewer)
        self.assertEqual(
            insights(m, dict(**scope, report="Workpapers", open=True))["rows"][0]["actions"],
            ["Resolved", "Reopened"],
        )
        post(reviewer, "Resolved", **args)
        self.assertFalse(unresolved(self.c, localdate()).exists())
        post(reviewer, "Note", code="1100", note="Due")
        post(self.user, "Relationship", party=self.customer, note="Director")
        f = workbook(m, localdate(), localdate())
        wb = load_workbook(f)
        self.assertEqual(wb["Workpapers"]["J2"].data_type, "s")
        self.assertEqual(list(wb["Related parties"].values)[1][2:], (0, 113, 0, 113))
        wb.close()
        f.close()
        self.reverse(sale)
        self.assertEqual(
            insights(m, dict(**scope, report="Related parties"))["rows"][0][2:],
            [0, 11300, 11300, 0],
        )
        self.reconcile()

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

    def edit_item(self, **kw):
        data = dict(
            product=self.item,
            revision=1,
            name="Blue paper",
            sku="n2",
            price="115.25",
            stock="yes",
            taxable="zero",
            unit="pcs",
            tracking="none",
            reorder=4,
            costing="average",
            units="Box=12",
            variant="Blue",
            minimum=0,
            mrp=0,
            buy=0,
            free=0,
        )
        return self.do("edit_product", **{**data, **kw})

    def test_item_history(self):
        self.buy()
        old = self.sale(2)
        original = old.data.copy()
        key = str(uuid4())
        result = self.edit_item(key=key)
        self.assertEqual(self.edit_item(key=key), result)
        self.assertEqual(result["changes"]["price"], [10000, 11525])
        product = self.c.product_set.get(pk=self.item)
        self.assertEqual((product.revision, product.sku, product.units), (2, "N2", {"Box": 12}))
        self.assertEqual(stock(product, localdate()), (8000, 32000))
        old.refresh_from_db()
        self.assertEqual(old.data, original)
        self.assertEqual(self.sale().tax, 0)
        credit = self.do("credit", against=old.pk, product=self.item, qty=1, memo="Returned")
        self.assertEqual(credit.tax, 1300)
        with self.assertRaisesRegex(ValueError, "Reload"):
            self.edit_item(price=5)
        with self.assertRaisesRegex(ValueError, "fixed"):
            self.edit_item(revision=2, unit="new")
        self.reconcile()

    def test_item_guards(self):
        with self.assertRaisesRegex(ValueError, "already in use"):
            self.edit_item(sku="s1")
        with self.assertRaisesRegex(ValueError, "Tracking"):
            self.edit_item(stock="no", tracking="serial")
        with self.assertRaisesRegex(ValueError, "valid positive"):
            self.edit_item(price=-1)
        other = create_company(self.user, {"name": "Other"})
        with self.assertRaisesRegex(ValueError, "unavailable"):
            execute(
                self.user,
                other.pk,
                dict(action="edit_product", key=str(uuid4()), product=self.item),
            )
        self.edit_item(unit="sheet", costing="fifo")
        self.do("product_policy", product=self.item, costing="fifo", revision=2)
        with self.assertRaisesRegex(ValueError, "Reload"):
            self.edit_item(revision=2)
        with self.assertRaisesRegex(ValueError, "Reload"):
            self.do("product_policy", product=self.item, revision=2)
        self.do("order", party=self.supplier, lines=[dict(product=self.item, qty=2, price=20)])
        with self.assertRaisesRegex(ValueError, "open orders"):
            self.edit_item(revision=3, unit="sheet", costing="fifo", taxable="yes")
        self.do("sale", party=self.customer, lines=[dict(product=self.service, qty=1, price=12)])
        with self.assertRaisesRegex(ValueError, "invoicing"):
            self.edit_item(product=self.service, unit="hr", sku="S1")

    def test_item_permissions(self):
        user = User.objects.create_user("staff")
        self.do("member", username="staff", role="Accountant")
        count = self.do("count", product=self.item, qty=1, price=10, memo="Count")
        for action in ("count", "edit_product", "reversal"):
            with self.assertRaisesRegex(ValueError, "owner"):
                execute(
                    user,
                    self.c.pk,
                    dict(
                        key=str(uuid4()),
                        action=action,
                        product=self.item,
                        original=count.pk,
                        day=self.day,
                        memo="Adjust",
                        qty=2,
                        price=5,
                    ),
                )
        self.assertEqual(self.balance("1200"), 1000)

    def test_tracked_counts(self):
        self.edit_item(tracking="serial")
        data = dict(product=self.item, price=100, memo="Count")
        opening = self.do("count", **data, qty=2, lot="A,B", opening="yes", expected_qty=0)
        self.assertEqual(opening.moves.count(), 2)
        with self.assertRaisesRegex(ValueError, "recount"):
            self.do("count", **data, qty=3, lot="C", expected_qty=0)
        with self.assertRaisesRegex(ValueError, "Serial"):
            self.do("count", **data, qty=3, lot="A")
        with self.assertRaisesRegex(ValueError, "Unknown batch"):
            self.do("count", **data, qty=1, lot="C")
        decrease = self.do("count", **data, qty=1, lot="A", expected_qty=2000)
        self.assertEqual(self.balance("5800"), 10000)
        self.reverse(decrease)
        self.assertEqual(self.balance("1200"), 20000)
        self.reconcile()

    def test_batch_counts(self):
        self.edit_item(tracking="batch")
        data = dict(product=self.item, memo="Count")
        with self.assertRaisesRegex(ValueError, "unit cost"):
            self.do("count", **data, qty=4, price=0, lot="A")
        self.do("count", **data, qty=4, price=10, lot="A:1.5,B:2.5")
        with self.assertRaisesRegex(ValueError, "Insufficient"):
            self.do("count", **data, qty=2, lot="A")
        self.do("count", **data, qty=2, lot="B")
        self.assertEqual(self.balance("1200"), 2000)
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

    def test_group_matches_and_lock(self):
        from django.core.management import CommandError

        docs = [self.do("expense", account="5300", memo="Rent", amount=v) for v in (100, 200)]
        entries = [d.entries.get(account__code="1010").pk for d in docs]
        self.do("statement", csv=f"date,reference,amount\n{self.day},A,-250\n{self.day},B,-50")
        ids = list(self.c.statement_set.values_list("pk", flat=True))
        with self.assertRaises(ValueError):
            self.do("group_match", entries=entries[:1], statements=ids)
        with self.assertRaises(ValueError):
            self.do("group_match", entries=entries, statements=ids + ids)
        result = self.do("group_match", entries=entries, statements=ids)
        self.reconcile()
        with self.assertRaises(ValueError):
            self.do("clear", id=entries[0])
        with self.assertRaises(ValueError):
            self.do("unmatch", id=ids[0])
        with self.assertRaises(ValueError):
            self.reverse(docs[1])
        self.do("unmatch", id=ids[1], group=result["group"])
        self.assertFalse(Entry.objects.filter(cleared__isnull=False).exists())
        group = self.do("group_match", entries=entries, statements=ids)["group"]
        self.do("lock")
        with self.assertRaises(ValueError):
            self.do("unmatch", id=ids[0], group=group)
        self.c.statement_set.filter(pk=ids[0]).update(amount=-100)
        with self.assertRaises(CommandError):
            self.reconcile()

    def test_statement_split_columns(self):
        header = "date,reference,debit,credit\n"
        lines = f"{self.day},OUT,2.50,\n{self.day},IN,0,25"
        for bad in ["1,2", "0,0", "-1,", "1"]:
            with self.assertRaises(ValueError):
                self.do("statement", csv=header + lines + f"\n{self.day},BAD,{bad}")
            self.assertFalse(self.c.statement_set.exists())
        self.do("statement", csv=header + lines)
        self.assertEqual(
            dict(self.c.statement_set.values_list("reference", "amount")), {"OUT": -250, "IN": 2500}
        )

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
        initial = api("state").json()
        self.assertIn("loan", initial["draftKinds"])
        self.assertNotIn("group_match", initial["draftKinds"])
        self.assertNotIn("loan_payment", initial["draftKinds"])
        scope = initial["scope"]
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
        from .periods import currency_activity

        self.assertEqual(
            currency_activity(self.c, localdate(), localdate()),
            [["USD", "sale", 0, 264030, 264030, 0, 970]],
        )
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
