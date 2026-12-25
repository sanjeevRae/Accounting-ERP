"""Reproducible accountant acceptance report for an isolated or live book."""

import json
from pathlib import Path

from django.core.management import BaseCommand, CommandError

from books.models import Company
from books.validation import compare

from .rehearse_migration import read_file


class Command(BaseCommand):
    help = "Compare a closing trial and period controls to separately prepared CSV files."

    def add_arguments(self, parser):
        parser.add_argument("company", type=int)
        parser.add_argument("start")
        parser.add_argument("end")
        parser.add_argument("trial", type=Path)
        parser.add_argument("controls", type=Path)

    def handle(self, company, start, end, trial, controls, **opts):
        try:
            report = compare(
                Company.objects.get(pk=company),
                dict(
                    start=start,
                    end=end,
                    trial=read_file(trial).decode(),
                    controls=read_file(controls).decode(),
                ),
            )
        except (ValueError, OSError, Company.DoesNotExist) as e:
            raise CommandError(str(e)) from e
        self.stdout.write(json.dumps(report, sort_keys=True))
        if report["differences"]:
            raise CommandError("Resolve all differences before accepting this close.")
