# ASXDataFeed VPS migration backlog

This is the resumable checklist for moving the current Windows production
service to a private Linux deployment. It contains no host address, credentials,
private-key material, database, or tunnel token. Windows remains the current
public service until the approved cutover is completed.

## Current migration record — 13 December 2026

- Deployment code is on `main` at `075a91f`. The Python suite passes 32 tests;
  the installed test stack reports one Starlette/httpx deprecation warning.
- The application is Python 3.11+ / FastAPI with SQLite and CLI commands for
  serving, ingestion, market refresh, and verified backups.
- Read-only VPS discovery verified Ubuntu 24.04, Australia/Sydney timezone,
  Docker Engine 29.10.1, Compose 5.8.1, six CPUs, 11 GiB RAM, and 78 GiB free
  storage. Docker is enabled at boot. Port 8000 was free before deployment.
- The user verified the VPS ED25519 host fingerprint from the OVH KVM console.
  SSH key authentication works through Windows OpenSSH Agent. No private-key
  contents or passphrase are in this repository.
- PostgreSQL, Redis, and both ClipEngine containers were healthy before
  deployment and were not changed. Their existing loopback ports remain as
  configured.
- Commit `075a91f` was cloned to `/opt/vc/asxdatafeed`. The production `.env`
  was transferred over verified SSH and has mode `0600`; its values were not
  printed or recorded. Required setting presence checks passed.
- A fresh SQLite online snapshot was created on 13 December and transferred.
  It is 1,883,017,216 bytes, with 10,177,051 EOD rows and 4,548 symbol rows.
  The VPS SHA-256 matched the local manifest; snapshot restore integrity and
  table counts passed. The Windows source database was not changed by the
  snapshot.
- After approval for cutover, a newer online snapshot was made from the live
  Windows database and staged separately on the VPS. It is 1,883,017,216 bytes,
  with 10,177,051 EOD rows and 4,548 symbol rows. Its SHA-256 is
  `694c64f896f6bdb16c5a8613052ec975eac0ed318252a8e455d045980ea7e6e0`; local
  and VPS hashes match. The manifest reports `quick_check=ok`; restoring to a
  second filename on the VPS also verified the hash, row counts, and integrity.
  A temporary API container using that restored copy returned HTTP 200 for
  health, symbols, latest price, history, corporate actions, returns, and
  refresh status. The temporary container was removed. The live VPS database
  has not been replaced yet.
- A compressed copy of that verified snapshot and both manifests was uploaded
  to the user's existing Google Drive root in four chunks, each below the
  connector's 100 MiB limit. Drive metadata confirms all six files are private
  and unshared. Google-managed encryption at rest and HTTPS transfer apply;
  client-side encryption and an unattended VPS-to-Drive backup job are not
  configured. The upload is an initial recovery copy, not a recurring backup.
- The Windows source database changed again after the staged snapshot (last write
  observed at 14:23 Australia/Sydney). The staged copy is a verified recovery
  point, not the final cutover database. A fresh snapshot must be made after
  Windows writes are paused.
- The Linux image built on the VPS and `docker compose config --quiet` passed.
  The API container runs as UID 10001 with bounded CPU and memory, rotating
  logs, a passing health check, persistent SQLite data, and host binding
  `127.0.0.1:8000` only.
- Private API checks returned HTTP 200 for health, symbols, latest price,
  history, corporate actions, returns, and refresh status. `BHP.AU` returned
  available 3-, 5-, and 10-year periods, a latest close, and a symbol update
  time. The local-only dashboard rendered HTTP 200. The application's on-host
  SQLite backup completed with integrity verification.
- The systemd unit files passed `systemd-analyze verify`; daily and weekly
  calendar expressions resolve to 16:30 and Sunday 05:00 Australia/Sydney.
  No ASX systemd timers are installed or active yet.
- The VPS API is private validation only. No ingestion worker/timer, Cloudflare
  connector, tunnel route, DNS, firewall, or public API access was enabled.
  Windows remains the current public service and database writer.
