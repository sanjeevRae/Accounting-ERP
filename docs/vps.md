# VPS installation and recovery

Use a private staging host first. These instructions assume a supported Linux VPS with systemd, Docker Engine, Docker Compose v2.24 or later, Python 3, and Caddy installed on the host. The commands assume a trusted administrator with Docker access. Membership of the Docker group is equivalent to root access.

## Plan capacity and access

Start a small pilot with two virtual CPUs, 2–4 GiB RAM and persistent SSD storage. This is an initial sizing suggestion. Measure peak payroll, report and backup load with representative data before committing to an SLA. The example limits web and database containers to 512 MiB each and the imports worker to 384 MiB. Leave memory for the OS, filesystem cache, proxy, builds and recovery. Docker hosts without cgroup enforcement may ignore the limits.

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
docker compose up -d --wait web imports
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

Schedule downtime for incompatible changes. Record the deployed source revision, archive its image, take a verified backup, review the migration plan on staging and inspect the release checklist. Pause imports and stop the imports worker before freezing web writes and backing up. Build the updated web image, run migrations once, then bring web and imports back together. Verify health and reconciliation before reopening access. For an incompatible schema rollback restore the prior code and matched backup in isolation. Reconcile transactions entered after the backup separately. SQLite development files are not automatically imported into PostgreSQL.

## Background imports

The `imports` service uses the web image with no published ports and runs `python manage.py process_imports --watch`. Use the same image, PostgreSQL settings, installation key and schema as the web service. Check with `docker compose ps` and `docker compose logs --tail 40 imports`. Select one company for rehearsal and run [the practice migration](import-examples/README.md). A running service can post previously approved batches automatically. Keep it stopped on restored copies until the owner has reviewed outstanding jobs. Review paused and failed jobs under Migration center. Monitor idle queue age and space for encrypted job files and reports. A large preview can take a company lock for the entire trial replay. Schedule migrations outside trading hours.

Back up the installation key separately. Stop the worker before downgrading. The worker also expires inactive checkpoints. If the service is intentionally off, remember that `python manage.py process_imports` drains all pending checks and authorized postings when invoked. It performs real writes. Do not run it as a read-only health probe.

## Control desk deployment

Use migrations through 0019. During an upgrade pause maintenance and mail timers before stopping writes. Keep mail disabled on restored test copies. Check the queue against provider logs before enabling mail after a production recovery. Ensure `deploy/init.sql` is readable inside the PostgreSQL container (0644 for that SQL file). Keep `.env` at 0600. The database health check connects with the application role. A server with a missing role or an unreadable initialization script should fail the check. If initialization fails, inspect logs and repair the role and ownership with the database administrator before retrying. Preserve any existing database volume.

`KHATA_IDLE_MINUTES` defaults to 30 and accepts 1 through 480. A device is checked on authenticated requests. Require MFA on all dedicated logins, including portal users, after verifying enrollment and recovery.

To enable daily due postings and integrity checks on a Linux systemd host with the repository in /opt/khata, verify the Docker binary path in the service first. Review every schedule flagged Auto and the company interest policies before starting the service. See [the operating guide](closing.md) for the optional SMTP settings, mail timer and restore precautions. Replace installed systemd units when upgrading. Its first run can post overdue installments immediately.

```sh
sudo install -m 644 deploy/khata-maintenance.service deploy/khata-maintenance.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start khata-maintenance.service
sudo systemctl enable --now khata-maintenance.timer
sudo journalctl -u khata-maintenance.service --no-pager
```

The timer runs at 00:30 Kathmandu time. Review any failed service promptly. An error stops the service before subsequent commands. Run `verify_books` independently after correcting an error. A locked period needs accountant review. The verifier takes company locks while reconciling, so use low-traffic hours. Check memory use on a representative book.

### Evidence scanning

To enable ClamAV, install and update a host daemon with a Unix socket at /run/clamav/clamd.ctl. Grant the web service UID 10001 permission to use the socket. Restrict the socket to authorized users. Start with `docker compose -f compose.yaml -f deploy/clamav.yaml up -d` and include both files when recreating web. Check the socket path inside web after each update. Evidence uploads fail closed when the socket is configured but unavailable or the scanner does not report a clean response. Without the override, upload format and size checks run without virus scanning. Test the actual daemon on staging before allowing uploads.

### Event archive and restore drill

Use the backup script matching the running release and schema. The script writes a signed event archive next to the database dump and checks it against current events. Both files are sensitive. The archive uses the deployment key, covers the event records present at export, and can coexist with newer events. A valid archive cannot prove that an attacker with the deployment key has not replaced both the database and archive. Use an independent append-only or retention-locked backup destination, separate credentials and independent monitoring. Retain the deployment key separately. Compare with earlier protected snapshots after an incident.

On a separate staging machine with Docker Compose, matching application image, protected environment file and adequate free space, supply absolute paths to a trusted dump and its event archive.

```sh
bash deploy/restore-drill.sh /secure/khata.dump /secure/khata.dump.events
```

This creates a randomly named isolated Compose project, restores the database, migrates, reconciles, compares the archived events and removes that temporary project and its own volume. The event file is optional for pre-upgrade dumps. Record the elapsed time and verify business totals independently. Physical disaster recovery still needs the actual provider's WAL archive, base backups and a tested recovery point. Daily dumps alone do not provide point-in-time recovery.
