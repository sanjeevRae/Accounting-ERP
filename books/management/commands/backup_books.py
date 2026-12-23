import os
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = "Back up SQLite or PostgreSQL and check the snapshot."

    def handle(self, **kwargs):
        root = Path(settings.BASE_DIR) / "backups"
        root.mkdir(exist_ok=True, mode=0o700)
        if connection.vendor == "postgresql":
            path = root / f"books-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}.dump"
            try:
                with os.fdopen(
                    os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
                ) as out:
                    subprocess.run(
                        [
                            "pg_dump",
                            "-Fc",
                            "--no-owner",
                            "--dbname",
                            connection.settings_dict["NAME"],
                        ],
                        stdout=out,
                        check=True,
                    )
                subprocess.run(
                    ["pg_restore", "--list", str(path)], stdout=subprocess.DEVNULL, check=True
                )
            except (OSError, subprocess.CalledProcessError) as exc:
                raise CommandError(
                    "PostgreSQL backup failed. Check the client tools and connection. Discard any partial snapshot."
                ) from exc
            self.stdout.write(str(path))
            return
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
