import base64
from datetime import timedelta
from io import BytesIO, StringIO
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.utils.timezone import localdate

from .cutover import preview
from .engine import create_company, execute, remaining, stock
from .import_files import inspect_file
from .models import Entry, Membership, Movement


@override_settings(DEMO=False)
class MigrationTests(TestCase):
    def test_excel_conversion(self):
        from openpyxl import Workbook

        def convert():
            output = BytesIO()
            book.save(output)
            return self.api(
                "import_columns",
                sheet="bills",
                format="xlsx",
                encoded=base64.b64encode(output.getvalue()).decode(),
            )

        book = Workbook()
        sheet = book.active
        sheet.append(["party", "reference", "due", "amount"])
        sheet.append(["Asia", "001", localdate(), 30.25])
        self.assertEqual(convert().json()["sample"], ["Asia", "001", str(localdate()), "30.25"])
        sheet["D2"] = "=10+1"
        self.assertEqual(convert().status_code, 400)
        sheet["D2"] = 10
        sheet.row_dimensions[2].hidden = True
        self.assertEqual(convert().status_code, 400)
        sheet.row_dimensions[2].hidden = False
        book.create_sheet()
        self.assertEqual(convert().status_code, 400)

    def test_tally_contact_subset(self):
        def read(xml):
            return self.api(
                "import_columns",
                sheet="contacts",
                format="xml",
                encoded=base64.b64encode(xml.encode("utf-16")).decode(),
            )

        content = """<ENVELOPE><TALLYMESSAGE>
            <LEDGER NAME="City &amp; Co"><PARENT>Sundry Debtors</PARENT>
            <ADDRESS.LIST><ADDRESS>City</ADDRESS><ADDRESS>Nepal</ADDRESS></ADDRESS.LIST>
            <OPENINGBALANCE>-1000</OPENINGBALANCE></LEDGER>
            <LEDGER NAME="Store"><PARENT>Sundry Creditors</PARENT></LEDGER>
            <LEDGER NAME="Main Bank"><PARENT>Bank Accounts</PARENT></LEDGER>
            </TALLYMESSAGE></ENVELOPE>"""
        result = read(content).json()
        self.assertIn("Skipped 1", result["warning"])
        self.assertNotIn("1000", result["text"])
        self.payload["files"] = dict(contacts=dict(text=result["text"]))
        execute(self.owner, self.c.pk, self.request())
        self.assertEqual(self.c.party_set.get(kind="customer").address, "City, Nepal")
        self.assertEqual(self.c.party_set.get(kind="supplier").name, "Store")
        self.assertEqual(read("<!DOCTYPE ENVELOPE>" + content).status_code, 400)
        self.assertEqual(
            read(content.replace("<TALLYMESSAGE>", "<TALLYMESSAGE><VOUCHER/>")).status_code, 400
        )

    def setUp(self):
        self.owner = User.objects.create_user("owner")
        self.c = create_company(self.owner, {"name": "Pokhara Books"})
        self.m = self.c.membership_set.get()
        self.day = str(localdate() - timedelta(days=65))
        self.payload = dict(
            day=self.day,
            source="TallyPrime",
            cid=self.c.pk,
            files={
                k: {"text": v}
                for k, v in {
                    "accounts": "code,name,kind,book\n1020,Deposit account,asset,bank",
                    "contacts": '\ufeffParty Name,Type,PAN No,Address\n"Bazaar, Ltd",Sundry Debtors,012345678,Kathmandu\nसंस्था,Supplier,,',
                    "items": "Item Code\tItem Name\tUnit\tprice\tstock\ttaxable\np1\tPaper\tkg\t30\tyes\tzero",
                    "warehouses": "name\nShop",
                    "bills": f'party,Invoice No,Due Date,Outstanding\n"Bazaar, Ltd",C-7,{self.day},100.01\nसंस्था,P-5,{self.day},40',
                    "advances": 'party,reference,amount\n"Bazaar, Ltd",A1,1\nसंस्था,A2,2',
                    "stock": "sku,warehouse,qty,value\nP1,Shop,3.333,10.01",
                    "assets": "reference,name,acquired,cost,accumulated,residual,months\nFA1,Printer,2020-01-01,200,80,20,2",
                    "balances": (
                        "Account Code,Dr,Cr\n1020,100,\n1100,100.01,\n1200,10.01,\n1400,2,\n"
                        "1500,200,\n1510,,80\n2000,,40\n2400,,1\n1300,8,\n2100,,13\n1310,1,\n2200,,2\n3000,,285.02"
                    ),
                }.items()
            },
        )
        self.client.force_login(self.owner)

    def api(self, action, **fields):
        return self.client.post(
            "/api/", dict(self.payload, action=action, **fields), content_type="application/json"
        )

    def request(self):
        return dict(
            self.payload,
            action="import_commit",
            key=str(uuid4()),
            ticket=preview(self.m, self.payload)["ticket"],
        )

    def post(self, action, **fields):
        return execute(
            self.owner,
            self.c.pk,
            dict(action=action, key=str(uuid4()), day=str(localdate()), **fields),
        )

    def test_complete_cutover_and_followup(self):
        result = self.api("import_preview").json()
        self.assertEqual(result["total"], 42102)
        self.assertFalse(self.c.party_set.exists())
        self.assertFalse(self.c.document_set.exists())
        data = self.request()
        response = execute(self.owner, self.c.pk, data)
        self.assertEqual(response["migration"]["vouchers"], 7)
        self.assertEqual(execute(self.owner, self.c.pk, data), response)
        self.assertEqual(self.api("state").json()["imports"][0], response["migration"])
        with self.assertRaisesRegex(ValueError, "already in use"):
            execute(self.owner, self.c.pk, dict(data, key=str(uuid4())))
        self.assertEqual(self.c.document_set.count(), 7)
        item = self.c.product_set.get()
        self.assertEqual(stock(item, localdate(), "Shop"), (3333, 1001))
        self.assertTrue(item.zero_rated)
        bill = self.c.document_set.get(kind="sale")
        self.assertEqual(bill.party.pan, "012345678")
        advance = self.c.document_set.get(kind="advance", party=bill.party)
        self.post("apply", advance=advance.pk, invoice=bill.pk, amount="1")
        self.assertEqual(remaining(bill), 9901)
        self.post("receipt", party=bill.party_id, lines=[dict(invoice=bill.id, amount="99.01")])
        self.post("tax_payment", purpose="VAT", amount="5", offset="8", memo="Paid")
        asset = self.c.document_set.get(kind="asset")
        self.post("depreciation", asset=asset.pk)
        self.assertEqual(self.c.document_set.get(kind="depreciation").total, 5000)
        self.post("disposal", asset=asset.pk, amount=75)
        self.assertEqual(self.c.document_set.get(kind="disposal").data["gain"], 500)
        self.assertEqual(self.c.document_set.get(kind="receipt").number, "REC-00001")
        call_command("verify_books", stdout=StringIO())
        self.post("lock")

    def test_owner_access_and_approval(self):
        reviewer = User.objects.create_user("reviewer")
        member = Membership.objects.create(company=self.c, user=reviewer, role="Viewer")
        self.client.force_login(reviewer)
        self.assertEqual(self.api("import_preview").status_code, 400)
        member.role = "Accountant"
        member.save()
        self.c.review_journals = True
        self.c.save()
        self.m.company = self.c
        data = self.request()
        response = self.api("import_preview").json()
        self.assertTrue(response["review"])
        self.assertIsNone(response["ticket"])
        with self.assertRaises(ValueError):
            execute(self.owner, self.c.pk, data)
        with self.assertRaises(ValueError):
            execute(reviewer, self.c.pk, data)
        with self.assertRaises(ValueError):
            execute(self.owner, self.c.pk, dict(data, approval=data["ticket"]))
        approved = self.api("import_approve", reviewed=response["digest"]).json()
        data["approval"] = approved["ticket"]
        receipt = execute(self.owner, self.c.pk, data)["migration"]
        self.assertEqual(receipt["reviewer"], "reviewer")
        with self.assertRaisesRegex(ValueError, "owner"):
            execute(
                reviewer,
                self.c.pk,
                dict(
                    action="reversal",
                    original=self.c.document_set.get(kind="sale").pk,
                    key=str(uuid4()),
                    day=self.day,
                    memo="Reverse",
                ),
            )

    def test_import_rollback(self):
        data = self.request()
        with patch.object(Movement.objects, "bulk_create", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                execute(self.owner, self.c.pk, data)
        self.assertFalse(self.c.party_set.exists())
        self.assertFalse(self.c.document_set.exists())
        self.assertFalse(self.c.event_set.filter(key=data["key"]).exists())
        self.assertFalse(Entry.objects.exists())
        execute(self.owner, self.c.pk, data)

    def test_stale_or_invalid_review(self):
        payload = self.request()
        with patch("django.core.signing.time.time", return_value=9999999999):
            with self.assertRaisesRegex(ValueError, "expire"):
                execute(self.owner, self.c.pk, payload)
        with self.assertRaisesRegex(ValueError, "changed"):
            execute(self.owner, self.c.pk, dict(payload, source="Other"))
        other = create_company(self.owner, {"name": "Other"})
        with self.assertRaisesRegex(ValueError, "changed"):
            execute(self.owner, other.pk, payload)
        self.post("funds", purpose="Capital", amount=100, memo="Start")
        with self.assertRaisesRegex(ValueError, "no vouchers"):
            execute(self.owner, self.c.pk, payload)

    def test_invalid_inputs(self):
        for name, text, error in [
            ("items", "sku,name,unit,price,stock,taxable\nX,X,X,1,maybe,yes", "line 2"),
            ("contacts", "name,kind\nABC,customer\nabc,supplier", "line 3"),
            ("contacts", "name,kind\n=SUM(),customer", "formulas"),
            ("accounts", "code,name,kind\n1100,New,Asset", "already in use"),
            ("stock", "sku,warehouse,qty,value\nP1,Shop,2.004,10", "1200"),
            ("stock", "sku,warehouse,qty,value\nP1,Shop,0.0001,10", "decimal"),
            ("balances", "code,debit,credit\n1010,100,\n3000,,90", "10.00"),
            ("balances", "code,debit,credit\n4000,10,\n3000,,10", "balance sheet"),
            (
                "assets",
                "reference,name,acquired,cost,accumulated,residual,months\nA,Van,2020-01-01,200,190,20,3",
                "residual",
            ),
        ]:
            with self.subTest(name=name):
                files = dict(self.payload["files"], **{name: {"text": text}})
                response = self.api("import_preview", files=files)
                self.assertEqual(response.status_code, 400)
                self.assertIn(error, response.json()["error"])
        self.assertFalse(self.c.party_set.exists())

    def test_multiple_source_ledgers(self):
        self.payload["files"] = {
            "balances": {
                "text": "Ledger Name,Dr,Cr\nPetty,40,\nTill,60,\nCapital,,100",
                "ledgers": {"Petty": "1000", "Till": "1000", "Capital": "3000"},
            }
        }
        self.assertEqual(self.api("import_ledgers").json()["ledgers"], ["Petty", "Till", "Capital"])
        self.assertEqual(self.api("import_preview").json()["total"], 10000)
        execute(self.owner, self.c.pk, self.request())
        self.assertEqual(Entry.objects.get(account__code="1000").amount, 10000)

    def test_custom_columns_and_master_only(self):
        text = 'Custom;Class;Unused\n"ACME; Corp";Customer;extra'
        info = inspect_file(dict(sheet="contacts", text=text))
        self.assertEqual(info["mapping"], {"kind": "Class"})
        files = dict(contacts=dict(text=text, mapping=dict(name="Custom", kind="Class")))
        self.assertEqual(self.api("import_preview", files=files).status_code, 400)
        files["contacts"]["ignore"] = ["Unused"]
        self.payload["files"] = files
        self.post("funds", purpose="Capital", amount=100, memo="Start")
        data = self.request()
        self.assertEqual(execute(self.owner, self.c.pk, data)["migration"]["vouchers"], 0)
        self.assertEqual(self.c.party_set.get().name, "ACME; Corp")
        with self.assertRaises(ValueError):
            inspect_file(dict(sheet="contacts", text="name,Name\nA,B"))
        with self.assertRaises(ValueError):
            inspect_file(dict(sheet="contacts", text="n\x00ame,kind\nA,B"))
