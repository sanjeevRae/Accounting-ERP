"""Run explicitly with manage.py test books.browser after installing Playwright."""

from shutil import which

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from playwright.sync_api import expect, sync_playwright


@override_settings(DEMO=False, PRODUCTION=False)
class BrowserTests(StaticLiveServerTestCase):
    def test_full_flow(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=which("chromium"))
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on(
                "response",
                lambda response: errors.append(response.url) if response.status >= 400 else None,
            )
            page.set_default_timeout(4000)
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
            select("party")
            select("product")
            fill(reference="A23", qty=100, price=10)
            submit()
            expect(page.locator("dialog")).to_contain_text("Total NPR 1,130.00")
            click("close")
            click("sales")
            click("new:quote")
            select("party")
            select("product")
            fill(qty=5, discount="2.50")
            submit()
            page.get_by_text("Create invoice", exact=True).click()
            submit()
            expect(page.locator("dialog")).to_contain_text("Total NPR 113.00")
            page.get_by_text("Record receipt", exact=True).click()
            fill(amount=50)
            submit()
            expect(page.locator("dialog")).to_contain_text("Applied to INV-00001")
            click("close")
            click("sales")
            expect(page.locator(".sheet")).to_contain_text("Partial")
            click("banking")
            page.get_by_text("Clear", exact=True).click()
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
            click("resources")
            click("new:employee")
            fill(name="Worker", department="Sales", code="A1", salary=35000)
            submit()
            page.get_by_text("Pay salary", exact=True).click()
            submit()
            expect(page.locator("dialog")).to_contain_text("Total NPR 35,000.00")
            click("close")
            click("tab:Assets")
            click("new:asset")
            fill(memo="Vehicle", amount=100000)
            submit()
            expect(page.locator("dialog")).to_contain_text("Total NPR 100,000.00")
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
            fill(amount=50, memo="Transport")
            submit()
            expect(page.locator("dialog")).to_contain_text("Total NPR 50.00")
            click("close")
            click("profile")
            click("logout")
            expect(page.locator("h1")).to_have_text("Sign in")
            self.assertEqual(errors, [])
            browser.close()
