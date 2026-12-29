"""Run with python -m books.concurrency against an isolated, file-backed database."""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from uuid import uuid4

import django
from django.conf import settings
from django.core.management import call_command
from django.db import connections
from django.utils.timezone import localdate


def exercise():
    from django.contrib.auth.models import User

    from books.engine import create_company, execute
    from books.models import Document

    user = User.objects.create_user("test-user")
    company = create_company(user, {"name": "Concurrency check"})

    def dispatch(**fields):
        return execute(user, company.id, {"day": str(localdate()), "key": str(uuid4()), **fields})

    def race(fn):
        sync = Barrier(4)

        def worker(i):
            try:
                sync.wait(timeout=10)
                return fn(i)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=4) as pool:
            return list(pool.map(worker, range(4)))

    customer = dispatch(action="party", kind="customer", name="Customer")["id"]
    product = dispatch(action="product", sku="S", unit="hour", name="Service", price=100)["id"]

    def edit_price(i):
        try:
            return dispatch(
                action="edit_product",
                product=product,
                revision=1,
                price=101 + i,
                sku="S",
                name="Service",
                unit="hour",
                stock="no",
                taxable="no",
                tracking="none",
                reorder=0,
                costing="average",
                units="",
                variant="",
                minimum=0,
                mrp=0,
                buy=0,
                free=0,
            )
        except ValueError as exc:
            if "Item changed" not in str(exc):
                raise
            return None

    assert race(edit_price).count(None) == 3
    assert company.product_set.get(pk=product).revision == 2

    def sale(_):
        return dispatch(
            action="sale", party=customer, lines=[dict(product=product, qty=1, price=100)]
        )["doc"]

    invoices = race(sale)
    assert Document.objects.filter(pk__in=invoices).values("number").distinct().count() == 4

    def settle(idx, key):
        try:
            return dispatch(
                action="receipt",
                party=customer,
                key=key,
                lines=[dict(invoice=invoices[idx], amount=100)],
            )["doc"]
        except ValueError as e:
            if "exceeds balance" not in str(e):
                raise
            return None

    requests = race(lambda _: settle(0, str(uuid4())))
    assert requests.count(None) == 3
    replay_key = str(uuid4())
    retries = race(lambda _: settle(1, replay_key))
    assert None not in retries and len(set(retries)) == 1
    assert Document.objects.count() == 6
    dispatch(action="credit_limit", party=customer, limit="300")

    def capped_sale(i):
        try:
            return sale(i)
        except ValueError as e:
            if "Credit limit" not in str(e):
                raise
            return None

    assert race(capped_sale).count(None) == 3
    schedule = dispatch(
        action="schedule",
        start=str(localdate()),
        months=2,
        total=100,
        debit="5300",
        credit="1010",
        memo="Rent",
    )["id"]

    def post_due(i):
        try:
            return dispatch(action="installment", id=schedule, due=str(localdate()))["doc"]
        except ValueError as e:
            if "Schedule changed" not in str(e):
                raise
            return None

    assert race(post_due).count(None) == 3
    from datetime import timedelta

    loan = dispatch(
        action="loan",
        lender="Example",
        reference="L-1",
        memo="Test",
        day=str(localdate() - timedelta(days=1)),
        first_due=str(localdate()),
        months="2",
        annual_rate="12",
        method="emi",
        amount="100",
    )["doc"]

    def repay_once(_):
        try:
            return dispatch(
                action="loan_payment",
                loan=loan,
                installment=1,
                memo="First installment",
                account="5900",
            )["doc"]
        except ValueError as e:
            if "Installment changed" not in str(e):
                raise
            return None

    assert race(repay_once).count(None) == 3

    def pay_once(_):
        try:
            return dispatch(
                action="pos",
                cash="1010",
                split_account="1000",
                split_amount="20",
                payment_ref="race-payment",
                lines=[dict(product=product, qty=1, price=100)],
            )["doc"]
        except ValueError as exc:
            if "Payment reference already posted" not in str(exc):
                raise
            return None

    assert race(pay_once).count(None) == 3
    from books.valuation import calculate

    overdue = dispatch(action="party", kind="customer", name="Overdue")["id"]
    dispatch(
        action="sale",
        party=overdue,
        day=str(localdate() - timedelta(days=2)),
        lines=[dict(product=product, qty=1, price=100)],
    )
    basis = dict(day=str(localdate()), method="provision", rate="5")
    token = calculate(company, basis)["token"]

    def provision_once(_):
        try:
            return dispatch(action="valuation", token=token, memo="Overdue balance", **basis)["doc"]
        except ValueError as exc:
            if "Preview again" not in str(exc):
                raise
            return None

    assert race(provision_once).count(None) == 3
    assert company.document_set.get(kind="accrual").total == 500
    from books.import_jobs import handle, step

    day = str(localdate())
    history = f"id,day,kind,total,vat,account,debit,credit,memo\nM1,{day},journal,10,0,1000,10,,Opening\nM1,{day},journal,10,0,3000,,10,Opening"
    run = handle(
        user,
        dict(
            cid=company.pk,
            action="import_save",
            source="Tigg",
            text=history,
            mode="history",
            key=str(uuid4()),
        ),
    )
    pk = run["id"]
    step(pk)
    report = handle(user, dict(cid=company.pk, action="import_status", id=pk))
    handle(
        user,
        dict(cid=company.pk, action="import_start", id=pk, revision=report["report"]["revision"]),
    )
    race(lambda _: step(pk))
    assert company.sourcevoucher_set.filter(reference="M1").count() == 1
    assert company.importrun_set.get(pk=pk).state == "complete"
    from books.review import desk

    version = desk(company.membership_set.get(user=user), dict(id=invoices[0]))["version"]

    def flag(i):
        try:
            dispatch(
                action="voucher_review",
                id=invoices[0],
                version=version,
                decision="Flag",
                note=f"Check {i}",
            )
            return True
        except ValueError as e:
            if "Review changed" not in str(e):
                raise
            return False

    assert sum(race(flag)) == 1
    from books.periods import revision

    version_id = revision(company)

    def prepare(i):
        try:
            dispatch(
                action="period_decision",
                start=day,
                end=day,
                revision=version_id,
                latest=0,
                stage="Prepare",
                note=f"Review {i}",
                size=4,
            )
            return True
        except ValueError as e:
            if "decision changed" not in str(e):
                raise
            return False

    assert sum(race(prepare)) == 1
    assert company.periodfile_set.count() == 1
    branch = create_company(user, {"name": "Second company"})

    def transfer(i):
        a, b = (company, branch) if i % 2 == 0 else (branch, company)
        return execute(
            user,
            a.pk,
            dict(
                key=str(uuid4()),
                action="branch_transfer",
                day=day,
                peer=b.pk,
                bank="1010",
                peer_bank="1010",
                amount=100,
                reference=f"Wire{i}",
                memo="Opposite directions",
            ),
        )

    assert len({r["branch_pair"] for r in race(transfer)}) == 4
    doc = company.document_set.get(data__branch__reference="WIRE0")

    def repay_transfer(i):
        try:
            return dispatch(
                action="branch_repay",
                original=doc.pk,
                peer=branch.pk,
                bank="1010",
                peer_bank="1010",
                reference=f"Repay{i}",
                memo="Settlement",
            )["doc"]
        except ValueError as exc:
            if "already be settled" not in str(exc):
                raise
            return None

    assert len([x for x in race(repay_transfer) if x]) == 1
    assert branch.document_set.count() == 5
    new_customer = dispatch(action="party", kind="customer", name="New account")["id"]
    dispatch(action="credit_limit", party=new_customer, limit="50")

    def approve_once(_):
        try:
            return dispatch(
                action="sale",
                party=new_customer,
                lines=[dict(product=product, qty=1, price=100)],
                credit_override=dict(
                    party=new_customer,
                    outstanding=0,
                    limit=5000,
                    total=10000,
                    reason="Temporary exception",
                ),
            )
        except ValueError as exc:
            if "Credit exposure changed" not in str(exc):
                raise
            return None

    assert race(approve_once).count(None) == 3
    call_command("verify_books")
    print(
        "Concurrent item edits, numbering, settlement, retries, credit limits, one-time credit exceptions, schedules, loan payments, POS payment references, competing provision adjustments, import workers, competing review decisions, period preparations and paired branch transfers passed."
    )


if __name__ == "__main__":
    os.environ["DJANGO_SETTINGS_MODULE"] = "khata.settings"
    with TemporaryDirectory() as tmp:
        if os.getenv("KHATA_POSTGRES") == "1":
            import psycopg
            from psycopg import sql

            database = "race_" + uuid4().hex
            admin = psycopg.connect(autocommit=True)
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
            settings.DATABASES["default"]["NAME"] = database
        else:
            settings.DATABASES["default"]["NAME"] = Path(tmp) / "race.sqlite3"
        django.setup()
        call_command("migrate", verbosity=0)
        try:
            exercise()
        finally:
            connections.close_all()

            if os.getenv("KHATA_POSTGRES") == "1":
                admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(database)))
                admin.close()
