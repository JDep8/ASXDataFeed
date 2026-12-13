# DailyBars server operations

This is the operational record for the authoritative DailyBars service.
Production runs on `VC-PROD-01`; do not use another host or database as the
source of truth.

## Service address and host

- Public API: `https://api.dailybars.com.au`
- Dashboard: `https://api.dailybars.com.au/dashboard` (Cloudflare Access
  protected; public dashboard verification is pending)
- OpenAPI UI: `https://api.dailybars.com.au/docs` (Cloudflare Access protected)
- Server: `VC-PROD-01`, Ubuntu 24.04, public IPv4 `51.161.179.16`
- SSH account: `ubuntu`; host key was verified from the provider console.
- Application directory: `/opt/vc/asxdatafeed`
- Database: `/opt/vc/asxdatafeed/data/asx_real.db`
- Local host binding: `127.0.0.1:8000`, reached publicly only through the
  Cloudflare Tunnel and Access application.

## Runtime and authentication

- The API is the Docker Compose `api` service. Its restart policy is
  `unless-stopped`; Docker is enabled at boot.
- `cloudflared` runs as a systemd service, is enabled at boot, and connects the
  `dailybars-asxdatafeed` tunnel to the loopback API.
- External Postman requests send only `CF-Access-Client-Id` and
  `CF-Access-Client-Secret` headers. Store their values in Postman local
  variables; never add provider keys or secrets to a collection export.
- Provider credentials and `ASX_API_TOKEN` are held in the server `.env` file,
  which is ignored by Git and must remain mode `0600`. Never print or copy its
  values into logs, documentation, or chat.
- A direct Python request to the public health URL returned Cloudflare error
  1010 because the automated client was rejected by browser-signature checks.
  It did not verify the public authenticated path. The Postman request must
  return HTTP 200 before public API verification is considered complete.

## Data and ingestion

- The production store is SQLite at `data/asx_real.db`, mounted persistently
  into the API and worker containers.
- The promoted transfer snapshot passed SHA-256, row-count, and SQLite
  integrity checks: `fd0497ba309c920778b30ebd483e9b4bbb22d04e6673aef413774e6518a159e0`,
  10,177,051 end-of-day price rows, and 4,548 symbol rows. The entire SQLite
  database was transferred; it was not sampled or down-converted.
- The active database currently passes `PRAGMA quick_check=ok`; it contains
  10,177,051 end-of-day rows across 4,548 symbols, with stored dates from
  1958-01-31 through 2026-12-11.
- Linux systemd timers are enabled:
  - `asxdatafeed-worker.timer`: first run two minutes after boot, then every
    five minutes after the prior run completes.
  - `asxdatafeed-market.timer`: daily at 16:30 Australia/Sydney.
  - `asxdatafeed-backup.timer`: Sunday at 05:00 Australia/Sydney.
- Timer jobs use the same database and are configured as one-shot services to
  avoid overlapping copies. The first scheduled daily ingestion run completed
  successfully on 2026-12-13 at 16:30 AEDT. During the final database cutover,
  two worker runs briefly failed while the database file was being promoted;
  the scheduled run at 16:57 AEDT succeeded after promotion completed. The
  service result now reports success. Continue checking the worker timer and
  logs after future deployments.

## Verification record

- Repository tests: 32 passed. One Starlette/httpx deprecation warning was
  emitted by the installed test stack.
- Ruff: all checks passed.
- After database promotion, `/health`, `/v1/symbols`, `/v1/prices/BHP.AU/latest`,
  bounded history, corporate actions, `/v1/returns/BHP.AU`, and
  `/v1/refresh-status` each returned HTTP 200 through the VPS API.
- The API container is healthy and returns HTTP 200 on its loopback health
  check. Cloudflared, Docker, and the scheduled market ingestion are active or
  enabled as expected; the worker's latest scheduled one-shot run succeeded.
- The authenticated public Postman request still needs a successful HTTP 200
  check. Do not treat Cloudflare error 1010 from a scripted health request as
  an API result; Cloudflare returned it before the API authentication path was
  verified.

## Health checks

Run these commands on the server:

```sh
cd /opt/vc/asxdatafeed
docker compose ps
curl --fail http://127.0.0.1:8000/health
systemctl is-active cloudflared
systemctl list-timers --all 'asxdatafeed-*'
systemctl show asxdatafeed-worker.service asxdatafeed-market.service asxdatafeed-backup.service -p Result -p ExecMainStatus
df -h /opt/vc/asxdatafeed
```

The authenticated Postman check should run **Symbol snapshot** against the
public HTTPS base URL. Confirm HTTP 200 and a valid JSON body; do not share
credential values or response data containing private details.

## Backups and recovery

- Verified on-host backups are stored in
  `/opt/vc/asxdatafeed/data/backups/`. The backup command uses SQLite's online
  backup API and checks `PRAGMA quick_check`; the service retains the newest
  four copies.
- The promoted database backup created during cutover is
  `data/backups/asx_real-20261213-160814.db`.
- A one-time compressed recovery copy is in the owner's private Google Drive
  as four ordered `.zip.partNN` files with a `*.parts.json` checksum manifest
  and a database manifest. Concatenate the parts in numeric order, verify the
  archive SHA-256 in the parts manifest, extract it, verify the database
  SHA-256 and table counts in the database manifest, then restore with
  `python3 -m scripts.restore_sqlite_snapshot`. The Drive restore has not yet
  been drilled.
- Scheduled delivery to Google Drive, client-side encryption, and a restore
  drill are not configured. The weekly timer currently protects against
  application-level failure, not loss of the VPS or its volume.
- Never overwrite the production database during restore. Stop the API and
  worker services, restore to a new filename, verify hash/integrity/counts,
  preserve the prior database for rollback, then promote the verified file.

## Updates and rollback

1. Review and merge changes to `main`.
2. On the server, pull with `git pull --ff-only origin main`.
3. Run the documented test suite and `docker compose config --quiet` before
   rebuilding. Do not print `.env` values.
4. Build and recreate the API in a maintenance window:

   ```sh
   cd /opt/vc/asxdatafeed
   docker compose build --pull api
   docker compose up -d --no-deps api
   docker compose ps
   curl --fail http://127.0.0.1:8000/health
   ```

5. Verify the public authenticated Postman requests and dashboard after every
   production change.

Docker, PostgreSQL, Redis, ClipEngine, and Cloudflared share this VPS. Do not
reboot or change their configuration without checking their service state and
planning for their downtime. The ASXDataFeed service itself is configured to
return after a host restart; a full VPS reboot has not yet been tested.
