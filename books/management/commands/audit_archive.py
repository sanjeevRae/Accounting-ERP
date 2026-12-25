"""Export event records and verify a previously archived prefix against the database."""

import hashlib
import hmac
import json
import sys

from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.utils.crypto import salted_hmac

from books.models import Event


class Command(BaseCommand):
    help = "Write signed event JSON lines to stdout or check a complete earlier export on stdin."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true")

    def handle(self, **options):
        checking = options["check"]
        digest = hashlib.sha256()
        count = 0
        records = Event.objects.order_by("id").values().iterator(chunk_size=500)
        if checking:
            for line in sys.stdin:
                try:
                    obj = json.loads(line)
                except ValueError:
                    raise CommandError("Invalid audit archive.")
                if isinstance(obj, dict) and "signature" in obj:
                    break
                if obj != json.loads(
                    json.dumps(next(records, None), cls=DjangoJSONEncoder)
                ) or not isinstance(obj, dict):
                    raise CommandError(f"Event mismatch at record {count + 1}.")
                count += 1
                digest.update(line.encode())
            else:
                raise CommandError("Missing audit signature.")
            if sys.stdin.readline():
                raise CommandError("Unexpected content after audit signature.")
        else:
            for row in records:
                line = json.dumps(row, cls=DjangoJSONEncoder, sort_keys=True) + "\n"
                self.stdout.write(line)
                digest.update(line.encode())
                count += 1
        sig = salted_hmac("khata-audit-v1", digest.hexdigest(), algorithm="sha256").hexdigest()
        if checking:
            if obj.get("count") != count or not hmac.compare_digest(str(obj["signature"]), sig):
                raise CommandError("Invalid audit signature.")
            self.stdout.write(f"Verified {count} archived events.")
        else:
            self.stdout.write(json.dumps(dict(count=count, signature=sig)))
