import time
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from django.utils.timezone import now

from books.import_jobs import step
from books.models import ImportRun


class Command(BaseCommand):
    help = (
        "Validate imports or post explicitly reviewed batches. Restart safely after interruption."
    )

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")

    def handle(self, **options):
        if settings.DEMO:
            raise CommandError("Imports are disabled in the shared demo.")
        while True:
            if options["watch"]:
                close_old_connections()
            ImportRun.objects.filter(
                state__in=["draft", "review", "mismatch", "failed", "paused"],
                updated__lt=now() - timedelta(days=7),
            ).update(encrypted=b"", state="discarded", report={})
            pk = (
                ImportRun.objects.filter(state__in=["checking", "running"])
                .order_by("updated", "id")
                .values_list("id", flat=True)
                .first()
            )
            if pk:
                step(pk)
            elif options["watch"]:
                time.sleep(5)
            else:
                break
