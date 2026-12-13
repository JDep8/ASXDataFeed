# Production deployment

DailyBars runs on the Ubuntu 24.04 server `VC-PROD-01` at
`51.161.179.16`. The application repository is `/opt/vc/asxdatafeed`. The
public API is `https://api.dailybars.com.au`; the API container binds only to
host loopback and is reached through the Cloudflare Tunnel.

## Runtime layout

- `api`: FastAPI service, Docker restart policy `unless-stopped`, host port
  `127.0.0.1:8000`.
- `worker`: short-lived Compose job, started by systemd every five minutes.
- `market`: daily ingestion job at 16:30 Australia/Sydney.
- `backup`: verified SQLite backup job Sunday at 05:00 Australia/Sydney.
- `cloudflared`: systemd tunnel service, enabled at boot.
- Persistent SQLite database and backups: `data/asx_real.db` and
  `data/backups/`, outside the container.

The API container is limited to 0.35 CPU and 352 MiB memory; each job container
is limited to 0.15 CPU and 160 MiB. Review actual usage before changing limits.
The Docker image runs as UID 10001, is read-only except for temporary storage,
drops Linux capabilities, and rotates its JSON logs.

## Configuration and deployment

The server `.env` is the runtime source for provider credentials, API
configuration, and integration switches. Keep it mode `0600`; it is ignored by
Git and must never be copied into an image, documentation, Postman export, or
chat. Only variable names and non-secret defaults belong in
`deployment/.env.example`.

Pull reviewed changes and deploy them from the server:

```sh
cd /opt/vc/asxdatafeed
git pull --ff-only origin main
docker compose config --quiet
docker compose build --pull api
docker compose up -d --no-deps api
docker compose ps
curl --fail http://127.0.0.1:8000/health
```

Run the repository's test suite before rebuilding. Do not expose port 8000 on a
public interface, add router forwarding, or change the Cloudflare Access
policy as part of an application update.

## Scheduled jobs and restart recovery

Unit definitions live in `deployment/systemd/`. Install or refresh them with:

```sh
cd /opt/vc/asxdatafeed
sudo install -m 0644 deployment/systemd/asxdatafeed-*.service /etc/systemd/system/
sudo install -m 0644 deployment/systemd/asxdatafeed-*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now asxdatafeed-worker.timer asxdatafeed-market.timer asxdatafeed-backup.timer
systemctl list-timers --all 'asxdatafeed-*'
```

Docker, Cloudflared, and all three timers are enabled at boot. The API's Docker
restart policy returns it after a host restart. The worker timer recovers jobs
after boot; calendar timers use `Persistent=true`. A full server reboot has not
yet been tested because PostgreSQL, Redis, and ClipEngine also run on this host.

View results with:

```sh
systemctl show asxdatafeed-worker.service asxdatafeed-market.service asxdatafeed-backup.service -p Result -p ExecMainStatus
journalctl -u asxdatafeed-worker.service -u asxdatafeed-market.service -u asxdatafeed-backup.service --since today
docker compose logs --tail 100 api
```

## Database backup and recovery

The `backup` command takes an online SQLite copy, checks `PRAGMA quick_check`,
and retains the newest four database backups under `data/backups/`. Monitor
free disk space; each full backup is approximately the size of the production
database. The backup timer protects against application-level failure, but
does not protect against loss of this server or its volume.

An additional one-time recovery snapshot is stored privately in the owner's
Google Drive. It is split into four ordered ZIP parts because of the file-size
limit of the transfer tool. The parts manifest contains the archive and part
SHA-256 values; the database manifest records its hash, integrity result, and
table counts. The Drive copy has not been restore-tested, and recurring
off-server upload is not configured.

To restore, first stop the API and worker jobs. Join the ZIP parts in numeric
order, verify the archive hash against the parts manifest, extract the database,
verify the database hash and integrity against its manifest, then use
`python3 -m scripts.restore_sqlite_snapshot` to create a new destination. This
tool refuses to overwrite an existing database. Preserve the current database
for rollback until the replacement passes health, data, and authenticated API
checks. Set the restored file owner to UID 10001 before starting the container.

## External access and monitoring

External clients use HTTPS and Cloudflare Access Service Auth headers. The
Postman collection sends `CF-Access-Client-Id` and
`CF-Access-Client-Secret`; provider keys remain server-side. Run the `Symbol
snapshot` request after deployment and require HTTP 200 before declaring the
public endpoint verified.

The API health route is `GET /health`; the operations dashboard is `/dashboard`.
Check Docker health, systemd timer results, database freshness, and available
disk space during maintenance. Do not print `.env` values or service tokens
while diagnosing failures.

PostgreSQL, Redis, ClipEngine, Docker networking, and their storage volumes are
other services on this host. Check their state before any change or reboot and
plan for their downtime.
