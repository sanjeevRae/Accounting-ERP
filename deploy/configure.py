"""Generate secrets on the target host. Never replace an existing configuration."""

import argparse
import os
import re
import secrets

parser = argparse.ArgumentParser()
parser.add_argument("domain", help="One DNS hostname, without a scheme or path")
domain = parser.parse_args().domain.lower()
if (
    len(domain) > 253
    or "." not in domain
    or not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in domain.split(".")
    )
):
    parser.error("Invalid DNS hostname")
values = {
    key: secrets.token_urlsafe(64)
    for key in ("KHATA_SECRET_KEY", "DB_PASSWORD", "DB_ADMIN_PASSWORD")
}
values.update(KHATA_HOSTS=domain, KHATA_DOMAIN=domain, KHATA_REQUIRE_MFA="1")
with os.fdopen(os.open(".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
    for key, value in values.items():
        out.write(f"{key}={value}\n")
print("Created private .env. Back it up separately before installing.")
