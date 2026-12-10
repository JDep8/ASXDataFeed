# Private Linux deployment

This runbook describes the Linux deployment of the existing ASXDataFeed
application. It keeps the HTTP API on host loopback, preserves SQLite as the
system of record, and runs ingestion and backup commands as short-lived
containers. It does not configure Cloudflare or change the active production
route.

## Requirements and files

- Ubuntu 24.04 or compatible systemd Linux host.
- Docker Engine and the Docker Compose plugin, already configured to start at
  boot.
- Existing production environment values and a verified SQLite database
  snapshot. Do not put secrets in Git or the image.
- Deployment files: `Dockerfile`, `compose.yaml`, `deployment/.env.example`,
  and `deployment/systemd/`.

The API and a running job together are bounded to 0.5 CPU and 512 MiB of
container memory. The API is capped at 352 MiB and 0.35 CPU; a job is capped at
160 MiB and 0.15 CPU. Observe peak use before changing these values, especially
while the host performs other workloads.

## First deployment

1. Copy the repository to `/opt/vc/asxdatafeed` without copying Windows
   databases, logs, `.env`, or service executables into the image.
2. Create the persistent data directory and copy the verified database
   snapshot to `/opt/vc/asxdatafeed/data/asx_real.db`. Copy the associated
   manifest beside it for audit. Set ownership to UID/GID `10001` for the
   database and its directory. Do not overwrite an existing database; stop and
   compare it first.
3. Copy `deployment/.env.example` to `.env`. Set the existing production
   values locally, including a strong API bearer token, the provider key, and
   enabled integration settings. Keep the file mode at `0600` and directory
   access limited to the deployment operator. Do not send secrets in chat or
   put them in shell command arguments. Verify the file is ignored by Git.
4. Confirm `ASX_PROVIDER=eodhd`, `ASX_MANAGED_INGESTION=true`, and the required
   integration values are present. Check variable names against
   `src/asx_data_feed/config.py` and the other integration modules; the example
   file has intentionally blank secret values.
5. Build and start only the API:

   ```sh
   cd /opt/vc/asxdatafeed
   docker compose build --pull
   docker compose config --quiet
   docker compose up -d api
   docker compose ps
   curl --fail http://127.0.0.1:8000/health
   ```

   The host port is explicitly bound to `127.0.0.1`. The container listens on
   its private Compose network. Do not change the bind to `0.0.0.0` or add a
   public firewall rule.
6. Run API, dashboard, authentication, symbol history, financial, dividend,
   and data-freshness checks using the existing approved Postman collection
   with the loopback base URL. Do not move or export credentials with the
   collection. Keep the existing Windows deployment authoritative during
   private validation.

## Scheduled operations and restart recovery

The systemd timer files use the host's `Australia/Sydney` timezone for
calendar schedules. The worker starts two minutes after boot and repeats five
minutes after each completion, preventing overlapping copies of itself. Daily
market ingestion runs at 16:30 Sydney time. A verified SQLite backup runs
weekly on Sunday at 05:00 Sydney time. Calendar timers use `Persistent=true`
so missed runs are started after downtime; the worker's boot trigger handles
restart recovery.

After the private API validation, install and enable the timers:

```sh
sudo install -m 0644 deployment/systemd/asxdatafeed-*.service /etc/systemd/system/
sudo install -m 0644 deployment/systemd/asxdatafeed-*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now asxdatafeed-worker.timer asxdatafeed-market.timer asxdatafeed-backup.timer
systemctl list-timers 'asxdatafeed-*'
```

To check recent results:

```sh
systemctl status asxdatafeed-worker.service asxdatafeed-market.service asxdatafeed-backup.service
journalctl -u asxdatafeed-worker.service -u asxdatafeed-market.service -u asxdatafeed-backup.service --since today
docker compose ps
```

Docker's `restart: unless-stopped` brings the API back after a reboot when
Docker starts. The worker timer runs jobs after boot. The daily and weekly
timers catch up if their calendar trigger passed while the host was down.

## Data backup and restore

The application `backup` command uses SQLite's online backup API, runs
`PRAGMA quick_check`, and retains the four newest application backups. Files
are stored under `data/backups/` on the persistent host mount. Monitor free
space; the production database is large and each complete backup needs roughly
the current database size. An on-host backup does not protect against host or
volume loss.

Off-server recovery is not configured until an already-approved destination
is selected. Before the service is considered production-ready, copy encrypted
backups to that existing destination, retain at least one independently
restorable copy, and perform a restore drill. Do not add a paid storage plan
without approval.

For an initial transfer, use `python -m scripts.snapshot_sqlite` against the live
source database. It uses SQLite's online backup API, refuses to overwrite the
destination, runs an integrity check, and writes a JSON manifest with SHA-256
and row counts. Keep the snapshot and manifest out of Git. At restore, verify
the hash against the manifest, run `PRAGMA quick_check`, and compare table row
counts using `python -m scripts.restore_sqlite_snapshot`. It refuses to
overwrite an existing target. Set the restored file's owner to UID/GID 10001
before starting the container. Never copy only the live `.db` file while its
WAL is active.

## Monitoring and rollback

- API liveness: `GET /health` through loopback, plus Docker health status.
- Detailed provider and ingestion status: the existing authenticated
  operations dashboard.
- Jobs: systemd unit result and journal; database backup timestamp and free
  disk space.
- Container logs rotate at 10 MiB with three files per service.

Keep the Windows service, jobs, database, and current Cloudflare connector
running during private validation. Do not run both environments as production
writers or start a second connector for the same tunnel while it points to a
different database. A future cutover requires an approved maintenance window:
pause Windows writers, take a final online snapshot, transfer and verify it,
start VPS writers, move the single tunnel connector/route, then verify API,
Access, dashboard, data freshness, and timers. If checks fail, stop VPS writers,
restore the previous connector and Windows service, and verify the Windows
database remains authoritative. Obtain explicit cutover approval before any of
those production changes.

## Maintenance

Pull reviewed code changes, run the test suite, build the image, validate the
Compose configuration, then recreate the API in a planned window. Do not run
unreviewed package upgrades as part of a reboot. Host security updates remain
under the existing unattended-upgrades policy. PostgreSQL, Redis, their
containers, networks, volumes, and configuration are outside this deployment.
