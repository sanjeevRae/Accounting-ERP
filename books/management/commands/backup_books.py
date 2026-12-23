import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = "Make a consistent SQLite snapshot, then check database integrity."

    def handle(self, **kwargs):
        root = Path(settings.BASE_DIR) / "backups"
        root.mkdir(exist_ok=True, mode=0o700)
        prefix = "demo" if settings.DEMO else "books"
        target = root / f"{prefix}-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}.sqlite3"
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        connection.ensure_connection()
        with closing(sqlite3.connect(target)) as db:
            connection.connection.backup(db)
            if (
                db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or db.execute("PRAGMA foreign_key_check").fetchone()
            ):
                raise CommandError("Snapshot failed integrity checks. Do not restore it.")
        self.stdout.write(str(target))
