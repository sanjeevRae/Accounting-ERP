import csv
from pathlib import Path
from uuid import uuid4

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from books.engine import execute
from books.models import Membership


class Command(BaseCommand):
    help = (
        "Import a CSV of contacts or items as the company owner. Reject the entire file on error."
    )

    def add_arguments(self, parser):
        parser.add_argument("company", type=int)
        parser.add_argument("kind", choices=["party", "product"])
        parser.add_argument("csv_file", type=Path)
        parser.add_argument("--dry-run", action="store_true")

    @transaction.atomic
    def handle(self, company, kind, csv_file, dry_run, **kwargs):
        owner = Membership.objects.filter(company_id=company, role="Owner").first()
        if not owner:
            raise CommandError("No owner for that company.")
        keys = {
            "party": ["name", "kind", "pan", "contact", "address"],
            "product": ["name", "sku", "unit", "price", "stock", "taxable", "reorder"],
        }[kind]
        count = 0
        with csv_file.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames != keys:
                raise CommandError("Required CSV header: " + ",".join(keys))
            for row in reader:
                if None in row or None in row.values():
                    raise CommandError(f"Incorrect column count on line {reader.line_num}")
                if kind == "product" and (
                    row["stock"] not in ("yes", "no") or row["taxable"] not in ("yes", "no", "zero")
                ):
                    raise CommandError(f"Check stock or VAT treatment on line {reader.line_num}")
                try:
                    execute(owner.user, company, {**row, "action": kind, "key": str(uuid4())})
                except (ValueError, IntegrityError) as exc:
                    raise CommandError(f"Line {reader.line_num}: {exc}") from exc
                count += 1
        if dry_run:
            transaction.set_rollback(True)
        self.stdout.write(f"{count} records " + ("validated" if dry_run else "imported"))