- A private one-time recovery copy now exists in Google Drive, but restore from
  Drive has not been drilled and scheduled off-server backups are not configured.
  The Drive connector has a 100 MiB per-file upload cap; the archived snapshot
  is therefore stored as four ordered parts. See the uploaded `*.parts.json`
  manifest for names, sizes, and SHA-256 checksums.
- `cloudflared` 2026.12.0 is installed on the VPS, but no systemd service or
  connector is registered there. The Windows Cloudflared and API services are
  still Running/Automatic. No Cloudflare account configuration was changed.
- Attempting to pause the Windows API from the current non-elevated PowerShell
  was denied by Windows. The service was not stopped or changed; it remains
  Running/Automatic and the public endpoint remains on the Windows host. An
  administrator must perform the short write-pause before the final snapshot.

## Backlog

| Status | Work item | Acceptance check |
| --- | --- | --- |
| [x] | Review repository, provider/configuration boundaries, Windows services and task scripts. | Linux packaging preserves the API and job commands. |
| [x] | Record passing test runs and inspect the production database without reading `.env`. | 32 tests pass; database size and snapshot facts recorded above. |
| [x] | Add a non-root Linux container image and loopback-only Compose deployment. | Image builds; Compose validates; API is healthy on loopback with resource limits. |
| [~] | Replace Windows scheduled tasks with Linux systemd timers for worker, daily market sync and verified backup. | Units and Sydney schedules validate; they remain inactive until cutover to prevent duplicate writers. |
| [x] | Create a consistent migration snapshot and no-overwrite restore procedure. | VPS snapshot hash, restore integrity, and row counts match the local manifest; Windows source remains unchanged. |
| [x] | Configure production environment variables on the VPS without putting values in Git or chat. | Required setting presence checked; `.env` is mode `0600`; no values are documented. |
| [~] | Deploy privately and validate API, dashboard, data, authentication, schedules, and history. | Core routes, dashboard, and bearer auth pass; Cloudflare Access, enrichment refreshes, and full Postman run remain for cutover validation. |
| [~] | Complete backup retention and off-server recovery using an existing destination. | A private, one-time Drive snapshot is uploaded; client-side encryption, scheduled uploads, retention, and a Drive restore drill remain outstanding. |
| [~] | Prepare controlled Cloudflare Tunnel cutover and rollback. | User approved cutover. VPS connector installation and single-writer transfer remain outstanding; Windows is still serving production. |
| [ ] | Complete cutover, monitor, and verify unattended reboot recovery. | Public API, Access, dashboard, scheduled jobs, freshness, backups, and rollback are verified. |
| [ ] | Decommission Windows production only after separate approval. | No Windows production or tunnel service is stopped before cutover acceptance. |

## Deployment constraints

- Application root: `/opt/vc/asxdatafeed`.
- Persist the production SQLite database and backups outside the container.
- Bind the API to host loopback only. Do not add public firewall ports or router
  forwarding.
- Initial application budget is 0.5 CPU and 512 MiB memory. Observe peak use
  while the API and one job run together before tightening limits.
- Worker, daily ingestion, and backup jobs must use the same database and avoid
  overlap. Scheduled jobs must be restartable and quota-aware.
- Preserve Cloudflare Access and the public API contract. Do not start a second
  connector against a different production database.
- Never put `.env`, database files, backups, logs, service tokens, SSH keys, or
  licensed data in Git, Postman exports, or generated API packs.
- No extra infrastructure or subscription purchase is authorized.

## Outstanding user input

1. Configure recurring off-server backup delivery and perform a Drive
   restore drill. No new purchase is authorized.
2. Run the Windows write-pause and final snapshot from an elevated PowerShell.
   Do not promote the staged 14:10 snapshot to the live VPS database.
3. For tunnel cutover, the operator must install the tunnel connector on the VPS
   from Cloudflare's dashboard without exposing the token in chat. The Windows
   connector stays active until the VPS API, data, jobs, and replacement
   connector are ready for a single-writer switch.

## Approval gates

Cutover was explicitly approved in this conversation. Keep the Windows API and
connector available until the staged VPS database and connector are ready; stop
Windows writers before starting VPS ingestion. Do not delete rollback copies,
add firewall exposure, or incur cost. Windows remains the authoritative
production database until the new public endpoint and its access policy pass
verification.
