"""Rehearse source history in a rollback-only transaction on a staging copy."""

import base64
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.management import BaseCommand, CommandError
from django.db import transaction

from books.engine import require
from books.import_jobs import MAX_BYTES, PROFILES, enqueue, validate
from books.models import Company


def read_file(path):
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    require(0 < len(raw) <= MAX_BYTES, "Check source size, maximum 1.5 MB per file.")
    return raw


class Command(BaseCommand):
    help = "Test a vendor export against an independent closing trial balance. All trial postings roll back."

    def add_arguments(self, parser):
        parser.add_argument("company", type=int)
        parser.add_argument("source", choices=sorted(PROFILES))
        parser.add_argument("history", type=Path)
        parser.add_argument("trial", type=Path)
        parser.add_argument("--count", type=int, required=True)

    def handle(self, company, source, history, trial, count, **opts):
        if settings.PRODUCTION or settings.DEMO:
            raise CommandError("Use an isolated private staging copy.")
        try:
            raw = read_file(history)
            expected = read_file(trial)
            fmt = history.suffix.lower().lstrip(".")
            require(fmt in ("csv", "tsv", "xlsx", "xml"), "Use a supported export.")
            payload = dict(
                mode="history",
                source=source,
                format=fmt,
                closing=expected.decode("utf-8-sig"),
                key=str(uuid4()),
            )
            if fmt in ("xlsx", "xml"):
                payload["encoded"] = base64.b64encode(raw).decode()
            else:
                payload["text"] = raw.decode("utf-8-sig")
            with transaction.atomic():
                c = Company.objects.select_for_update().filter(pk=company).first()
                require(c, "Company not found.")
                owner = c.membership_set.filter(role="Owner", user__is_active=True).first()
                require(owner, "Active owner required.")
                run = owner.import_runs.get(pk=enqueue(owner, payload)["id"])
                validate(run)
                report = run.report
                require(
                    report["compared"] and report["accounts"], "Provide a closing trial balance."
                )
                rows = report["vouchers"]
                diffs = [code for code, _, actual, target in report["accounts"] if actual != target]
                require(not diffs, "Closing differences in accounts " + ", ".join(diffs[:25]))
                require(
                    len(rows) == count and count > 0, f"Voucher count differs. Found {len(rows)}."
                )
                evidence = dict(
                    company=c.pk,
                    source=source,
                    history_sha256=hashlib.sha256(raw).hexdigest(),
                    trial_sha256=hashlib.sha256(expected).hexdigest(),
                    vouchers=len(rows),
                    accounts=len(report["accounts"]),
                    first=rows[0][2],
                    last=rows[-1][2],
                    vat_paisa=sum(r[4] for r in rows),
                    mode="rollback",
                )
                transaction.set_rollback(True)
            self.stdout.write(json.dumps(evidence, sort_keys=True))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise CommandError(str(exc)) from exc
