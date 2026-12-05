# DailyBars operations runbook

## Where it runs

- Host and checkout: HOMESERVER, C:/ASXDataFeed/ASXDataFeed
- External API: https://api.dailybars.com.au
- Local dashboard: http://127.0.0.1:8000/dashboard on HOMESERVER
- Optional remote dashboard: https://api.dailybars.com.au/dashboard (Cloudflare browser sign-in)
- Runtime: Python 3.11+, FastAPI/Uvicorn, SQLite in WAL mode
- Windows services: ASXDataFeedService (WinSW) and Cloudflared (tunnel dailybars-asxdatafeed)
- Network path: Cloudflare Access Service Auth -> tunnel -> http://127.0.0.1:8000
- External machine monitoring: authenticated /v1/refresh-status and a real-symbol snapshot

## Setup and recovery

1. Run scripts/install.ps1 from the checkout. Use .env.example as a template. Configure ASX_PROVIDER=eodhd, ASX_MANAGED_INGESTION=true, a dedicated real-data database, loopback binding, the EODHD key and a local ASX bearer token. Configure Quova key/budget and the Access issuer/application audience as applicable. Keep simulation on a separate database and port.
2. From elevated PowerShell, run scripts/register-service.ps1 with -WinSWExecutable pointing to the verified local WinSW binary. Run scripts/register-market-tasks.ps1 for live ingestion and backup. Ensure the configured service accounts can read the app files and write to data and logs.
3. On a replacement host, attach the intended connector through the Cloudflare dashboard after checking for an already installed connector. The published hostname goes to the loopback origin and is protected by its service-auth policy. Keep the connector credentials on the server.
4. Verify services, tasks, local health, dashboard, and a real symbol. From another network, run the external Postman suite with the app credentials.

```powershell
Get-Service ASXDataFeedService,Cloudflared | Select-Object Name,Status,StartType
Get-ScheduledTask -TaskName 'ASXDataFeed*' | Get-ScheduledTaskInfo
Invoke-RestMethod http://127.0.0.1:8000/health
.\.venv\Scripts\python.exe -m pytest -q
```

## Ingestion

| Task | Schedule and function |
| --- | --- |
| ASXDataFeed Daily Ingestion | 19:30 Windows local time. Keep the Windows host on Sydney time. Bulk ASX prices and corporate actions, with missed-session reconciliation. |
| ASXDataFeed Market Worker | Every five minutes. Market checks, queued history and stale requested sections. Jobs persist in SQLite. |
| ASXDataFeed Database Backup | Sunday 04:00 Windows local time. Uses the SQLite backup facility and checks integrity. |

The worker queues demand-ranked history during 23:00–23:54 UTC. An earlier explicit start can queue a deeper backfill. EODHD is tracked against a daily quota and Quova against a monthly quota. The worker defers work if the provider budget is unavailable.

## Troubleshooting and backup

Check the dashboard for last session, worker heartbeat, and provider status. Task logs are logs/market-<command>-<date>.log. The active database is configured by ASX_DATABASE_PATH. The backup command writes under the database parent directory. Restore into a fresh location from a checked backup, while the API is stopped and jobs are paused, then repoint the app, restart and compare the last session and live snapshots. Preserve the original database and its sidecar files during recovery.

A public 403 or login response points to Access. For a public origin error, check the loopback health endpoint, API and connector first. Keep the origin on loopback. Keep credentials, databases, logs, service binaries, generated host configuration and provider responses outside Git. Restart the API after changing startup settings. The task process reads configuration afresh each invocation.


## Optional remote dashboard

Create a separate Cloudflare Access self-hosted application scoped to
`api.dailybars.com.au/dashboard`. Use an Allow policy with only the operator's
exact email and enable the One-time PIN identity provider. Keep the API
hostname's existing service-auth application in place. Save the dashboard
application AUD as ASX_CLOUDFLARE_DASHBOARD_AUDIENCE in the local .env and
restart ASXDataFeedService in elevated PowerShell. The dashboard requires a
signed browser identity for its own audience. The loopback dashboard still works.

Confirm an unauthenticated visit prompts for login, an approved browser login
returns the dashboard, and API service-token calls still work. To disable remote
dashboard access, remove its audience setting and restart the API service.
