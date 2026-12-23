import random
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.timezone import localdate

from books.engine import create_company, execute


class Command(BaseCommand):
    help = "Create sample data only in the separate demo database."

    @transaction.atomic
    def handle(self, **kwargs):
        if not settings.DEMO:
            raise CommandError("Set KHATA_DEMO=1 first.")
        if User.objects.filter(username="demo").exists():
            return
        user = User.objects.create_user("demo")
        c = create_company(user, dict(name="Himalayan Traders", address="Lalitpur, Nepal"))
        today = localdate()
        rng = random.Random(73)

        def add(action, days=0, **fields):
            return execute(
                user,
                c.id,
                dict(
                    action=action, key=str(uuid4()), day=str(today - timedelta(days=days)), **fields
                ),
            )

        customers = [
            add("party", kind="customer", name=n)["id"]
            for n in [
                "Everest Retail",
                "Pokhara Mart",
                "Kantipur Stores",
                "Summit Enterprises",
                "Valley Foods",
                "Annapurna Co.",
            ]
        ]
        suppliers = [
            add("party", kind="supplier", name=n)["id"]
            for n in ["Bagmati Suppliers", "Nepal Packaging", "Himal Agro"]
        ]
        items = [
            add(
                "product",
                sku=f"HT-0{i + 1}",
                name=name,
                price=price,
                unit="pack",
                stock="yes",
                taxable="yes",
                reorder=100,
            )["id"]
            for i, (name, price) in enumerate(
                [
                    ("Ilam black tea", 680),
                    ("Himalayan coffee", 1200),
                    ("Mustang beans", 450),
                    ("Organic honey", 950),
                ]
            )
        ]
        add(
            "journal",
            370,
            memo="Opening capital",
            lines=[dict(account="1010", debit=1200000), dict(account="3000", credit=1200000)],
        )
        for i in range(12):
            offset = 359 - 30 * i
            bill = add(
                "purchase",
                offset,
                party=suppliers[i % 3],
                due=str(today - timedelta(days=offset - 30)),
                reference=f"PO-{310 + i}",
                lines=[
                    dict(product=p, qty=160, price=rate)
                    for p, rate in zip(items, [310, 600, 210, 450])
                ],
            )
            if i < 11:
                add(
                    "payment",
                    offset - 1,
                    party=suppliers[i % 3],
                    lines=[dict(invoice=bill["doc"], amount=283856)],
                )
            add("expense", offset - 4, account="5300", memo="Warehouse rent", amount=24500)
            add("payroll", offset - 10, memo="Monthly salaries", amount=42000)
            for j in range(7):
                age = offset - 4 * j - 5
                party = customers[(i + j) % 6]
                sku = rng.randrange(4)
                rate = [680, 1200, 450, 950][sku]
                qty = 2 * (rng.randint(12, 23) + i // 2)
                sale = add(
                    "sale",
                    age,
                    party=party,
                    due=str(today - timedelta(days=age - 21)),
                    lines=[dict(product=items[sku], qty=qty, price=rate)],
                )
                lag = 2 if j % 2 == 0 else 24
                if age >= lag:
                    value = rate * qty * 113
                    add(
                        "receipt",
                        age - lag,
                        party=party,
                        lines=[
                            dict(invoice=sale["doc"], amount=f"{value // 100}.{value % 100:02d}")
                        ],
                    )
        add("expense", 1, account="5600", memo="Local delivery", amount=3650, cash="1010")
        add(
            "sale",
            party=customers[0],
            due=str(today + timedelta(days=15)),
            lines=[dict(product=items[0], qty=32, price=680)],
        )
