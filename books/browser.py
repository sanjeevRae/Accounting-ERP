"""Run explicitly with manage.py test books.browser after installing Playwright."""

from shutil import which

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from playwright.sync_api import expect, sync_playwright


@override_settings(DEMO=False, PRODUCTION=False)
class BrowserTests(StaticLiveServerTestCase):
    def test_quick_ledger_and_department(self):
        from uuid import uuid4

        from django.contrib.auth.models import User
        from django.utils.timezone import localdate

        from .engine import create_company, execute
        from .models import Project
        from .validation import CONTROL_KEYS

        password = "Example-Private-428!"
        owner, staff = [
            User.objects.create_user(n, password=password) for n in ("manager", "staff")
        ]
        c = create_company(owner, dict(name="HQ"))

        def post(action, **kw):
            return execute(
                owner, c.pk, dict(action=action, key=str(uuid4()), day=str(localdate()), **kw)
            )

        post("member", username="staff", role="Department")
        project = Project.objects.create(company=c, name="Front desk", budget=0)
        post("expense", cash="1010", amount=100, account="5300", memo="Rent", project=project.pk)
        post("expense", cash="1010", amount=3, account="5300", memo="Confidential")
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=which("chromium"))
            errors = []
            for user in (owner, staff):
                page = browser.new_page()
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.set_default_timeout(10000)
                page.goto(self.live_server_url)

                def click(k):
                    page.locator(f'[data-go="{k}"]:visible').first.click()

                page.fill("[name=username]", user.username)
                page.fill("[name=password]", password)
                page.locator("form button.primary").click()
                if user == owner:
                    click("controls")
                    click("tab:Access")
                    click("new:permissions:")
                    page.select_option("form [name=username]", "staff")
                    page.select_option("[name=requests_only]", "department")
                    page.fill("[name=department]", "Retail")
                    page.check("#projectScope input")
                    page.locator("form button.primary").click()
                    page.locator("#modal").wait_for(state="hidden")
                    click("periods")
                    click("tab:Tax")
                    click("compareClose")
                    controls = "metric,npr\n" + "".join(k + ",0\n" for k in CONTROL_KEYS)
                    for id, txt in [
                        ("trial", "code,debit,credit\n1010,,103\n5300,103,\n"),
                        ("controls", controls),
                    ]:
                        page.set_input_files(
                            "#" + id + "File",
                            dict(name=id + ".csv", mimeType="text/csv", buffer=txt.encode()),
                        )
                    click("runComparison")
                    expect(page.locator("#comparison")).to_contain_text("All figures match")
                    click("close")
                    click("dashboard")
                    click("deskView:ledger")
                else:
                    page.set_viewport_size({"width": 390, "height": 844})
                    expect(page.locator("h1")).to_have_text("Department ledger")
                    expect(page.locator(".scopeNote")).to_contain_text("Front desk")
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
                expect(page.locator("#quickBody")).to_contain_text(
                    "103.00" if user == owner else "100.00"
                )
                click("quickAccount:0")
                expect(page.locator("#quickBody tbody tr")).to_have_count(2 if user == owner else 1)
                click("quickBack")
                expect(page.locator("#quickBody")).to_contain_text("Accounts with postings")
                if user == owner:
                    page.fill("[name=quickQuery]", "Confidential")
                    click("quickFind")
                    expect(page.locator("#quickBody tbody tr")).to_have_count(1)
                    expect(page.locator("#quickBody")).to_contain_text("Confidential")
                if user == staff:
                    expect(page.locator("[name=quickQuery]")).to_have_count(0)
                    click("deskView:requests")
                    expect(page.locator("h1")).to_have_text("Purchase requests")
                page.close()
            self.assertFalse(errors)
            browser.close()

    def test_operations_review(self):
        from datetime import timedelta
        from uuid import uuid4

        from django.contrib.auth.models import User
        from django.utils.timezone import localdate

        from .engine import create_company, execute

        password = "Practice-Shift-293!"
        owner = User.objects.create_user("controller", password=password)
        c = create_company(owner, dict(name="Factory"))
        branch = create_company(owner, dict(name="Retail"))
        today = localdate()
        prior = str(today.replace(day=1) - timedelta(days=1))

        def post(action, **fields):
            return execute(owner, c.pk, dict(key=str(uuid4()), day=prior, action=action, **fields))

        post("employee", code="A", department="Sales", name="Sam", salary=10000)
        staff = c.employee_set.get()
        item, output = [
            post("product", name=k, sku=k, unit="pcs", stock="yes", price=100)["id"]
            for k in ("Pen", "Box")
        ]
        supplier = post("party", name="Vendor", kind="supplier")["id"]
        customer = post("party", name="Client", kind="customer")["id"]
        post(
            "purchase", party=supplier, reference="B1", lines=[dict(product=item, qty=10, price=50)]
        )
        post("sale", party=customer, lines=[dict(product=item, qty=2, price=100)])
        recipe = post("recipe", output=output, outputQty=1, lines=[dict(product=item, qty=2)])["id"]
        post("lock")

        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=which("chromium"))
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.set_default_timeout(12000)
            page.goto(self.live_server_url)

            def click(key):
                page.locator(f'[data-go="{key}"]:visible').first.click()

            def submit():
                page.locator("form button.primary").click()
                page.locator("form").wait_for(state="hidden")

            page.fill("[name=username]", owner.username)
            page.fill("[name=password]", password)
            submit()
            click("resources")
            click("revisePay:" + str(staff.id))
            page.fill("[name=salary]", "12000")
            page.fill("[name=reason]", "Promotion")
            submit()
            click("new:pay_run")
            expect(page.locator("#salaryList .gross")).to_have_value("12000")
            click("close")
            click("inventory")
            click("tab:Production")
            click("new:produce")
            page.select_option("[name=recipe]", str(recipe))
            click("materialsPlan")
            expect(page.locator("#materialPlan")).to_contain_text("100.00")
            click("close")
            click("periods")
            click("lastMonth")
            click("tab:Trading")
            page.fill("[name=commission]", "5")
            click("commissionCalc")
            click("settleCommission:0")
            expect(page.locator("form [name=amount]")).to_have_value("10.00")
            page.select_option("form [name=account]", "5900")
            submit()
            expect(page.locator("#modal")).to_contain_text("Sales commission")
            click("close")
            click("controls")
            click("tab:Branches")
            click("branch_transfer")
            page.fill("form [name=amount]", "75")
            page.select_option("form [name=bank]", "1010")
            page.select_option("form [name=peer_bank]", "1010")
            page.fill("form [name=reference]", "TX01")
            page.fill("form [name=memo]", "Funding")
            submit()
            expect(page.locator("#modal")).to_contain_text("TX01")
            click("close")
            page.fill(".planning [name=end]", str(today))
            click("combine")
            expect(page.locator("#combined")).to_contain_text("outstanding advances at close")
            browser.close()
            self.assertFalse(errors)
        self.assertEqual(c.document_set.get(kind="expense").total, 1000)
        self.assertEqual(branch.document_set.get().total, 7500)

    def test_financial_review(self):
        from uuid import uuid4

        from django.contrib.auth.models import User
        from django.utils.timezone import localdate

        from .engine import create_company, execute

        password = "Test-Review-293!"
        owner = User.objects.create_user("reviewer", password=password)
        c = create_company(owner, dict(name="Shop"))
        execute(
            owner,
            c.id,
            dict(
                action="expense",
                day=str(localdate()),
                memo="Rent",
                account="5300",
                amount=125,
                key=str(uuid4()),
            ),
        )
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=which("chromium"))
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.set_default_timeout(8000)
            page.goto(self.live_server_url)

            def click(k):
                page.locator(f'[data-go="{k}"]:visible').first.click()

            def submit():
                page.locator("form button.primary").click()
                page.locator("#modal").wait_for(state="hidden")

            page.fill("[name=username]", owner.username)
            page.fill("[name=password]", password)
            submit()
            click("insights")
            report = page.locator("#financialBody")
            expect(report).to_contain_text("Net profit")
            expect(report).to_contain_text("-125.00")
            click("previousYear")
            click("financialRun")
            click("designReport")
            page.fill("form [name=name]", "Premises")
            page.fill("[name=sections]", "Occupancy = 5300")
            submit()
            page.get_by_role("button", name="Premises", exact=True).click()
            expect(report).to_contain_text("Occupancy")
            click("tab:Monthly")
            expect(report).to_contain_text("-125.00")
            click("tab:Forecast")
            expect(report).to_contain_text("Above reserve")
            click("tab:Workpapers")
            click("paper:Finding")
            page.fill("form [name=note]", "Missing invoice")
            submit()
            expect(report).to_contain_text("Missing invoice")
            page.set_viewport_size({"width": 390, "height": 844})
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
            page.locator("button.hamburger").click()
            click("periods")
            click("openPapers")
            expect(report).to_contain_text("Missing invoice")
            browser.close()
            self.assertFalse(errors)

    def test_period_center(self):
        from uuid import uuid4

        from django.contrib.auth.models import User
        from django.utils.timezone import localdate

        from .engine import create_company, execute
        from .review import desk

        password = "Sample-Book-792!"
        owner, auditor = [
            User.objects.create_user(n, password=password) for n in ("preparer", "auditor")
        ]
        c = create_company(owner, dict(name="Shop", vat=13))

        def post(user, action, **fields):
            return execute(
                user, c.pk, dict(action=action, key=str(uuid4()), day=str(localdate()), **fields)
            )

        post(owner, "member", username=auditor.username, role="Auditor")
        party = post(owner, "party", kind="customer", name="Customer")["id"]
        doc = post(owner, "expense", memo="Rent", amount=125, account="5300")["doc"]
        version = desk(c.membership_set.get(user=auditor), dict(id=doc))["version"]
        post(auditor, "voucher_review", id=doc, decision="Verify", version=version, note="Checked")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=which("chromium"))
            errors = []
            for user, stage in [(owner, "Prepare"), (auditor, "Sign")]:
                page = browser.new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.set_default_timeout(8000)
                page.goto(self.live_server_url)

                def click(key):
                    page.locator(f'[data-go="{key}"]:visible').first.click()

                def submit():
                    page.locator("form button.primary").click()
                    page.locator("#modal").wait_for(state="hidden")

                page.fill("[name=username]", user.username)
                page.fill("[name=password]", password)
                submit()
                click("periods")
                expect(page.locator("#periodBody")).to_contain_text("Balanced")
                click("tab:Audit sample")
                expect(page.locator("#periodBody")).to_contain_text("Verified")
                click("periodStage:" + stage)
                page.fill("#modal [name=note]", stage + " complete")
                submit()
                expect(page.locator("#periodBody")).to_contain_text(stage + " complete")
                if user == auditor:
                    click("tab:Balances")
                    page.select_option("[name=checkParty]", str(party))
                    click("balancePreview")
                    page.fill("#modal [name=note]", "Request A")
                    submit()
                    click("tab:Tax")
                    expect(page.locator("#periodBody")).to_contain_text("Tax ledgers")
                    click("tab:Checklist")
                    page.set_viewport_size({"width": 390, "height": 844})
                    expect(page.locator("#periodBody")).to_contain_text("Balanced")
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
                page.close()
            browser.close()
            self.assertFalse(errors)
        self.assertEqual(c.periodfile_set.count(), 2)
        self.assertEqual(c.balancecheck_set.count(), 1)

    def test_counter_checkout(self):
        from uuid import uuid4

        from django.contrib.auth.models import User

        from .engine import create_company, execute

        password = "Example-Secret-739!"
        owner = User.objects.create_user("manager")
        user = User.objects.create_user("clerk", password=password)
        c = create_company(owner, dict(name="Corner Store"))
        execute(
            owner,
            c.pk,
            dict(action="member", key=str(uuid4()), username=user.username, role="Cashier"),
        )
        execute(
            owner,
            c.pk,
            dict(
                action="product",
                key=str(uuid4()),
                name="Repair",
                sku="REP",
                stock="no",
                price=100,
                unit="hrs",
                taxable="yes",
            ),
        )
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=which("chromium"))
            errors = []
            page = browser.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.set_default_timeout(7000)
            page.goto(self.live_server_url)

            def click(key):
                page.locator(f'[data-go="{key}"]:visible').first.click()

            def submit():
                page.locator("form button.primary").click()

            page.fill("[name=username]", user.username)
            page.fill("[name=password]", password)
            submit()
            click("new:open_shift")
            page.fill("[name=opening]", "20")
            submit()
            click("new:pos")
            page.fill("#scanSku", "REP")
            page.press("#scanSku", "Enter")
            page.select_option("[name=cash]", "1000")
            expect(page.locator("[name=price]")).not_to_be_editable()
            expect(page.locator(".summary")).to_contain_text("113.00")
            submit()
            expect(page.locator("dialog h2").filter(has_text="Total NPR 113.00")).to_be_visible()
            expect(page.locator("#modal")).not_to_contain_text("Gross profit")
            click("close")
            expect(page.locator(".sheet")).to_contain_text("POS-00001")
            # Deliver a second sale's acknowledgement after the next form is open.
            page.evaluate("""() => {
                const send=window.fetch;
                window.fetch=async (path,options)=>{
                    const response=await send(path,options);
                    if(options?.body && JSON.parse(options.body).action==='pos'){
                        await new Promise(resolve=>{window.releaseSale=resolve});
                    }
                    return response;
                };
            }""")
            click("new:pos")
            page.fill("#scanSku", "REP")
            page.press("#scanSku", "Enter")
            page.select_option("[name=cash]", "1010")
            submit()
            page.wait_for_function("typeof window.releaseSale === 'function'")
            click("close")
            click("new:pos")
            page.fill("#scanSku", "Next bill")
            page.evaluate("window.releaseSale()")
            expect(page.locator(".sheet")).to_contain_text("POS-00002")
            expect(page.locator("#scanSku")).to_have_value("Next bill")
            click("close")
            click("new:close_shift")
            expect(page.locator("[name=expected_drawer]")).to_have_value("133.00")
            page.fill("[name=counted]", "132")
            expect(page.locator("#countDifference")).to_contain_text("-1.00")
            submit()
            expect(page.locator(".sheet")).to_contain_text("Register closed")
            self.assertFalse(errors)
            browser.close()

    def test_review_and_retail(self):
        from uuid import uuid4

        from django.contrib.auth.models import User
        from django.utils.timezone import localdate

        from .engine import create_company, execute

        password = "Example-Secret-739!"
        owner = User.objects.create_user("manager", password=password)
        auditor = User.objects.create_user("auditor", password=password)
        c = create_company(owner, dict(name="Corner Store", vat=13))

        def post(action, **kwargs):
            return execute(
                owner, c.pk, dict(action=action, key=str(uuid4()), day=str(localdate()), **kwargs)
            )

        post("member", username=auditor.username, role="Auditor")
        post("account", code="1022", name="Wallet", kind="Asset", book="bank")
        post("product", name="Repair", sku="REP", stock="no", price=100, unit="hrs", taxable="yes")
        post("open_shift", opening=5)
        shift_id = c.shift_set.get().pk
        doc = post(
            "journal",
            memo="Capital",
            lines=[dict(account="1010", debit=20), dict(account="3000", credit=20)],
        )["doc"]
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=which("chromium"))
            errors = []
            for user in (owner, auditor):
                page = browser.new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.set_default_timeout(7000)
                page.goto(self.live_server_url)

                def click(key):
                    page.locator(f'[data-go="{key}"]:visible').first.click()

                def submit():
                    page.locator("form button.primary").click()

                page.fill("[name=username]", user.username)
                page.fill("[name=password]", password)
                submit()
                click("accounting")
                if user == owner:
                    click(f"doc:{doc}")
                    click(f"saveTemplate:{doc}")
                    page.fill("[name=name]", "Capital deposit")
                    submit()
                    page.locator("#modal").wait_for(state="hidden")
                    click("journalTemplates")
                    click(f"duplicate:{doc}")
                    expect(page.locator("[name=memo]")).to_have_value("Capital")
                    expect(page.locator(".summary")).to_contain_text("Debit 20.00")
                    click("close")
                    click("billing")
                    page.keyboard.press("F2")
                    page.fill("#scanSku", "REP")
                    page.press("#scanSku", "Enter")
                    page.select_option("[name=cash]", "1000")
                    page.fill("[name=split_amount]", "20")
                    click("addTender")
                    page.select_option("[name=extraAccount0]", "1022")
                    page.fill("[name=extraPaid0]", "13")
                    click("hold")
                    page.locator("#modal").wait_for(state="hidden")
                    click("drafts")
                    page.locator(".draftrow").filter(has_text="POS sale").get_by_text(
                        "Resume"
                    ).click()
                    expect(page.locator(".summary")).to_contain_text("First payment NPR 80.00")
                    submit()
                    expect(page.locator("#modal")).to_contain_text("Wallet · NPR 13.00")
                    click("close")
                    click("tab:Day close")
                    expect(page.locator(".sheet")).to_contain_text("85.00")
                    expect(page.locator(".sheet")).to_contain_text("Net billed")
                    click("drawerTransfer")
                    page.select_option("[name=drawer]", index=1)
                    page.select_option("[name=cash]", "1000")
                    page.fill("[name=amount]", "10")
                    page.fill("[name=memo]", "Deposit till cash")
                    expect(page.locator(".saving")).to_have_text("Draft saved")
                    page.reload()
                    page.locator(".draftrow").filter(has_text="Funds transfer").get_by_text(
                        "Resume"
                    ).click()
                    expect(page.locator("[name=drawer]")).to_have_value(str(shift_id))
                    expect(page.locator("[name=memo]")).to_have_value("Deposit till cash")
                    submit()
                    expect(page.locator("#modal")).to_contain_text("Deposit till cash")
                    click("close")
                    expect(page.locator(".sheet")).to_contain_text("75.00")
                    click("review")
                    click(f"reviewDoc:{doc}")
                    page.fill("[name=note]", "Check amount")
                else:
                    expect(page.locator('[data-go="new:journal"]')).to_have_count(0)
                    click("review")
                    page.select_option("[name=reviewMode]", "Open")
                    click("reviewFilter")
                    click(f"reviewDoc:{doc}")
                    expect(page.locator("#reviewHistory")).to_contain_text("Check amount")
                    page.select_option("[name=decision]", "Verify")
                submit()
                page.locator("#modal").wait_for(state="hidden")
                if user == auditor:
                    page.select_option("[name=reviewMode]", "Verified")
                    click("reviewFilter")
                    expect(page.locator("#reviewRows")).to_contain_text("Verified")
                    with page.expect_download() as download:
                        click("workpapers")
                    self.assertIsNone(download.value.failure())
                    page.set_viewport_size({"width": 390, "height": 844})
                    self.assertTrue(
                        page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                    )
                page.close()
            self.assertFalse(errors)
            browser.close()

    def test_contact_to_cash(self):
        from uuid import uuid4

        from django.contrib.auth.models import User
        from django.utils.timezone import localdate

        from .engine import create_company, execute, remaining

        password = "Example-Private-428!"
        owner = User.objects.create_user("owner", password=password)
        c = create_company(owner, dict(name="Cash flow"))

        def post(action, **kw):
            return execute(
                owner, c.pk, dict(action=action, key=str(uuid4()), day=str(localdate()), **kw)
            )

        post("account", code="5960", name="Hire", kind="Expense")
        customer = post("party", name="Customer", kind="customer")["id"]
        service = post("product", sku="SRV", name="Setup", unit="hr", price=100)["id"]
        first = post("sale", party=customer, lines=[dict(product=service, qty=1, price=40)])["doc"]
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=which("chromium"))
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.set_default_timeout(7000)
            page.goto(self.live_server_url)

            def go(key):
                page.locator(f'[data-go="{key}"]:visible').first.click()

            def save():
                page.locator("form button.primary").click()
                page.locator("dialog form").wait_for(state="hidden")

            page.fill("[name=username]", owner.username)
            page.fill("[name=password]", password)
            save()
            go("contacts")
            go(f"new:edit_party:{customer}")
            page.fill("[name=name]", "Trade Desk")
            page.fill("[name=pan]", "123456789")
            save()
            expect(page.locator(".sheet")).to_contain_text("Trade Desk")
            go(f"new:credit_limit:{customer}")
            page.fill("[name=limit]", "90")
            save()
            go(f"party:{customer}")
            go(f"contactEntry:sale:{customer}")
            page.select_option("[name=product]", str(service))
            expect(page.locator("#creditStatus")).to_contain_text("Above limit by NPR 50.00")
            page.fill("#creditReason", "Contract approved")
            page.once("dialog", lambda dialog: dialog.accept())
            save()
            expect(page.locator("#modal")).to_contain_text("Contract approved")
            go("close")
            go(f"party:{customer}")
            go(f"contactEntry:receipt:{customer}")
            page.fill("#allocationBudget", "160")
            go("allocateOldest")
            expect(page.locator("#allocationStatus")).to_contain_text("Check the gross")
            page.fill("#allocationBudget", "65.25")
            go("allocateOldest")
            expect(page.locator("#allocationStatus")).to_contain_text("2 document")
            save()
            go("close")
            expect(page.locator(".sheet")).to_contain_text("74.75")
            go("finance")
            go("tab:Credit limits")
            expect(page.locator(".sheet")).to_contain_text("Contract approved")
            go("accounting")
            go("tab:Accounts")
            page.locator(".sheet tr").filter(has_text="5960").get_by_role(
                "button", name="Edit ledger"
            ).click()
            page.fill("[name=name]", "Consultancy")
            save()
            expect(page.locator(".sheet")).to_contain_text("Consultancy")
            self.assertEqual(errors, [])
            browser.close()

        self.assertEqual(remaining(c.document_set.get(pk=first)), 0)

    def test_item_editor(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=which("chromium"))
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.set_default_timeout(7000)
            page.goto(self.live_server_url)

            def fill(**data):
                for k, v in data.items():
                    page.fill(f'form [name="{k}"]', str(v))

            def click(name):
                page.get_by_role("button", name=name, exact=True).first.click()

            def save():
                page.locator("form button.primary").click()

            page.locator('[data-go="auth:register"]').click()
            fill(username="inventory", password="Example-Secret-739!", name="Store")
            save()
            page.locator('[data-go="inventory"]').first.click()
            click("Add item")
            fill(name="Laptop", sku="L1", price=100)
            save()
            click("Edit item")
            expect(page.locator("[name=price]")).to_have_value("100")
            fill(name="Notebook", sku="l2", price="150000.25", units="Box=4", reorder=5)
            page.select_option("[name=tracking]", "serial")
            click("Save changes")
            expect(page.locator(".sheet")).to_contain_text("150,000.25")
            click("Adjust stock")
            expect(page.locator("#countStock")).to_contain_text("0 pcs")
            fill(qty=2, price=90000, lot="A,B", memo="Opening")
            page.select_option("[name=opening]", "yes")
            expect(page.locator("#countDelta")).to_contain_text("180,000.00")
            save()
            expect(page.locator("#modal")).to_contain_text("Opening")
            page.locator('[data-go="close"]:visible').first.click()
            page.reload()
            expect(page.locator(".sheet")).to_contain_text("2 pcs")
            page.locator(".sheet tbody tr").first.click()
            expect(page.locator("#modal")).to_contain_text("180,000.00")
            page.locator("#modal").get_by_role("button", name="Edit item").click()
            expect(page.locator("select[name=tracking]")).to_be_disabled()
            expect(page.locator("[name=units]")).to_have_value("Box=4")
            fill(price=155000)
            click("Save changes")
            expect(page.locator(".sheet")).to_contain_text("155,000.00")
            click("Add item")
            fill(name="Kit", sku="K1", price=200000)
            page.select_option("[name=tracking]", "batch")
            save()
            page.locator("#modal").wait_for(state="hidden")
            page.locator('[data-go="tab:Production"]').click()
            click("Production run")
            page.select_option("[name=output]", label="K1 · Kit")
            page.select_option("#lines [name=product]", label="L2 · Notebook")
            fill(outputQty=1, lotOutput="KitBatch", qty=2, lot="A,B")
            save()
            expect(page.locator("#modal")).to_contain_text("KITBATCH")
            page.locator('[data-go="close"]:visible').first.click()
            page.locator('[data-go="tab:Items"]').click()
            expect(page.locator(".sheet")).to_contain_text("180,000.00")
            self.assertEqual(errors, [])
            browser.close()

    def test_billing(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=which("chromium"))
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.set_default_timeout(7000)
            page.goto(self.live_server_url)

            def click(dest):
                page.locator(f'[data-go="{dest}"]:visible').first.click()

            def fill(**data):
                for k, v in data.items():
                    page.fill(f'[name="{k}"]', str(v))

            click("auth:register")
            fill(username="billing", password="Example-Secret-739!", name="Service Co")
            page.locator("form button.primary").click()
            click("inventory")
            click("new:product")
            fill(name="Repair", sku="R1", price=100)
            page.select_option("[name=stock]", "no")
            page.locator("form button.primary").click()
            page.locator("#modal").wait_for(state="hidden")
            page.locator(".sheet tbody tr").first.click()
            page.get_by_text("Barcode label", exact=True).click()
            expect(page.locator(".skuLabel svg rect")).to_have_count(20)
            click("close")
            click("billing")
            click("new:bill_layout")
            fill(heading="Service Counter", footer="Thank you")
            page.evaluate("""() => {
              const c=document.createElement('canvas');
              c.width=160;
              c.height=64;
              c.getContext('2d').fillText('Logo',20,30);
              return new Promise(resolve=>c.toBlob(blob=>{
                const dt=new DataTransfer();
                dt.items.add(new File([blob],'logo.png',{type:'image/png'}));
                document.querySelector('[name=logo]').files=dt.files;
                resolve();
              }));
            }""")
            page.locator("form button.primary").click()
            page.locator("#modal").wait_for(state="hidden")
            page.keyboard.press("F2")
            page.fill("#scanSku", "R1")
            page.press("#scanSku", "Enter")
            page.select_option("[name=cash]", "1000")
            fill(split_amount="20", bill_discount="10")
            click("bsDate")
            page.fill("#bsEntry", "२०८२-०१-०१")
            page.press("#bsEntry", "Enter")
            expect(page.locator("[name=day]")).to_have_value("2025-04-14")
            expect(page.locator(".summary")).to_contain_text("101.70")
            click("hold")
            page.locator("#modal").wait_for(state="hidden")
            click("drafts")
            page.get_by_text("Resume", exact=True).click()
            expect(page.locator(".summary")).to_contain_text("81.70")
            page.locator("form button.primary").click()
            expect(page.locator("#modal")).to_contain_text("Bank · NPR 20.00")
            page.select_option("#billPaper", "thermal58")
            page.emulate_media(media="print")
            page.evaluate(
                "() => { window.print=()=>{window.receipt=document.querySelector('#billReceipt').innerText} }"
            )
            page.evaluate("document.querySelector('[data-go^=billPrint]').click()")
            page.wait_for_function("window.receipt !== undefined")
            self.assertIn("101.70", page.evaluate("window.receipt"))
            self.assertIn("Service Counter", page.evaluate("window.receipt"))
            self.assertNotIn("Gross profit", page.evaluate("window.receipt"))
            page.emulate_media(media="screen")
            click("close")
            page.context.set_offline(True)
            page.keyboard.press("F2")
            page.fill("#scanSku", "R1")
            page.press("#scanSku", "Enter")
            page.once("dialog", lambda prompt: prompt.accept())
            page.locator("form button.primary").click()
            expect(page.locator("#drafts")).to_contain_text("1 queued")
            self.assertNotIn("POS-00002", page.locator(".sheet").inner_text())
            page.context.set_offline(False)
            expect(page.locator(".sheet")).to_contain_text("POS-00002")
            page.evaluate("window.dispatchEvent(new Event('online'))")
            page.reload()
            expect(page.locator(".sheet")).to_contain_text("POS-00002")
            expect(page.locator(".sheet tbody tr")).to_have_count(2)
            page.set_viewport_size({"width": 390, "height": 844})
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth<=innerWidth"))
            self.assertFalse(errors)
            browser.close()

    def test_purchase_request_and_goods_receipt(self):
        from uuid import uuid4

        from django.contrib.auth.models import User
        from django.utils.timezone import localdate

        from .engine import create_company, execute

        password = "Example-Secret-739!"
        owner = User.objects.create_user("manager", password=password)
        staff = User.objects.create_user("requester", password=password)
        c = create_company(owner, dict(name="Review", vat=13))

        def post(user, action, **kwargs):
            return execute(
                user, c.pk, dict(action=action, key=str(uuid4()), day=str(localdate()), **kwargs)
            )

        post(owner, "member", username=staff.username, role="Accountant")
        p = post(
            owner, "product", name="Supplies", sku="SUP", stock="yes", taxable="yes", unit="pcs"
        )["id"]
        supplier = post(owner, "party", kind="supplier", name="Local")["id"]
        order = post(owner, "order", party=supplier, lines=[dict(product=p, qty=2, price=100)])[
            "id"
        ]
        post(staff, "review", id=order, status="Approved")
        post(
            owner, "permissions", username=staff.username, requests_only="yes", department="Supply"
        )
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=which("chromium"))
            errors = []
            for user in (staff, owner):
                page = browser.new_page()
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.set_default_timeout(8000)
                page.goto(self.live_server_url)

                def click(dest):
                    page.locator(f'[data-go="{dest}"]:visible').first.click()

                def submit():
                    page.locator("form button.primary").click()

                page.fill("[name=username]", user.username)
                page.fill("[name=password]", password)
                submit()
                if user == staff:
                    click("new:request_goods:")
                    page.select_option("[name=product]", str(p))
                    page.fill("[name=qty]", "3")
                    page.fill("[name=memo]", "Workshop")
                    submit()
                    expect(page.locator(".sheet")).to_contain_text("Workshop")
                    expect(page.locator("[data-go=finance]")).to_have_count(0)
                else:
                    click("operations")
                    click("tab:Orders")
                    click(f"new:goods_note:{order}")
                    page.fill("[name=memo]", "Received")
                    submit()
                    expect(page.locator("#modal")).to_contain_text("GRN-00001")
                    click("close")
                    click(f"new:match_note:{order}")
                    page.fill("[name=reference]", "B-01")
                    page.fill("[name=bill_total]", "226")
                    page.fill("[name=bill_vat]", "26")
                    submit()
                    expect(page.locator("#modal")).to_contain_text("Goods note · GRN-00001")
                    click("close")
                    expect(page.locator(".sheet")).to_contain_text("Fulfilled")
                page.close()
            browser.close()
            self.assertFalse(errors)

    def test_term_loans(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=which("chromium"))
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.set_default_timeout(10000)
            page.goto(self.live_server_url)

            def click(dest):
                page.locator(f'[data-go="{dest}"]:visible').first.click()

            click("auth:register")
            page.fill("[name=username]", "loans")
            page.fill("[name=password]", "Example-Secret-739!")
            page.fill("[name=name]", "Loan test")
            page.locator("form button.primary").click()
            click("finance")
            click("tab:Loans")
            click("new:loan")
            for key, value in dict(
                lender="Bank A",
                reference="AGR-01",
                day="2024-01-01",
                amount="1200",
                annual_rate="12",
                months="12",
                first_due="2024-02-01",
                memo="Working capital",
            ).items():
                page.fill(f"[name={key}]", value)
            page.select_option("[name=method]", "equal_principal")
            page.click("#previewLoan")
            expect(page.locator("#loanPreview tbody tr").first).to_contain_text("112.00")
            page.locator("form button.primary").click()
            page.get_by_text("View schedule", exact=True).click()
            page.click("#payLoan")
            expect(page.locator("dialog")).to_contain_text("NPR 112.00")
            page.locator("form button.primary").click()
            expect(page.locator("dialog")).to_contain_text("Principal remaining 1,100.00")
            click("close")
            expect(page.locator(".sheet")).to_contain_text("1 / 12")
            click("reports")
            click("tab:Cash flow")
            page.fill("#from", "2024-01-01")
            page.locator("#from").blur()
            expect(page.locator("tr").filter(has_text="Financing")).to_contain_text("1,100.00")
            expect(page.locator("tr").filter(has_text="Operating")).to_contain_text("-12.00")
            click("tab:Cash forecast")
            page.fill("#to", "2024-01-31")
            page.locator("#to").blur()
            expect(page.locator("tbody").first.locator("tr").first).to_contain_text("112.00")
            expect(page.locator("tbody").first.locator("tr").first).to_contain_text("1,088.00")
            self.assertFalse(errors)
            browser.close()

    def test_migration_center(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=which("chromium"))
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.set_default_timeout(9000)
            page.goto(self.live_server_url)

            def click(dest):
                page.locator(f'[data-go="{dest}"]:visible').first.click()

            def upload(selector, content):
                page.set_input_files(
                    selector, dict(name="file.csv", mimeType="text/csv", buffer=content.encode())
                )

            click("auth:register")
            page.fill("[name=username]", "mover")
            page.fill("[name=password]", "Example-Secret-739!")
            page.fill("[name=name]", "House")
            page.locator("form button.primary").click()
            click("finance")
            click("tab:Opening balances")
            click("migrate")
            page.select_option("#importSource", "Tigg")
            page.locator("[data-sheet=balances] summary").click()
            upload(
                "[data-sheet=balances] input[type=file]", "Account title,Dr,Cr\nCash,10,\n3000,,10"
            )
            expect(page.locator("[data-sheet=balances] summary")).to_contain_text("file.csv")
            page.click("[data-step=ledgers]")
            expect(page.locator("[data-ledger=Cash]")).to_have_value("1000")
            page.click("[data-step=save]")
            expect(page.locator("#toast")).to_contain_text("Checkpoint")
            click("close")
            click("historyImport")
            page.click("[data-job]")
            # Hold the second restore request to check users cannot preview a partial mapping.
            pending = []

            def hold_mapping(route):
                if route.request.post_data_json["action"] == "import_ledgers":
                    pending.append(route)
                else:
                    route.continue_()

            page.route("**/api/", hold_mapping)
            with page.expect_request(
                lambda req: (
                    req.method == "POST" and req.post_data_json["action"] == "import_ledgers"
                )
            ):
                page.click("[data-job-action=restore]")
            expect(page.locator("[data-step=preview]")).to_be_hidden()
            pending[0].continue_()
            page.unroute("**/api/", hold_mapping)
            expect(page.locator("[data-sheet=balances] summary")).to_contain_text("Recovered")
            page.click("[data-step=preview]")
            page.click("[data-step=post]")
            page.get_by_text("Compare balances", exact=True).click()
            expect(page.locator("dialog")).to_contain_text("All posted opening balances match")
            page.fill("#undoReason", "Rehearsal")
            page.once("dialog", lambda dialog: dialog.accept())
            page.click("#undoOpening")
            expect(page.locator("dialog")).to_contain_text("voucher(s) reversed")
            self.assertFalse(errors)
            browser.close()

    def test_history_center(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=which("chromium"))
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.set_default_timeout(9000)
            page.goto(self.live_server_url)

            def click(dest):
                page.locator(f'[data-go="{dest}"]:visible').first.click()

            click("auth:register")
            page.fill("[name=username]", "history")
            page.fill("[name=password]", "Example-Secret-739!")
            page.fill("[name=name]", "Books")
            page.locator("form button.primary").click()
            click("finance")
            click("tab:Opening balances")
            click("historyImport")
            page.set_input_files(
                "#historyUpload",
                dict(
                    name="journal.csv",
                    mimeType="text/csv",
                    buffer=b"id,day,kind,total,vat,account,debit,credit,memo\nJ1,2024-01-02,journal,10,0,1000,10,,Capital\nJ1,2024-01-02,journal,10,0,3000,,10,Capital",
                ),
            )
            page.set_input_files(
                "#closingUpload",
                dict(
                    name="tb.csv",
                    mimeType="text/csv",
                    buffer=b"code,debit,credit\n1000,10,\n3000,,10",
                ),
            )
            page.click("#queueHistory")
            page.click("[data-job-action=step]")
            expect(page.locator("#jobDetail")).to_contain_text("All source closing balances match")
            page.get_by_text("Inspect converted lines and ledger mappings").click()
            expect(page.locator("#mappedHistory")).to_contain_text("Capital")
            page.once("dialog", lambda dialog: dialog.accept())
            page.click("[data-job-action=start]")
            page.click("[data-job-action=step]")
            expect(page.locator("#jobDetail")).to_contain_text("complete")
            self.assertFalse(errors)
            browser.close()

    def test_migration(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=which("chromium"))
            page = browser.new_page(viewport={"width": 390, "height": 844})
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.set_default_timeout(7000)
            page.goto(self.live_server_url)

            def click(dest):
                page.locator(f'[data-go="{dest}"]:visible').first.click()

            click("auth:register")
            page.fill("[name=username]", "migration")
            page.fill("[name=password]", "Example-Secret-739!")
            page.fill("[name=name]", "Hill Station")
            page.locator("form button.primary").click()
            page.locator(".hamburger").click()
            click("finance")
            click("tab:Opening balances")
            click("migrate")

            def upload(sheet, content):
                scope = page.locator(f'details[data-sheet="{sheet}"]')
                scope.locator("summary").click()
                scope.locator("input[type=file]").set_input_files(
                    {"name": sheet + ".csv", "mimeType": "text/csv", "buffer": content.encode()}
                )
                expect(scope.locator("summary")).to_contain_text(sheet + ".csv")
                return scope

            contacts = upload("contacts", "Client,Type,Notes\nHill & Co,customer,skip")
            contacts.locator('[data-field="name"]').select_option("Client")
            contacts.locator("input[type=checkbox]").check()
            upload("bills", "party,reference,due,amount\nHill & Co,OLD-1,2024-01-02,20")
            upload(
                "balances", "Ledger Name,debit,credit\nDebtors,20,\nBank,100,\n2100,,5\n3000,,115"
            )
            page.get_by_text("Match ledgers", exact=True).click()
            page.locator('[data-ledger="Debtors"]').fill("1100")
            expect(page.locator('[data-ledger="Bank"]')).to_have_value("1010")
            page.get_by_text("Preview import", exact=True).click()
            expect(page.locator("#reviewStep")).to_contain_text("Control totals match")
            self.assertTrue(
                page.locator("dialog").evaluate("el => el.scrollWidth <= el.clientWidth")
            )
            page.get_by_text("Confirm import", exact=True).click()
            expect(page.locator("#reviewStep")).to_contain_text("Import complete")
            click("close")
            expect(page.locator(".sheet")).to_contain_text("Recent imports")
            page.locator(".hamburger").click()
            click("registers")
            page.select_option("#registerName", label="VAT summary")
            expect(page.locator(".sheet")).to_contain_text("Imported VAT balances")
            expect(page.locator("tr").filter(has_text="Difference").last).to_contain_text("0.00")
            page.set_viewport_size({"width": 1280, "height": 850})
            click("reports")
            click("tab:Cash flow")
            expect(page.locator("tr").filter(has_text="Imported balances")).to_contain_text(
                "100.00"
            )
            click("tab:Cash forecast")
            expect(page.locator("tr").filter(has_text="Due through")).to_contain_text("20.00")
            expect(page.locator(".bookMetrics")).to_contain_text("100.00")
            self.assertFalse(errors)
            browser.close()

    def test_full_flow(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=which("chromium"))
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on(
                "response",
                lambda response: (
                    errors.append(
                        (
                            response.status,
                            response.request.post_data_json.get("action")
                            if response.request.method == "POST"
                            else response.url,
                        )
                    )
                    if response.status >= 400
                    else None
                ),
            )
            page.set_default_timeout(10000)
            page.goto(self.live_server_url)

            def click(dest):
                page.locator(f'[data-go="{dest}"]:visible').first.click()

            def fill(**data):
                for k, v in data.items():
                    page.locator(f'[name="{k}"]').fill(str(v))

            def submit():
                page.locator("form button.primary").click()
                try:
                    page.locator("form").wait_for(state="detached")
                except Exception:
                    print(errors, page.locator(".error").all_text_contents())
                    raise

            def select(k, index=1):
                page.locator(f'[name="{k}"]').select_option(index=index)

            click("auth:register")
            fill(username="owner", password="Test-long-secure-934!", name="Paper & Ink")
            submit()
            click("contacts")
            for kind in ("customer", "supplier"):
                click("new:party")
                page.select_option("[name=kind]", kind)
                fill(name=kind)
                submit()
            click("inventory")
            click("new:product")
            fill(name="Notebook", sku="N1", price="20.50")
            submit()
            click("purchases")
            click("new:purchase")
            expect(page.locator("dialog h2")).to_have_text("Purchase bill")
            select("party")
            select("product")
            page.select_option("[name=pricing]", value="inclusive")
            fill(reference="A23", qty=100, price="11.30")
            expect(page.locator(".summary")).to_contain_text("Total NPR 1,130.00")
            submit()
            expect(page.locator("dialog h2").filter(has_text="Total NPR 1,130.00")).to_be_visible()
            click("close")
            click("sales")
            click("new:quote")
            select("party")
            for _ in range(2):
                page.fill("#scanSku", "N1")
                page.press("#scanSku", "Enter")
            expect(page.locator("[name=qty]")).to_have_value("2")
            fill(qty=5, discount="2.50")
            submit()
            page.get_by_text("Create invoice", exact=True).click()
            submit()
            expect(page.locator("dialog h2").filter(has_text="Total NPR 113.00")).to_be_visible()
            page.get_by_text("Record receipt", exact=True).click()
            fill(amount=50)
            submit()
            expect(page.locator("dialog")).to_contain_text("Applied to INV-00001")
            click("close")
            click("sales")
            expect(page.locator(".sheet")).to_contain_text("Partial")
            click("operations")
            click("tab:Warehouses")
            click("new:warehouse")
            fill(name="Outlet")
            submit()
            click("new:transfer")
            select("product")
            select("target", 2)
            fill(qty=2)
            submit()
            expect(page.locator("dialog")).to_contain_text("Outlet")
            click("close")
            click("tab:Advances")
            click("new:advance")
            select("party")
            fill(amount=10)
            submit()
            click("close")
            page.get_by_text("Apply", exact=True).click()
            select("invoice")
            fill(amount=10)
            submit()
            expect(page.locator("dialog")).to_contain_text("Applied to INV")
            click("close")
            click("tab:Orders")
            click("new:order")
            select("party")
            select("product")
            fill(qty=2)
            submit()
            expect(page.locator(".sheet")).to_contain_text("Pending")
            click("tab:Bank matches")
            click("new:statement")
            day = page.evaluate("S.today")
            page.set_input_files(
                "#bankCSV",
                dict(
                    name="bank.csv",
                    mimeType="text/csv",
                    buffer=f"date,reference,debit,credit\n{day},DEP1,,50".encode(),
                ),
            )
            expect(page.locator("[name=csv]")).to_have_value(
                f"date,reference,debit,credit\n{day},DEP1,,50"
            )
            submit()
            page.get_by_text("Match", exact=True).click()
            select("entry")
            submit()
            expect(page.locator(".sheet")).to_contain_text("Unmatch")
            page.get_by_text("Unmatch", exact=True).click()
            submit()
            page.get_by_text("Group", exact=True).click()
            wrong = page.locator(".matchRow").filter(has_text="ADV-00001").locator("input")
            wrong.check()
            expect(page.locator("form .saving")).to_have_count(0)
            expect(page.locator("#matchTotals")).to_contain_text("Difference 40.00")
            expect(page.locator("form button.primary")).to_be_disabled()
            wrong.uncheck()
            page.locator(".matchRow").filter(has_text="REC-00001").locator("input").check()
            expect(page.locator("form .saving")).to_have_count(0)
            expect(page.locator("#matchTotals")).to_contain_text("Difference 0.00")
            submit()
            page.get_by_text("Unmatch group", exact=True).click()
            expect(page.locator("dialog")).to_contain_text("REC-00001")
            submit()
            click("tab:Projects")
            click("new:project")
            fill(name="Delivery", budget=2000)
            submit()
            expect(page.locator(".sheet")).to_contain_text("Delivery")
            click("tab:Registers")
            click("new:open_shift")
            fill(opening=0)
            submit()
            click("new:close_shift")
            fill(counted=0)
            submit()
            click("banking")
            receipt = page.locator("tbody tr").filter(has_text="REC-00001")
            receipt.get_by_text("Clear", exact=True).click()
            submit()
            click("reports")
            for tab in (
                "General ledger",
                "Cash flow",
                "Aging",
                "Balance sheet",
                "VAT & TDS",
                "Trial balance",
                "Profit & loss",
            ):
                click("tab:" + tab)
                expect(page.locator("tbody").first).to_be_visible()
            expect(page.locator("tbody")).to_contain_text("50.00")
            with page.expect_download() as dl:
                click("csv")
            self.assertIn("Net profit", dl.value.path().read_text())
            click("registers")
            expect(page.locator("#registerBody")).to_contain_text("Difference")
            page.select_option("#registerName", label="VAT summary")
            expect(page.locator("#registerBody")).to_contain_text("Closing credit")
            expect(page.locator("#registerBody tbody").last.locator("tr").last).to_contain_text(
                "0.00"
            )
            page.select_option("#registerName", label="Bank book")
            expect(page.locator("#registerBody")).to_contain_text("REC-00001")
            page.fill("#observedClosing", "50")
            expect(page.locator("#closingDifference")).to_have_text("Balanced")
            page.fill("#observedClosing", "50.01")
            expect(page.locator("#closingDifference")).to_contain_text("0.01")
            with page.expect_download() as dl:
                click("bookCSV")
            self.assertIn("REC-00001", dl.value.path().read_text())
            click("reports")
            for report in ("Aging bands", "Account movements", "Monthly results", "Statements"):
                click("tab:" + report)
                expect(page.locator("tbody").first).to_be_visible()
            page.select_option("#partyFilter", label="customer")
            expect(page.locator("tbody")).to_contain_text("INV-00001")
            click("tab:Reconciliation")
            expect(page.locator(".sheet")).to_contain_text("Balanced")
            click("finance")
            page.set_viewport_size({"width": 390, "height": 850})
            self.assertTrue(
                page.evaluate("""[...document.querySelectorAll('.tabs button')].every(
                el=>el.scrollWidth<=el.clientWidth+1
            ) && document.body.scrollWidth<=390""")
            )
            page.set_viewport_size({"width": 1280, "height": 850})
            click("new:funds")
            page.select_option("[name=purpose]", value="Borrow")
            fill(amount=8000, memo="Working capital")
            submit()
            expect(page.locator("dialog")).to_contain_text("8,000.00")
            click("close")
            click("reports")
            click("tab:Cash flow")
            expect(page.locator("tr").filter(has_text="Financing")).to_contain_text("8,000.00")
            click("finance")
            click("tab:Schedules")
            click("new:schedule")
            page.select_option("[name=debit]", value="5300")
            page.select_option("[name=credit]", value="1010")
            fill(months=2, total=100, memo="Monthly costs")
            submit()
            page.get_by_text("Post", exact=True).click()
            submit()
            expect(page.locator("dialog h2").filter(has_text="Total NPR 50.00")).to_be_visible()
            click("close")
            click("tab:Credit limits")
            page.get_by_text("Edit limit", exact=True).click()
            fill(limit=2000)
            submit()
            expect(page.locator(".sheet")).to_contain_text("2,000.00")
            click("tab:Opening balances")
            click("openingCsv")
            page.fill("#openingText", "code,debit,credit\n1010,100,\n3000,,90")
            click("loadOpening")
            expect(page.locator(".error")).to_contain_text("must match")
            page.fill("#openingText", "code,debit,credit\n1010,100,\n3000,,100")
            click("loadOpening")
            expect(page.locator(".summary")).to_contain_text("100.00")
            submit()
            expect(page.locator("dialog")).to_contain_text("Opening balances")
            click("close")
            click("tab:Closing")
            expect(page.locator(".sheet")).to_contain_text("Retained earnings")
            click("resources")
            click("new:employee")
            fill(name="Worker", department="Sales", code="A1", salary=35000)
            submit()
            click("tab:Attendance")
            click("new:attendance")
            select("employee")
            fill(overtime=90)
            submit()
            expect(page.locator(".sheet")).to_contain_text("Present")
            click("tab:Employees")
            click("new:pay_run")
            page.fill("[name=period]", "2024-01")
            page.check("#salaryList input[type=checkbox]")
            page.fill("#salaryList .tds", "100")
            expect(page.locator("#payTotal")).to_contain_text("34,900.00")
            submit()
            expect(page.locator("dialog")).to_contain_text("SAL-")
            click("close")
            page.get_by_text("Pay salary", exact=True).click()
            page.select_option("[name=calendar]", "BS")
            page.get_by_text("Attendance and additional earnings", exact=True).click()
            page.select_option("[name=use_attendance]", "yes")
            fill(hour_rate=200)
            page.get_by_text("SSF, PF and CIT contributions", exact=True).click()
            fill(PF_employee=10)
            expect(page.locator(".summary")).to_contain_text("31,770.00")
            submit()
            expect(page.locator("dialog h2").filter(has_text="Total NPR 35,300.00")).to_be_visible()
            expect(page.locator("dialog")).to_contain_text("Take-home pay")
            click("close")
            click("tab:Assets")
            click("new:asset")
            fill(memo="Vehicle", amount=100000)
            submit()
            expect(
                page.locator("dialog h2").filter(has_text="Total NPR 100,000.00")
            ).to_be_visible()
            click("close")
            click("tab:Budgets")
            click("new:budget")
            select("account")
            fill(amount=1000)
            submit()
            expect(page.locator(".sheet")).to_contain_text("1,000.00")
            for name in ("expenses", "inventory", "accounting", "audit", "settings", "dashboard"):
                click(name)
                expect(page.locator("h1")).to_be_visible()
            page.set_viewport_size({"width": 390, "height": 850})
            self.assertTrue(page.evaluate("document.body.scrollWidth<=390"))
            click("new:pick")
            click("new:expense")
            select("account")
            page.select_option("[name=pricing]", value="inclusive")
            fill(amount=113, memo="Transport", reference="X1", tds_rate="1.5")
            expect(page.locator(".summary")).to_contain_text("Net transfer NPR 111.50")
            submit()
            expect(page.locator("dialog h2").filter(has_text="Total NPR 113.00")).to_be_visible()
            expect(page.locator("dialog")).to_contain_text("TDS 1.5% on NPR 100.00")
            click("close")
            click("profile")
            click("logout")
            expect(page.locator("h1")).to_have_text("Sign in")
            self.assertEqual(errors, [])
            browser.close()

    def test_interruption_and_lost_response(self):
        import os
        import signal
        from uuid import uuid4

        from django.contrib.auth.models import User

        from .engine import create_company
        from .models import Document

        password = uuid4().hex
        user = User.objects.create_user("recover", password=password)
        create_company(user, {"name": "Recovery"})
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=which("chromium"))
            ctx = browser.new_context()
            page = ctx.new_page()
            page.set_default_timeout(10000)
            page.goto(self.live_server_url)
            page.fill("[name=username]", user.username)
            page.fill("[name=password]", password)
            page.click("form button.primary")
            page.click('[data-go="expenses"]')
            page.click('[data-go="new:expense"]')
            page.select_option("[name=account]", value="5300")
            page.fill("[name=amount]", "348.75")
            page.fill("[name=memo]", "Recovered warehouse rent")
            expect(page.locator(".saving")).to_have_text("Draft saved")
            self.assertEqual(page.evaluate("S.docs.length"), 0)
            page.wait_for_function(
                "Object.keys(localStorage).some(k=>k.startsWith('khata.v1.')&&!k.endsWith('.place'))"
            )
            self.assertNotIn(
                "Recovered warehouse rent", page.evaluate("JSON.stringify(localStorage)")
            )
            # Kill only the disposable Chromium we launched. Start again without local storage.
            proc = browser.new_browser_cdp_session().send("SystemInfo.getProcessInfo")[
                "processInfo"
            ]
            pid = next(row["id"] for row in proc if row["type"] == "browser")
            os.kill(pid, signal.SIGKILL)
            browser = playwright.chromium.launch(executable_path=which("chromium"))
            ctx = browser.new_context()
            page = ctx.new_page()
            page.set_default_timeout(10000)
            page.goto(self.live_server_url)
            page.fill("[name=username]", user.username)
            page.fill("[name=password]", password)
            page.click("form button.primary")
            expect(page.locator("h1")).to_have_text("Expenses")
            page.get_by_text("Resume", exact=True).click()
            expect(page.locator("[name=memo]")).to_have_value("Recovered warehouse rent")
            expect(page.locator("[name=amount]")).to_have_value("348.75")
            expect(page.locator("[name=account]")).to_have_value("5300")

            def lose_reply(route):
                if route.request.post_data_json["action"] == "expense":
                    response = route.fetch()
                    self.assertEqual(response.status, 200)
                    route.abort()
                else:
                    route.continue_()

            page.route("**/api/", lose_reply)
            page.click("form button.primary")
            expect(page.locator(".error")).not_to_be_empty()
            page.reload()
            expect(page.locator(".sheet")).to_contain_text("Recovered warehouse rent")
            expect(page.locator("#toast")).to_contain_text("Already posted")
            page.click('[data-go="drafts"]')
            expect(page.locator("dialog")).to_contain_text("All caught up")
            browser.close()
        self.assertEqual(Document.objects.count(), 1)
        self.assertEqual(Document.objects.get().total, 34875)

    def test_control_desk(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=which("chromium"))
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.set_default_timeout(8000)
            page.goto(self.live_server_url)

            def click(dest):
                page.locator(f'[data-go="{dest}"]:visible').first.click()

            def fill(**data):
                for k, v in data.items():
                    page.fill(f'form [name="{k}"]', str(v))

            def submit():
                page.locator("form button.primary").click()
                page.locator("#modal").wait_for(state="hidden")

            click("auth:register")
            fill(username="controls", password="Example-Secret-739!", name="Branch")
            submit()
            click("controls")
            for tab in ["Requests", "Planning", "Access", "Staff", "Branches"]:
                click("tab:" + tab)
            click("combine")
            expect(page.locator("#combined")).to_contain_text("Cash runway")
            click("saveWorksheet")
            fill(title="Branch review")
            submit()
            page.locator("[name=savedBranch]").select_option(index=1)
            click("openWorksheet")
            expect(page.locator("#combined")).to_contain_text("Saved · Branch review")
            click("tab:Staff")
            click("new:fund_policy:")
            page.select_option("form [name=fund]", "PF")
            fill(worker=5, business=5, cap=20000, reference="Internal PF policy")
            submit()
            expect(page.locator(".sheet")).to_contain_text("Internal PF policy")
            click("tab:Policies")
            click("new:series:")
            fill(name="Cash", prefix="CS", start=7)
            submit()
            expect(page.locator(".sheet")).to_contain_text("CS")
            page.keyboard.press("Alt+j")
            page.locator("[name=series]").select_option(index=1)
            fill(memo="New petty cash")
            page.once("dialog", lambda dialog: dialog.accept("1000\t100\t\n3000\t\t100"))
            click("pasteJournal")
            page.locator("form button.primary").click()
            expect(page.locator("#modal")).to_contain_text("J-CS-00007")
            page.get_by_text("Duplicate journal", exact=True).click()
            expect(page.locator("form .summary")).to_contain_text("100.00")
            click("close")
            click("controls")
            click("tab:Closing")
            click("new:valuation:")
            page.select_option("[name=method]", "provision")
            fill(rate=10, memo="Review")
            click("previewAdjustment")
            expect(page.locator("#adjustPreview")).to_contain_text("Already at target")
            click("close")
            click("tab:Tax review")
            page.fill("[name=pools]", "Equipment,12500,10,100")
            click("fiscalReview:pools")
            expect(page.locator("#fiscalResult")).to_contain_text("11,250.00")
            click("inventory")
            click("new:product")
            fill(name="Bag", sku="A1", price=20, units="Case=6", buy=2, free=1)
            submit()
            click("billing")
            page.keyboard.press("F2")
            page.fill("#scanSku", "A1")
            page.press("#scanSku", "Enter")
            page.select_option("[name=pack]", "Case")
            expect(page.locator("[name=price]")).to_have_value("120.00")
            page.select_option("[name=promotion]", "yes")
            click("hold")
            page.locator("#modal").wait_for(state="hidden")
            click("drafts")
            page.locator(".draftrow").filter(has_text="POS").get_by_text("Resume").click()
            expect(page.locator("[name=pack]")).to_have_value("Case")
            expect(page.locator("[name=promotion]")).to_have_value("yes")
            self.assertFalse(errors)
            browser.close()
