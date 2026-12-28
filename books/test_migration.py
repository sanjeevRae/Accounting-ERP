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

    def test_tracked_opening_round_trip(self):
        files = self.payload["files"]
        files["items"]["text"] = (
            "sku,name,unit,price,stock,taxable,tracking\nP1,Paper,kg,30,yes,zero,batch\nP2,Pen,pc,5,yes,yes,serial"
        )
        header = "sku,warehouse,qty,value,lot,manufactured,expiry\n"
        files["stock"]["text"] = (
            header
            + f"P1,Shop,1.333,4,A,{self.day},\nP1,Main,1,3,A,{self.day},\nP2,Shop,1,3.01,S1,,"
        )
        request = self.request()
        self.assertFalse(self.c.lot_set.exists())
        receipt = execute(self.owner, self.c.pk, request)["migration"]
        self.assertEqual(self.c.lot_set.count(), 2)
        call_command("verify_books", stdout=StringIO())
        self.post("opening_undo", digest=receipt["digest"], memo="Correction")
        call_command("verify_books", stdout=StringIO())
        for k in ["accounts", "warehouses", "contacts", "items"]:
            del files[k]
        execute(self.owner, self.c.pk, self.request())
        self.assertEqual(self.c.lot_set.count(), 2)
        pen = self.c.product_set.get(sku="P2")
        self.post("pos", warehouse="Shop", lines=[dict(product=pen.pk, qty=1, price=5, lot="S1")])
        call_command("verify_books", stdout=StringIO())

    def test_invalid_tracked_openings(self):
        files = self.payload["files"]
        files["items"]["text"] = (
            "sku,name,unit,price,stock,taxable,tracking\nP1,Pen,pc,30,yes,zero,serial"
        )
        for rows, message in [
            ("P1,Main,1,10.01,,", "one batch"),
            ("P1,Main,2,10.01,X,", "one unit"),
            ("P1,Main,1,5,X,\nP1,Shop,1,5.01,x,", "Duplicate"),
            ("P1,Main,1,10.01,X,2001-01-01", "expired"),
        ]:
            files["stock"]["text"] = "sku,warehouse,qty,value,serial,expiry\n" + rows
            with self.assertRaisesRegex(ValueError, message):
                self.request()
        self.assertFalse(self.c.lot_set.exists())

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

    def queue(self, text, **kwargs):
        data = dict(mode="history", text=text, key=str(uuid4()), **kwargs)
        result = self.api("import_save", **data)
        self.assertEqual(result.status_code, 200, result.content)
        return result.json()["id"]

    def job(self, pk):
        return self.api("import_status", id=pk).json()

    def journal_file(self, n):
        return "Voucher No,Date,Voucher Type,Total,VAT,Ledger Code,Dr,Cr,Narration\n" + "".join(
            f"J{i},{self.day},Journal,10,0,1000,10,,Capital\nJ{i},{self.day},Journal,10,0,3000,,10,Capital\n"
            for i in range(n)
        )

    def test_compare_rollback_and_correct_opening(self):
        req = self.request()
        receipt = execute(self.owner, self.c.pk, req)["migration"]
        digest = receipt["digest"]
        report = self.api("opening_report", digest=digest).json()
        self.assertTrue(report["eligible"])
        self.assertTrue(all(r[1] == r[2] == r[3] for r in report["rows"]))
        reviewer = User.objects.create_user("reviewer")
        Membership.objects.create(user=reviewer, company=self.c, role="Accountant")
        with self.assertRaises(ValueError):
            execute(
                reviewer,
                self.c.pk,
                dict(action="opening_undo", key=str(uuid4()), digest=digest, memo="Error"),
            )
        result = self.post("opening_undo", digest=digest, memo="Rehearsal")
        self.assertEqual(result["count"], 7)
        self.assertEqual(self.c.party_set.count(), 2)
        self.assertFalse(
            any(r[3] for r in self.api("opening_report", digest=digest).json()["rows"])
        )
        with self.assertRaises(ValueError):
            self.post("opening_undo", digest=digest, memo="Again")
        call_command("verify_books", stdout=StringIO())
        for k in ["accounts", "warehouses", "contacts", "items"]:
            del self.payload["files"][k]
        receipt2 = execute(self.owner, self.c.pk, self.request())["migration"]
        self.assertNotEqual(receipt2["digest"], digest)
        self.assertEqual(self.c.document_set.count(), 21)
        call_command("verify_books", stdout=StringIO())
        self.post("expense", account="5300", memo="Rent", amount=1)
        with self.assertRaisesRegex(ValueError, "untouched"):
            self.post("opening_undo", digest=receipt2["digest"], memo="Too late")

    def test_profiles_and_automatic_ledgers(self):
        for source, names in [
            ("BUSY", "Account name,Acc group"),
            ("Marg ERP 9", "Ledger,Ledger group"),
            ("Swastik", "Ledger description,Ledger group"),
            ("Tigg", "Contact name,Contact type"),
            ("Tally ERP 9", "Name of ledger,Parent"),
        ]:
            data = self.api(
                "import_columns", sheet="contacts", source=source, text=names + "\nTest,Debtor"
            ).json()
            self.assertEqual(data["mapping"], dict(zip(("name", "kind"), names.split(","))))
        res = self.api(
            "import_ledgers",
            files=dict(
                balances=dict(text="Ledger Name,Dr,Cr\nSundry Debtors,30,\nBank,5,\nUnknown,,35")
            ),
        ).json()
        self.assertEqual(
            res["suggestions"], {"Sundry Debtors": "1100", "Bank": "1010", "Unknown": ""}
        )

    def test_opening_checkpoint(self):
        result = self.api(
            "import_save", key=str(uuid4()), mode="draft", payload=self.payload
        ).json()
        pk = result["id"]
        self.assertNotIn(b"Bazaar", bytes(self.c.importrun_set.get().encrypted))
        self.assertEqual(self.api("import_restore", id=pk).json()["payload"], self.payload)
        reviewer = User.objects.create_user("different")
        Membership.objects.create(user=reviewer, company=self.c, role="Accountant")
        self.client.force_login(reviewer)
        self.assertEqual(self.api("import_restore", id=pk).status_code, 400)
        self.client.force_login(self.owner)
        self.api("import_discard", id=pk)
        self.assertFalse(self.c.importrun_set.get().encrypted)

    def test_queued_history_checkpoints(self):
        from .import_jobs import step

        pk = self.queue(self.journal_file(51), closing="code,debit,credit\n1000,510,\n3000,,510")
        step(pk)
        job = self.job(pk)
        self.assertEqual(job["state"], "review", job.get("error"))
        self.assertFalse(self.c.document_set.exists())
        self.assertTrue(job["report"]["matches"])
        rev = job["report"]["revision"]
        self.assertEqual(self.api("import_start", id=pk, revision=rev).status_code, 200)
        step(pk)
        self.assertEqual(self.job(pk)["done"], 1)
        self.assertEqual(self.c.document_set.count(), 50)
        self.api("import_pause", id=pk)
        step(pk)
        self.assertEqual(self.job(pk)["state"], "paused")
        self.api("import_start", id=pk, revision=rev)
        call_command("process_imports")
        step(pk)
        self.assertEqual(self.job(pk)["state"], "complete")
        self.assertFalse(self.c.importrun_set.get(pk=pk).encrypted)
        self.assertEqual(self.c.sourcevoucher_set.count(), 51)
        call_command("verify_books", stdout=StringIO())

    def test_block_mismatch_and_failed_preview(self):
        from .import_jobs import step

        pk = self.queue(self.journal_file(1), closing="code,debit,credit\n1000,9,\n3000,,9")
        step(pk)
        job = self.job(pk)
        self.assertEqual(job["state"], "mismatch", job.get("error"))
        self.assertEqual(
            self.api("import_start", id=pk, revision=job["report"]["revision"]).status_code, 400
        )
        pk = self.queue(
            self.journal_file(2).replace("3000,,10,Capital\nJ1", "3000,,11,Capital\nJ1")
        )
        step(pk)
        self.assertEqual(self.job(pk)["state"], "failed")
        self.assertFalse(self.c.document_set.exists())

    def test_history_job_approval_and_revocation(self):
        from .import_jobs import step

        reviewer = User.objects.create_user("checker")
        m = Membership.objects.create(user=reviewer, company=self.c, role="Accountant")
        self.post("journal_policy", review="yes")
        pk = self.queue(self.journal_file(1))
        step(pk)
        rev = self.job(pk)["report"]["revision"]
        self.assertEqual(self.api("import_start", id=pk, revision=rev).status_code, 400)
        self.client.force_login(reviewer)
        self.assertEqual(self.api("import_sign", id=pk, revision=rev).status_code, 200)
        self.client.force_login(self.owner)
        self.assertEqual(self.api("import_start", id=pk, revision=rev).status_code, 200)
        m.access = {"requests_only": True}
        m.save()
        step(pk)
        self.assertEqual(self.job(pk)["state"], "failed")
        self.assertFalse(self.c.document_set.exists())

    def test_tally_xml_conversion_and_replay(self):
        from .import_jobs import step

        self.post("party", name="Buyer", kind="customer")
        self.post(
            "product", name="Consulting", unit="hr", sku="SRV", price=100, taxable="yes", stock="no"
        )
        day = self.day.replace("-", "")
        xml = f"""<ENVELOPE><TALLYMESSAGE><VOUCHER VCHTYPE="Sales"><DATE>{day}</DATE><VOUCHERNUMBER>S1</VOUCHERNUMBER><PARTYLEDGERNAME>Buyer</PARTYLEDGERNAME>
        <LEDGERENTRIES.LIST><LEDGERNAME>Buyer</LEDGERNAME><AMOUNT>-113</AMOUNT></LEDGERENTRIES.LIST>
        <LEDGERENTRIES.LIST><LEDGERNAME>Output VAT</LEDGERNAME><AMOUNT>13</AMOUNT></LEDGERENTRIES.LIST>
        <ALLINVENTORYENTRIES.LIST><STOCKITEMNAME>Consulting</STOCKITEMNAME><RATE>100/hr</RATE><BILLEDQTY>1 hr</BILLEDQTY><AMOUNT>100</AMOUNT></ALLINVENTORYENTRIES.LIST></VOUCHER>
        <VOUCHER VCHTYPE="Receipt"><DATE>{day}</DATE><VOUCHERNUMBER>R1</VOUCHERNUMBER><PARTYLEDGERNAME>Buyer</PARTYLEDGERNAME>
        <ALLLEDGERENTRIES.LIST><LEDGERNAME>Buyer</LEDGERNAME><AMOUNT>100</AMOUNT><BILLALLOCATIONS.LIST><NAME>S1</NAME><BILLTYPE>Agst Ref</BILLTYPE><AMOUNT>100</AMOUNT></BILLALLOCATIONS.LIST></ALLLEDGERENTRIES.LIST>
        <ALLLEDGERENTRIES.LIST><LEDGERNAME>Bank</LEDGERNAME><AMOUNT>-100</AMOUNT></ALLLEDGERENTRIES.LIST></VOUCHER></TALLYMESSAGE></ENVELOPE>"""

        def submit(text):
            return self.api(
                "import_save",
                mode="history",
                key=str(uuid4()),
                format="xml",
                encoded=base64.b64encode(text.encode()).decode(),
            )

        for invalid in (
            "<!DOCTYPE ENVELOPE>" + xml,
            xml.replace("-113", "-112"),
            xml.replace("<DATE>", "<ISCANCELLED>Yes</ISCANCELLED><DATE>"),
        ):
            self.assertEqual(submit(invalid).status_code, 400)
        resp = submit(xml)
        self.assertEqual(resp.status_code, 200, resp.content)
        pk = resp.json()["id"]
        step(pk)
        report = self.job(pk)
        self.assertEqual(report["state"], "review", report.get("error"))
        self.api("import_start", id=pk, revision=report["report"]["revision"])
        step(pk)
        self.assertEqual(remaining(self.c.document_set.get(kind="sale")), 1300)
        call_command("verify_books", stdout=StringIO())

    def test_extended_replay_and_foreign_settlement(self):
        from .conversion import as_csv
        from .history import HEADERS
        from .import_jobs import step

        self.post("party", kind="customer", name="Client")
        self.post("party", kind="supplier", name="Local")
        self.post("product", name="Bag", sku="B", unit="pc", price=100, taxable="no", stock="yes")
        self.post("warehouse", name="Office")
        rows = [HEADERS]

        def add(kind, key, total, **kwargs):
            row = dict(id=key, day=self.day, kind=kind, total=total, vat=0, memo="Import", **kwargs)
            rows.append([row.get(k, "") for k in HEADERS])

        add("purchase", "BUY", 500, party="Local", sku="B", qty=10, price=50)
        add("transfer", "MOVE", 50, sku="B", qty=1, destination="Office")
        add("debit", "RET", 50, party="Local", sku="B", qty=1, against="BUY", cash="1010")
        add("sale", "SELL", 200, party="Client", sku="B", qty=2, price=100)
        add("credit", "RETURN", 100, party="Client", sku="B", qty=1, against="SELL", cash="1010")
        add("advance", "DEP", 60, party="Client", cash="1010")
        add("apply", "APP", 60, party="Client", advance="DEP", against="SELL")
        add("writeoff", "WO", 40, party="Client", against="SELL", account="5900")
        add("funds", "TR", 100, purpose="Transfer", cash="1010", destination="1000")
        add("expense", "E", 300, account="5300", tds=10, cash="1000")
        add("tax_payment", "T", 10, purpose="TDS", cash="1010")
        add(
            "sale",
            "USD-1",
            130,
            party="Client",
            sku="B",
            qty=1,
            price=1,
            currency="USD",
            fx_rate=130,
        )
        add(
            "receipt",
            "REC",
            130,
            party="Client",
            against="USD-1",
            amount=130,
            actual=132,
            cash="1010",
        )
        add("asset", "FA1", 600, cash="1000", life=12, residual=0)
        pk = self.queue(as_csv(rows))
        step(pk)
        job = self.job(pk)
        self.assertEqual(job["state"], "review", job["error"])
        self.api("import_start", id=pk, revision=job["report"]["revision"])
        step(pk)
        self.assertEqual(self.job(pk)["state"], "complete")
        self.assertEqual(self.c.document_set.get(kind="receipt").data["exchange"], -200)
        call_command("verify_books", stdout=StringIO())

    def test_checkpoint_rolls_back_on_worker_interruption(self):
        from .import_jobs import step

        pk = self.queue(self.journal_file(2))
        step(pk)
        rev = self.job(pk)["report"]["revision"]
        self.api("import_start", id=pk, revision=rev)
        with (
            patch("books.import_jobs.ImportRun.save", side_effect=RuntimeError("power lost")),
            self.assertRaises(RuntimeError),
        ):
            step(pk)
        self.assertFalse(self.c.document_set.exists())
        self.assertFalse(self.c.sourcevoucher_set.exists())
        self.assertEqual(self.job(pk)["done"], 0)
        step(pk)
        self.assertEqual(self.c.document_set.count(), 2)

    def test_history_rejects_changed_company(self):
        from .import_jobs import step

        pk = self.queue(self.journal_file(1))
        step(pk)
        rev = self.job(pk)["report"]["revision"]
        self.api("import_start", id=pk, revision=rev)
        self.post("expense", account="5300", amount=10, memo="Late change")
        step(pk)
        self.assertEqual(self.job(pk)["state"], "failed")
        self.assertFalse(self.c.sourcevoucher_set.exists())

    def test_tally_purchase_payment_contra_and_journal(self):
        from .import_jobs import step

        self.post("party", name="Store", kind="supplier")
        self.post("product", name="Tool", unit="pc", sku="T1", price=100, taxable="no", stock="yes")

        def ledger(name, n, nested=""):
            return f"<LEDGERENTRIES.LIST><LEDGERNAME>{name}</LEDGERNAME><AMOUNT>{n}</AMOUNT>{nested}</LEDGERENTRIES.LIST>"

        def v(kind, ref, entries, contact=""):
            return f'<VOUCHER VCHTYPE="{kind}"><VOUCHERNUMBER>{ref}</VOUCHERNUMBER><DATE>{self.day.replace("-", "")}</DATE><PARTYLEDGERNAME>{contact}</PARTYLEDGERNAME><NARRATION>Check</NARRATION>{entries}</VOUCHER>'

        inv = "<INVENTORYENTRIES.LIST><STOCKITEMNAME>T1</STOCKITEMNAME><AMOUNT>-100</AMOUNT><ACTUALQTY>1 pc</ACTUALQTY><RATE>100/pc</RATE></INVENTORYENTRIES.LIST>"
        bill = "<BILLALLOCATIONS.LIST><NAME>P1</NAME><BILLTYPE>Agst Ref</BILLTYPE><AMOUNT>-100</AMOUNT></BILLALLOCATIONS.LIST>"
        xml = (
            "<ENVELOPE>"
            + v("Journal", "J1", ledger("Cash", -200) + ledger("3000", 200))
            + v("Contra", "C1", ledger("Bank", -100) + ledger("Cash", 100))
            + v("Purchase", "P1", ledger("Store", 100) + inv, "Store")
            + v("Payment", "PAY1", ledger("Store", -100, bill) + ledger("Bank", 100), "Store")
            + "</ENVELOPE>"
        )
        pk = self.queue("", format="xml", encoded=base64.b64encode(xml.encode()).decode())
        step(pk)
        job = self.job(pk)
        self.assertEqual(job["state"], "review", job["error"])
        self.api("import_start", id=pk, revision=job["report"]["revision"])
        step(pk)
        self.assertEqual(remaining(self.c.document_set.get(kind="purchase")), 0)
        self.assertEqual(stock(self.c.product_set.get(), localdate()), (1000, 10000))
        call_command("verify_books", stdout=StringIO())

    def test_history_workbook_and_asset_schedule(self):
        from openpyxl import Workbook

        from .import_jobs import step

        book = Workbook()
        sheet = book.active
        sheet.append(
            ["id", "day", "kind", "total", "vat", "cash", "life", "memo", "against", "amount"]
        )
        sheet.append(["FA", self.day, "asset", 1200, 0, "1010", 12, "Printer", None, None])
        sheet.append(
            ["DEP", localdate(), "depreciation", 100, 0, None, None, "Depreciation", "FA", None]
        )
        sheet.append(
            ["SALE", localdate(), "disposal", 1200, 0, "1010", None, "Disposed", "FA", 1100]
        )
        output = BytesIO()
        book.save(output)
        pk = self.queue("", format="xlsx", encoded=base64.b64encode(output.getvalue()).decode())
        step(pk)
        job = self.job(pk)
        self.assertEqual(job["state"], "review", job["error"])
        self.api("import_start", id=pk, revision=job["report"]["revision"])
        step(pk)
        self.assertEqual(self.c.document_set.get(kind="disposal").data["gain"], 0)
        call_command("verify_books", stdout=StringIO())

    def test_replay_crosses_batches_without_double_posting(self):
        from .import_jobs import step

        self.post("party", kind="customer", name="Client")
        self.post("product", name="Work", sku="W", unit="hr", price=5, stock="no", taxable="no")
        rows = ["id,day,kind,total,vat,party,sku,qty,price,against,amount,cash"]
        rows.extend(f"S{i},{self.day},sale,5,0,Client,W,1,5,,," for i in range(50))
        rows.append(f"R1,{self.day},receipt,5,0,Client,,,,S0,5,1010")
        pk = self.queue("\n".join(rows))
        step(pk)
        report = self.job(pk)
        self.assertEqual(report["state"], "review", report["error"])
        self.api("import_start", id=pk, revision=report["report"]["revision"])
        call_command("process_imports")
        self.assertEqual(remaining(self.c.sourcevoucher_set.get(reference="S0").document), 0)
        pk = self.queue("\n".join(rows))
        step(pk)
        self.assertIn("already imported", self.job(pk)["error"])
        self.assertEqual(self.c.document_set.count(), 51)
