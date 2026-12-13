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
- With Windows writes paused, the final SQLite snapshot was created and
  transferred. It is 1,883,017,216 bytes, with 10,177,051 EOD rows and 4,548
  symbol rows. SHA-256
  `fd0497ba309c920778b30ebd483e9b4bbb22d04e6673aef413774e6518a159e0` matches
  on Windows and the VPS. The manifest integrity check passed; restore to a
  fresh VPS path also verified its hash, row counts, and integrity. The prior
  VPS database remains at `data/asx_real-precutover-20261213.db` for rollback.
- The final database is active on the VPS. Seven authenticated routes returned
  HTTP 200 after promotion. The API container runs as UID 10001 with bounded
  CPU/memory, a passing health check, rotating logs, and host binding
  `127.0.0.1:8000` only. The dashboard was verified locally; no public port was
  opened.
- A verified on-host backup of the promoted database completed as
  `data/backups/asx_real-20261213-160814.db`. The final snapshot archive and
  checksum manifests were uploaded to Google Drive in four parts. Drive
  confirms the files are private and unshared. Google-managed encryption at
  rest and HTTPS transfer apply; client-side encryption, scheduled Drive
  uploads, retention, and a Drive restore drill are not configured.
- The worker, daily ingestion, and weekly backup systemd timers are installed
  and enabled. The worker's first run completed successfully. Daily ingestion
  is scheduled for 16:30 Australia/Sydney; verified backup is scheduled Sunday
  at 05:00. The backup timer is active.
- The Windows API service is Stopped/Manual and the Windows Cloudflared service
  remains Running/Automatic. The VPS has cloudflared 2026.12.0 installed but no
  tunnel service/connector. Until the VPS connector is installed and healthy,
  the public hostname still targets the stopped Windows API and is expected to
  be unavailable.
- DNS, tunnel routes, Access policy, and firewall configuration were not
  changed. Public Postman/Access checks and VPS reboot recovery remain pending.

## Backlog

| Status | Work item | Acceptance check |
| --- | --- | --- |
| [x] | Review repository, provider/configuration boundaries, Windows services and task scripts. | Linux packaging preserves the API and job commands. |
| [x] | Record passing test runs and inspect the production database without reading `.env`. | 32 tests pass; database size and snapshot facts recorded above. |
| [x] | Add a non-root Linux container image and loopback-only Compose deployment. | Image builds; Compose validates; API is healthy on loopback with resource limits. |
| [x] | Replace Windows scheduled tasks with Linux systemd timers for worker, daily market sync and verified backup. | Timers are enabled; worker first run succeeded; daily ingestion and backup are scheduled in Sydney time. |
| [x] | Create a consistent migration snapshot and no-overwrite restore procedure. | VPS snapshot hash, restore integrity, and row counts match the local manifest; Windows source remains unchanged. |
| [x] | Configure production environment variables on the VPS without putting values in Git or chat. | Required setting presence checked; `.env` is mode `0600`; no values are documented. |
| [~] | Deploy privately and validate API, dashboard, data, authentication, schedules, and history. | Core routes, dashboard, and bearer auth pass; Cloudflare Access, enrichment refreshes, and full Postman run remain for cutover validation. |
| [~] | Complete backup retention and off-server recovery using an existing destination. | A private, one-time Drive snapshot is uploaded; client-side encryption, scheduled uploads, retention, and a Drive restore drill remain outstanding. |
| [~] | Prepare controlled Cloudflare Tunnel cutover and rollback. | User approved; VPS data and jobs are live. The VPS connector must be installed and verified before stopping the Windows tunnel connector. |
| [ ] | Complete cutover, monitor, and verify unattended reboot recovery. | Public API, Access, dashboard, scheduled jobs, freshness, backups, and rollback are verified. |
| [~] | Retire Windows production after VPS cutover acceptance. | Windows API is Stopped/Manual; keep it available for rollback until public checks pass. |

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
2. Stop the Windows Cloudflared connector immediately before starting the VPS
   connector, so the tunnel does not split requests across hosts. Install the
   VPS connector from Cloudflare's Linux 64-bit page without exposing its token
   in chat. Verify the VPS replica becomes Healthy.
3. Run the public Postman/Access checks, inspect dashboard and data freshness,
   then verify backup and reboot recovery.

## Approval gates

Cutover was explicitly approved in this conversation. The final database is
promoted and Linux jobs are enabled. The Windows API is stopped/Manual; keep its
database and service configuration for rollback until the new public endpoint
and Access policy pass verification. The Windows tunnel remains running only
until the VPS connector is ready to start. Do not delete rollback copies, add
firewall exposure, or incur cost.
