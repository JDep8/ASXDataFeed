# ASXDataFeed VPS migration backlog

This is the resumable checklist for moving the existing production service
from Windows to a private Linux deployment. It deliberately contains no server
address, hostname, private-key material, credentials, database data, or tunnel
token. The public production route and current Windows instance remain the
source of truth until an approved cutover.

## Current discovery record — 10 December 2026

- Repository checked out on `main` at `bec70ae`; worktree was clean.
- Baseline Python suite: 28 tests passed. One Starlette/httpx deprecation
  warning was reported by the installed test stack.
- The application is Python 3.11+ / FastAPI with a SQLite database, a
  `serve` command, `sync-worker`, `sync-market`, and verified `backup` CLI
  commands. `pyproject.toml` lists the runtime dependencies.
- The Windows production database `data/asx_real.db` is approximately
  1.75 GiB. The live database has SQLite sidecar files; a filesystem copy of
  the live `.db` must not be used for migration. Use SQLite's online backup
  API and verify the resulting snapshot before transfer.
- The Windows production API and Cloudflare connector were observed running
  with Automatic startup. Existing task definitions are managed by the
  PowerShell scripts in `scripts/`; current task details are not readable from
  the non-elevated review session.
- The Windows `.env` exists and is ignored by Git. Its contents were not read.
- Added a Linux container image, loopback-only Compose configuration, bounded
  resource controls, health check, rotating container logs, systemd job timers,
  deployment/recovery runbook, and no-overwrite SQLite snapshot/restore tools.
- A consistent online snapshot was created without changing the source DB:
  1,880,780,800 bytes, 10,167,403 EOD rows, 4,548 symbol rows, and
  `PRAGMA quick_check=ok`. SHA-256 and all table counts are in the ignored local
  migration manifest, not this tracked document.
- Post-change Python suite: 32 tests passed. Ruff passed on the new snapshot
  tool and test. The Compose YAML parses locally. Docker is not installed on
  this workstation, so an image build and Docker's own Compose validation remain
  pending on the VPS.
- The user brief reports an Ubuntu 24.04 VPS with Docker, Compose, Python,
  Cloudflared, PostgreSQL, Redis, and available resources. These details have
  not yet been independently verified over SSH. PostgreSQL and Redis are
  reserved for another application and must not be changed.
- SSH access is blocked: the named private-key file was not found in the
  Windows user's `.ssh` directory and the SSH agent has no identities. An
  unauthenticated SSH handshake was attempted; no shell command ran on the VPS.
  The server host-key fingerprint also needs independent confirmation before
  sending the database or environment file.
- No VPS files, containers, firewall rules, PostgreSQL, Redis, Cloudflare
  tunnel, or production services were changed.

## Backlog

| Status | Work item | Acceptance check |
| --- | --- | --- |
| [x] | Review repository, provider/configuration boundaries, Windows services and task scripts. | Linux packaging plan preserves the API and job commands. |
| [x] | Record a passing baseline test run and inspect the production database size without reading `.env`. | 28 tests pass; database size and source location recorded above. |
| [~] | Add a non-root Linux container image and loopback-only Compose deployment. | Files are implemented and YAML-parsed locally; image build and `docker compose config` need Docker on the VPS. |
| [~] | Replace Windows scheduled tasks with Linux systemd timers for the worker, daily market sync and verified database backup. | Timer/service definitions are implemented; systemd schedule validation and runtime checks need Ubuntu. |
| [x] | Create a consistent, integrity-checked migration snapshot and a non-overwriting restore procedure. | Production snapshot integrity, SHA-256, and table counts recorded in its local ignored manifest; original remains unchanged. |
| [ ] | Configure production environment variables on the VPS without placing values in Git or chat. | Required integrations/authentication validate; secret file has restrictive permissions. |
| [ ] | Deploy privately and validate API, dashboard, symbols, prices, financials, research, authentication, schedules and historical coverage. | Tests and approved Postman checks pass against loopback; Windows stays live and authoritative. |
| [ ] | Complete backup retention and off-server recovery using an existing, approved destination. | A backup can be restored off-host; no paid storage or subscription is added. |
| [ ] | Prepare controlled Cloudflare Tunnel cutover and rollback steps. | A single production database is served at a time; no DNS/firewall port exposure is added. |
| [ ] | Obtain explicit approval, cut over, monitor, and verify unattended reboot recovery. | Public API, Access, dashboard, scheduled jobs, data freshness and rollback are verified. |
| [ ] | Decommission Windows production only after separate approval. | No production or tunnel service is stopped before cutover acceptance. |

## Deployment constraints

- Intended application root: `/opt/vc/asxdatafeed`.
- Persist the production SQLite database and backups outside the container.
- Bind the API to host loopback only. The firewall remains SSH-only; do not add
  public API ports or router forwarding.
- Keep the application resource envelope near 0.5 vCPU and 0.5 GiB RAM initially;
  verify peak use while the API and one job run together before tightening it.
- The managed worker, daily ingestion, and backup must share one database file
  and must not overlap themselves. Scheduled work must be restartable and
  quota-aware.
- Preserve Cloudflare Access and the current public API contract. Do not start a
  second connector against a different production database.
- Never include `.env`, database files, backups, logs, service tokens, SSH keys,
  or downloaded licensed data in Git, Postman exports, or generated API packs.
- No extra infrastructure or subscription purchase is authorized.

## Required user input before remote deployment

1. Restore the existing SSH private key at the expected local path or tell the
   operator its filesystem path. Do not paste or upload the private key into
   chat.
2. Independently verify the VPS host-key fingerprint from the provider console
   before authenticating or transferring production files.
3. Select an existing off-server backup destination. No destination or
   additional storage service has been configured.

## Approval gates

Explicit approval is required before stopping the Windows API/worker, switching
the production Cloudflare Tunnel route or connector, deleting any data, adding
firewall exposure, or incurring cost. Until cutover is approved, Windows remains
the only production writer and the production database of record.
