"""Read-only deployment checks. No passwords, usernames or tokens in the report."""

import json

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.models import Exists, OuterRef

from books.models import AuthFactor, Company, Membership
from books.security import scan


class Command(BaseCommand):
    help = "Review security configuration, owner coverage and enrollment. Exit nonzero on unmet requirements."

    def add_arguments(self, parser):
        parser.add_argument("--report-only", action="store_true")

    def handle(self, report_only, **opts):
        hosts = settings.ALLOWED_HOSTS
        executor = MigrationExecutor(connection)
        active = User.objects.filter(is_active=True, membership__isnull=False).distinct()
        missing = active.filter(~Exists(AuthFactor.objects.filter(user_id=OuterRef("pk")))).count()
        owners = Membership.objects.filter(
            company_id=OuterRef("pk"), role="Owner", user__is_active=True
        )
        orphaned = Company.objects.filter(~Exists(owners)).count()
        scanner = False
        if settings.CLAMD_SOCKET:
            try:
                scan(b"Khata security readiness check")
                scanner = True
            except ValueError:
                pass
        checks = dict(
            private_production=settings.PRODUCTION and not settings.DEMO and not settings.DEBUG,
            explicit_hosts=bool(hosts)
            and all(h and "*" not in h and not h.startswith(".") for h in hosts),
            secure_transport=settings.SECURE_SSL_REDIRECT
            and settings.SECURE_HSTS_SECONDS > 0
            and settings.SESSION_COOKIE_SECURE
            and settings.CSRF_COOKIE_SECURE,
            cookie_protection=settings.SESSION_COOKIE_HTTPONLY and settings.CSRF_COOKIE_HTTPONLY,
            secret_configured=len(settings.SECRET_KEY) >= 50
            and len(set(settings.SECRET_KEY)) >= 5
            and not settings.SECRET_KEY.startswith("django-insecure-"),
            mfa_required=settings.REQUIRE_MFA,
            enrolled=missing == 0,
            company_owners=Company.objects.exists() and orphaned == 0,
            database=connection.vendor == "postgresql",
            migrations=not executor.migration_plan(executor.loader.graph.leaf_nodes()),
            attachment_scanner=scanner,
        )
        self.stdout.write(
            json.dumps(
                dict(checks=checks, users_without_mfa=missing, companies_without_owner=orphaned),
                sort_keys=True,
            )
        )
        if not report_only and not all(checks.values()):
            raise CommandError("Resolve outstanding security checks before live use.")
