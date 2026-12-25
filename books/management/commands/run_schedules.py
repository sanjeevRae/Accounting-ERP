"""Catch up missed installments safely under the normal posting lock."""

from uuid import uuid4

from django.core.exceptions import ObjectDoesNotExist
from django.core.management.base import BaseCommand, CommandError
from django.utils.timezone import localdate

from books.engine import execute
from books.models import Schedule


class Command(BaseCommand):
    help = "Post installments and overdue customer interest enabled by an active owner."

    def handle(self, **options):
        failed = []
        for s in (
            Schedule.objects.filter(automatic__is_active=True, stopped=False, due__lte=localdate())
            .select_related("automatic")
            .order_by("due", "id")
        ):
            try:
                while s.due and s.due <= localdate() and not s.stopped:
                    result = execute(
                        s.automatic,
                        s.company_id,
                        dict(action="installment", key=str(uuid4()), id=s.pk, due=str(s.due)),
                    )
                    self.stdout.write(f"Schedule {s.pk} posted voucher {result['doc']}")
                    s.refresh_from_db()
            except (ValueError, ObjectDoesNotExist) as exc:
                failed.append(f"{s.pk} ({exc})")
        from books.valuation import run_interest

        failed.extend(run_interest())
        if failed:
            raise CommandError("Review schedules " + ", ".join(failed))
