# VPS installation and recovery

Use a private staging host first. These instructions assume a supported Linux VPS with systemd, Docker Engine, Docker Compose v2.24 or later, Python 3, and Caddy installed on the host. The commands assume a trusted administrator with Docker access. Membership of the Docker group is equivalent to root access.

## Plan capacity and access

Start a small pilot with two virtual CPUs, 2–4 GiB RAM and persistent SSD storage. This is an initial sizing suggestion. Measure peak payroll, report and backup load with representative data before committing to an SLA. The example limits web and database containers to 512 MiB each. Leave memory for the OS, filesystem cache, proxy, builds and recovery. Docker hosts without cgroup enforcement may ignore the limits.

Use a dedicated domain and DNS pointing to this host. Allow 80 and 443 for Caddy. Limit SSH to trusted administration networks and use SSH keys. Keep 3001 and 5432 private. Install security updates, synchronize system time for authenticator codes and restrict access to logs, backups, Docker and the checkout. Caddy must be the only trusted proxy on this server.

## First installation

Place the full source tree in /opt/khata. Use a clean directory with no uploaded private data or development database. Replace the example domain, username and company. Generate secrets once on the server.

```sh
cd /opt/khata
python3 deploy/configure.py books.example.com
docker compose config -q
docker compose build web
docker compose up -d --wait db
docker compose run --rm --no-deps web python manage.py migrate --noinput
docker compose run --rm --no-deps web python manage.py provision owner --company 'My business'
docker compose run --rm --no-deps web python manage.py check --deploy
docker compose up -d --wait web
docker compose ps
```

The configuration generator refuses to replace an existing .env file. Back it up in a separate password manager or encrypted vault. Losing KHATA_SECRET_KEY prevents recovery of encrypted drafts and authenticator seeds. Replacing DB_PASSWORD in .env alone does not change an existing PostgreSQL role. Database initialization runs only when the database volume is empty. Inspect the database logs and check the khata database owner if setup is interrupted.

The Compose deployment disables public signup. Run `docker compose run --rm --no-deps web python manage.py provision username` to create a staff login. Then use **Settings → Manage access** as the owner. Ask each user to enroll an authenticator under Settings. Store a protected recovery copy of the enrollment secret. The current version has no self-service MFA recovery.

For mandatory enrollment set `KHATA_REQUIRE_MFA=1` in the server environment file and recreate the web container. Test login and enrollment on a private staging instance. Accounts without an authenticator must enroll before reading company data. Protect the enrollment secret in an approved recovery vault. **Settings → Change password & sign out other devices** keeps the active session and invalidates other sessions.

## HTTPS

For a dedicated host, set KHATA_DOMAIN to the same DNS name in the Caddy systemd service environment, or replace the placeholder in a separate copy of deploy/Caddyfile with the literal name. Supply only the hostname to Caddy. Keep the application secrets private. Merge this site with existing Caddy configuration if other sites are present. Validate the site with `caddy validate --config /etc/caddy/Caddyfile` and reload the service. Caddy terminates TLS, strips untrusted forwarding information for this app and passes the actual peer IP. The example assumes no upstream CDN.

Check that HTTP redirects to HTTPS, a valid certificate is issued, static assets load, a new anonymous session cannot register, and the following returns a successful database-backed health response.

```sh
curl -fsS https://books.example.com/health/
docker compose exec -T web python manage.py verify_books
docker compose exec -T web cat /sys/fs/cgroup/memory.max
docker stats --no-stream
```

On cgroup v2, the supplied web limit should read 536870912 bytes. Django warns about HSTS subdomains and preloading by default. Only set KHATA_HSTS_SUBDOMAINS=1 and KHATA_HSTS_PRELOAD=1 in .env after confirming the long-term HTTPS policy for the entire domain. Never expose the forwarded-header configuration directly to the public network.

## Backup and monitoring

Run `bash deploy/backup.sh` after migration. It creates a mode-restricted PostgreSQL archive in backups/ and validates the archive directory. Archive readability alone does not prove a successful restore. Set up a separate encrypted restic repository with independent credentials. Provide RESTIC_REPOSITORY, RESTIC_PASSWORD_FILE and any required storage credentials via a root-only /etc/khata-backup.env. Install restic on the host, initialize the repository and test it. Without this configuration the script keeps only a local copy. Choose an appropriate retention policy and monitor disk use. The script does not automatically delete archives.

```sh
cd /opt/khata
sudo install -m 644 deploy/khata-backup.service deploy/khata-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start khata-backup.service
sudo systemctl enable --now khata-backup.timer
sudo systemctl list-timers khata-backup.timer
sudo journalctl -u khata-backup.service --no-pager
```

The timer targets 02:15 UTC daily, with up to five minutes of jitter and catch-up on restart. A daily backup can lose up to a day's transactions in a server failure. Add PostgreSQL WAL archiving and point-in-time recovery for tighter recovery objectives. Configure alerts for failed jobs, missing off-site snapshots, low disk, high memory, container restarts, HTTP errors and certificate expiry. Run periodic session cleanup with `docker compose exec -T web python manage.py clearsessions`. Retain sign-in logs according to a reviewed privacy policy.

## Restore drill

Use a **different isolated host or Compose project** with no live users, a fresh PostgreSQL volume, the matching app release, and securely restored secrets. Keep the web service offline. The target database must be empty. Use a trusted archive, and replace the example path below.

```sh
docker compose up -d --wait db
docker compose exec -T db pg_restore --exit-on-error --single-transaction --no-owner --no-privileges -U khata -d khata < /secure/khata.dump
docker compose run --rm --no-deps web python manage.py migrate --check
docker compose run --rm --no-deps web python manage.py verify_books
docker compose run --rm --no-deps web python manage.py shell -c 'from django.contrib.sessions.models import Session; Session.objects.all().delete()'
```

The final command invalidates restored sessions. Compare closed periods, open bills, stock, users, attachments and draft recovery with known reference values. Confirm the cutover plan before routing traffic. Preserve the old database until acceptance. Never use `docker compose down -v` on a server containing business records.

## Upgrade and rollback

Schedule downtime for incompatible changes. Record the deployed source revision, archive its image, take a verified backup, review the migration plan on staging and inspect the release checklist. Stop web writes, build the updated image, run migrations once and bring the web service back. Verify health and reconciliation before reopening access. For an incompatible schema rollback restore the prior code and matched backup in isolation. Reconcile transactions entered after the backup separately. SQLite development files are not automatically imported into PostgreSQL.
