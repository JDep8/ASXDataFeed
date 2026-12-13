# ASXDataFeed VPS migration backlog

This is the resumable checklist for moving the current Windows production
service to a private Linux deployment. It contains no host address, credentials,
private-key material, database, or tunnel token. Windows remains the production
writer and public service until a separately approved cutover.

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
  Windows remains the production writer and current public service.
- An off-server backup destination has not been selected, so disaster recovery
  is incomplete. The verified backup currently resides on the VPS only.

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
| [~] | Complete backup retention and off-server recovery using an existing destination. | On-host verified backup passes; an existing off-server destination and restore drill remain outstanding. |
| [~] | Prepare controlled Cloudflare Tunnel cutover and rollback. | Rollback steps are documented; cutover awaits explicit approval and single-writer transfer. |
| [ ] | Obtain approval, cut over, monitor, and verify unattended reboot recovery. | Public API, Access, dashboard, scheduled jobs, freshness, backups, and rollback are verified. |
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

1. Select an existing off-server backup destination. No destination or
   additional storage service has been configured or purchased.
2. Give explicit approval before production cutover, Windows writer shutdown,
   Cloudflare connector/route changes, or unattended reboot testing.

## Approval gates

Explicit approval is required before stopping the Windows API/worker, switching
the production Cloudflare Tunnel route or connector, deleting data, adding
firewall exposure, or incurring cost. Windows remains the production database
of record until cutover is approved and verified.
