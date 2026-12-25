"""Replace a lost authenticator at a trusted local console without disabling MFA."""

from getpass import getpass

import pyotp
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from books.models import AuthFactor, Device, Event, Membership
from books.security import valid, vault


def enroll(secret):
    # Keep the setup key off redirected stdout, application logs and shell history.
    try:
        with open("/dev/tty", "w") as terminal:
            terminal.write(f"Add this key to the replacement authenticator now\n{secret}\n")
            terminal.flush()
            return getpass("New six-digit code: ", stream=terminal)
    except OSError:
        raise CommandError("Use a private interactive terminal.")


class Command(BaseCommand):
    help = "Recover an active MFA user at a trusted console. Verify identity before proceeding."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--reason", required=True)

    def handle(self, username, reason, **kwargs):
        reason = reason.strip()
        if settings.DEMO or not reason or len(reason) > 160 or not reason.isprintable():
            raise CommandError("Use private mode and provide a short recovery ticket reference.")
        user = User.objects.filter(username=username, is_active=True).first()
        if not user or not user.check_password(getpass("Current password: ")):
            raise CommandError("Check account and password.")
        old = AuthFactor.objects.filter(user=user).first()
        if not old:
            raise CommandError("Enroll through the application first.")
        secret = pyotp.random_base32()
        replacement = AuthFactor(user=user, encrypted=vault().encrypt(secret.encode()), counter=-1)
        if not valid(replacement, enroll(secret)):
            raise CommandError("Invalid code. No changes made. Discard the new key.")
        with transaction.atomic():
            current = User.objects.select_for_update().filter(pk=user.pk, is_active=True).first()
            factor = AuthFactor.objects.select_for_update().filter(user=user).first()
            if (
                not current
                or current.password != user.password
                or not factor
                or factor.pk != old.pk
            ):
                raise CommandError("Account changed. Start again.")
            factor.delete()
            replacement.save()
            Device.objects.filter(user=user, revoked=False).update(revoked=True)
            for cid in (
                Membership.objects.filter(user=user)
                .values_list("company_id", flat=True)
                .order_by("company_id")
            ):
                Event.objects.create(
                    user=user,
                    company_id=cid,
                    message=f"Authenticator replaced at local console · {reason}",
                )
        self.stdout.write("Replaced authenticator and revoked devices. Sign in with the next code.")
