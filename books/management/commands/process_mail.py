from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email

from books.models import MailJob
from books.notifications import deliver, schedule_reminders


class Command(BaseCommand):
    help = "Inspect mail queue. Use --send on the configured production worker."

    def add_arguments(self, parser):
        parser.add_argument("--send", action="store_true")
        parser.add_argument("--reminders", action="store_true")

    def handle(self, **options):
        if not options["send"] or not settings.MAIL_ENABLED:
            self.stdout.write(
                f"Delivery inactive. Queued: {MailJob.objects.filter(state='queued').count()}"
            )
            return
        if not all(
            [
                settings.EMAIL_HOST,
                settings.EMAIL_HOST_USER,
                settings.EMAIL_HOST_PASSWORD,
                settings.DEFAULT_FROM_EMAIL,
            ]
        ):
            raise CommandError(
                "Set authenticated SMTP credentials and sender before enabling delivery."
            )
        validate_email(settings.DEFAULT_FROM_EMAIL)
        if options["reminders"]:
            schedule_reminders()
        failed = deliver(50)
        if failed:
            raise CommandError(f"Review {failed} failed deliveries before any manual resend.")
