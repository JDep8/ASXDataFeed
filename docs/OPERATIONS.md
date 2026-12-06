# DailyBars operations runbook

## Resuming development

Start from [main](https://github.com/JDep8/ASXDataFeed/tree/main).
The [API contract](API.md), [field dictionary](API-FIELDS.md),
[data-source checklist](DATA_SOURCES_CHECKLIST.md) and
[Postman suites](../postman/README.md) describe the current v1 interface and
remaining source setup. For the external developer ZIP, package API.md, API-FIELDS.md,
API-USE-CASES.md, README.external.md and the two DailyBars.external Postman JSON
files. Run `python scripts/build-api-pack.py` after client documentation changes.
The build checks permitted ZIP members, internal references, and blank
exported authentication values.

| Module under src/asx_data_feed | Responsibility |
| --- | --- |
| config.py, cli.py | Process environment overrides .env. CLI initializes storage, serves the app, runs scheduled work and backups. |
| api.py, returns.py | Authentication, response assembly, calendar anniversaries and split adjustments. |
| db.py, models.py | Bar validation, schema initialization, listing metadata and price persistence. |
| warehouse.py | Durable jobs, coverage, request history, quota reservations and leases. |
| market_sync.py | Sydney session selection, missed-day recovery, price repairs, cache expiry and backfill. |
| enrichment.py, public_data.py | Independent provider enrichment, normalized financial ratios, macro datasets, cache status and storage coverage. |
| import_research.py | Evidence-backed local imports for holdings, issuer data and regulatory extracts. |
| providers/ | EODHD pricing, listing and corporate actions, Quova dividend announcements, and isolated synthetic fixtures. |
| dashboard.py | HTML monitoring from stored provider checks, source failures, worker heartbeat, session, backup and queue state. |

Requests use cached data. Snapshot requests record demand and queue missing
coverage through at least the ten-year anniversary even for a shorter display
range. The worker claims jobs with a 15-minute lease. Interrupted jobs become
eligible again after expiry. Failures back off, and quota deferrals wait 15
minutes. A quota-limited franking batch stops more franking claims for that
worker cycle. Session retries use a 45-minute interval and revisit older unresolved
days after 24 hours. Weekend handling uses weekdays, so holidays can temporarily
show stale prices. Compare each instrument's as_of with the market session.

Snapshot checks use one hour for past dividends, 24 hours for Quova, listings
and splits, and 90 seconds for requested delayed quotes. EODHD reserves 100
daily calls during regular work and 1,000 during backfill. Quova reserves the
worst-case credit cost before each request and releases unused credits when
an authoritative billed count is returned. A timed-out request keeps its
reservation. The worker uses the greater of tracked monthly and rolling
usage for its budget check. The production ceiling is 5,000 configured
credits within the verified included allowance at closeout. Recheck the
entitlement before raising that setting or after a billing-plan change.
The default remains 2,000 for fresh installs.
Provider and routing administration are at https://eodhd.com/ and
https://dash.cloudflare.com/. Domain registration is managed in VentraIP VIPcontrol.

## Restart and release checks

Both Windows services use Automatic startup. The API runs as LocalService;
Windows recovery restarts it after 10 and 30 seconds. The tunnel connector runs
as LocalSystem and has a 20-second recovery action. The last configured
recovery action repeats after subsequent process failures. The three managed
ingestion and backup tasks run as LocalService; the daily maintenance task runs
as LocalSystem. The market worker runs every five minutes and has an AtStartup
trigger; daily ingestion and backup use StartWhenAvailable so a missed schedule
can run when the computer is available again. The three managed task actions
retry failures three times at five-minute intervals. An interactive login is
unnecessary.

After installing or updating tasks, use elevated PowerShell to run
`scripts/register-market-tasks.ps1` and then
`scripts/register-daily-maintenance.ps1`; both stop if they are not elevated.
The maintenance registration also configures the Windows Update schedule and
moves the Sunday backup trigger to 05:00. After a reboot, run
`scripts/verify-startup.ps1`. It checks service startup modes, scheduled task
presence/state and key trigger times, the Windows Update policy, local health,
and the updated dashboard. Allow
one worker cycle and confirm its heartbeat advances. Run the external Postman
suite with service credentials to validate authentication; an unauthenticated
denial only checks the gateway.

### Daily Windows maintenance

Run `scripts/register-daily-maintenance.ps1` from elevated PowerShell to set
Windows Update to download automatically and schedule daily installation at
03:00 Windows local time. The same script registers
`ASXDataFeed Daily Maintenance`: Windows Update installs at 03:00; the task
checks at 04:05, waits while Windows servicing or the database backup is
active, and requests a graceful restart once those operations are idle. It
checks every 60 seconds until 08:00, then skips the restart if work is still
active. An at-startup check detects an
update-driven reboot after 03:00 and avoids a second restart. The backup task
is scheduled for Sunday at 05:00, after the installation window; the maintenance
check also defers while the market worker, daily ingestion, or backup task is
running. A new task starting during the 60-second shutdown countdown cancels
the restart and is checked again. Windows Update may take longer than the normal
restart window when a larger update is installing; the script does not
interrupt servicing. The fallback window closes at 08:00 to avoid restarting
during normal daytime API use.

The schedule follows the Windows time zone (`AUS Eastern Standard Time`) and
adjusts for daylight saving. The 03:00 update cycle is before that day's
00:00 UTC data-quota reset; the restart itself makes no provider requests, and
the worker's quota controls continue to govern any queued work it resumes on
startup. The daily market ingestion remains at 16:30 local time.

Automatic startup and recovery reduce normal restart failures, but cannot
guarantee service during power loss, operating-system failure, disk exhaustion,
or upstream data/network outages. Independent jobs record failures and retry
without stopping unrelated API sections.

The production database is data/asx_real.db. The backup command keeps four
verified copies in data/backups. For disk-loss recovery, copy a completed
backup to separate protected storage and preserve configuration in a secret
store. Git contains neither credentials nor the database.

Before deploying, run Ruff, pytest, pip check, and pip-audit in the project
virtual environment. `pip-audit --skip-editable` audits installed dependencies;
the local project itself is not a package on the public package index.
Restart ASXDataFeedService after API changes. Scheduled processes pick up code
on their next run. Check both Postman suites for live data, then compare the
local commit with origin/main. To roll back a release, restore the last known
working code and dependencies, checking database compatibility before restart.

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
2. From elevated PowerShell, run scripts/register-service.ps1 with -WinSWExecutable pointing to the verified local WinSW binary. Run scripts/register-market-tasks.ps1 for live ingestion and backup, then scripts/register-daily-maintenance.ps1 for Windows updates and guarded restarts. Ensure the configured service accounts can read the app files and write to data and logs.
3. On a replacement host, attach the intended connector through the Cloudflare dashboard after checking for an already installed connector. The published hostname goes to the loopback origin and is protected by its service-auth policy. Keep the connector credentials on the server.
4. Verify services, tasks, local health, dashboard, and a real symbol. From another network, run the external Postman suite with the app credentials.

```powershell
Get-Service ASXDataFeedService,Cloudflared | Select-Object Name,Status,StartType
Get-ScheduledTask -TaskName 'ASXDataFeed Market Worker','ASXDataFeed Daily Ingestion','ASXDataFeed Database Backup','ASXDataFeed Daily Maintenance' | Select-Object TaskName,State
sc.exe qfailure ASXDataFeedService
sc.exe qfailure Cloudflared
Invoke-RestMethod http://127.0.0.1:8000/health
.\scripts\verify-startup.ps1
.\.venv\Scripts\python.exe -m pytest -q
```

## Ingestion

| Task | Schedule and function |
| --- | --- |
| ASXDataFeed Daily Ingestion | 16:30 Windows local time. Keep the Windows host on Sydney time. Bulk ASX prices and corporate actions, with missed-session reconciliation. |
| ASXDataFeed Market Worker | Every five minutes. Market checks, queued history and stale requested sections. Jobs persist in SQLite. |
| ASXDataFeed Database Backup | Sunday 05:00 Windows local time. Uses the SQLite backup facility and checks integrity. |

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


## Australian market reference maintenance

The production closeout and remaining data limits are recorded in the
[Australian market design](AUSTRALIAN-MARKET-DESIGN.md). Import the approved
monthly classification snapshot and verified listing changes locally. Keep
automation disabled unless the source agreement permits polling. A new
evidence-backed corporate action is effective at its recorded date. Preserve
existing archived bars when a listing becomes inactive.

After an interrupted worker run, let the durable 15-minute lease expire
before retrying an in-progress job. Inspect `/v1/refresh-status` and the
worker logs for window limits and unresolved inputs. A completed archive
job can legitimately have zero valid bars. A failed historical dividend
lookup is retained for a later retry. Stored credits remain available
through the API while fresh lookups wait.
