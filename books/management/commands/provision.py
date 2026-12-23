from getpass import getpass

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from books.engine import create_company


class Command(BaseCommand):
    help = "Create a named user, optionally with a new company, without public registration."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--company")

    def handle(self, username, company, **kwargs):
        if settings.DEMO:
            raise CommandError("Use private mode.")
        if len(username) > 100:
            raise CommandError("Maximum username length is 100.")
        user = User(username=username)
        try:
            user.full_clean(exclude=["password"])
            value = getpass("Password: ")
            validate_password(value, user)
            if len(value) > 256 or getpass("Repeat password: ") != value:
                raise CommandError("Password length or confirmation invalid.")
            user.set_password(value)
            with transaction.atomic():
                user.save()
                if company:
                    create_company(user, {"name": company})
        except (ValueError, ValidationError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write("Account provisioned.")
