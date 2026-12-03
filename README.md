# ASXDataFeed

ASXDataFeed is a small, authenticated, read-only end-of-day market data service for a personal Windows laptop. It stores prices in SQLite, exposes them through FastAPI, and calculates 3, 5 and 10-year capital and total-return CAGR.

The default provider is deterministic synthetic data. An EODHD adapter is included but makes no request until you select it and supply your own subscription key. No credentials, database files, logs, or licensed market data belong in this repository.

## Features

- SQLite storage with idempotent price upserts and WAL mode
- Interchangeable simulated and EODHD providers
- Initial 11-year history load and incremental daily refresh
- Latest close, bounded history, symbol inventory and CAGR endpoints
- Constant-time bearer-token comparison and read-only market routes
- Native Windows installation, Task Scheduler and WinSW service scripts
- Unit and API tests that use synthetic data only

## Quick start on Windows

Open PowerShell in the repository and run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\install.ps1
.\.venv\Scripts\asx-data-feed.exe generate-token
```

Paste the generated token into `.env` as `ASX_API_TOKEN`. Keep `.env` private. Then load the synthetic history and start the API:

```powershell
.\.venv\Scripts\asx-data-feed.exe ingest-history
.\.venv\Scripts\asx-data-feed.exe serve
```

The API listens on `127.0.0.1:8000` by default. Test it from the same laptop:

```powershell
$Headers = @{ Authorization = "Bearer YOUR_TOKEN" }
Invoke-RestMethod http://127.0.0.1:8000/v1/symbols -Headers $Headers
Invoke-RestMethod http://127.0.0.1:8000/v1/returns/BHP.AU -Headers $Headers
```

`GET /health` is intentionally unauthenticated for local monitoring. All `/v1` routes require the bearer token. FastAPI documentation is at `/docs`; interactive calls still require authorization.

## API

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Liveness and version |
| `GET /v1/symbols` | Symbols, coverage and row counts |
| `GET /v1/prices/{symbol}/latest` | Most recent daily close/bar |
| `GET /v1/prices/{symbol}/history` | Date-filtered daily bars, maximum 5,000 |
| `GET /v1/returns/{symbol}` | 3, 5 and 10-year capital and total-return CAGR |

The history endpoint accepts optional ISO dates (`start`, `end`) and `limit` query parameters.

### Return methodology

Capital CAGR uses the first close on or just after the period anniversary, corrected by any intervening split ratios, and the latest close. Total-return CAGR uses the provider's split-and-dividend-adjusted close series. The response returns `available: false` when enough history does not exist. Calculations use the actual elapsed day count divided by 365.2425.

Provider fields and corporate-action treatment should be validated against the chosen paid data licence before using results for decisions. The EODHD adapter records split events separately from its fully adjusted close, following the provider's published field methodology.

## EODHD configuration

Review the current EODHD plan, exchange coverage, redistribution terms and field definitions yourself before buying anything. This project does not purchase or activate a subscription.

After obtaining a suitable key, change only the local `.env`:

```dotenv
ASX_PROVIDER=eodhd
EODHD_API_TOKEN=your-private-key
ASX_SYMBOLS=BHP.AU,CBA.AU,CSL.AU
```

Run `ingest-history` once, then `ingest-daily` each trading day. For EODHD, the daily job refreshes the full 11-year window because the provider recalculates historical adjusted closes after new dividends or splits; this keeps total-return results internally consistent. Provider errors do not expose the API key.

## Windows automation

Register the daily ingestion task at 19:30 local Windows time:

```powershell
Start-Process powershell -Verb RunAs -ArgumentList '-File', '.\scripts\register-tasks.ps1'
```

Use `-WhatIf` first if you want to preview the task registration. The task is configured to run missed starts and retry failures.

For the API, download WinSW yourself from its official release page, verify the release, then run an elevated PowerShell prompt:

```powershell
.\scripts\register-service.ps1 -WinSWExecutable C:\path\to\WinSW-x64.exe
```

This copies the WinSW binary into the ignored service location, creates an ignored machine-specific XML file, installs an automatic delayed-start service, binds the API to localhost and rolls logs. Remove it with `.\scripts\unregister-service.ps1` from an elevated prompt.

Do not expose Uvicorn directly to the internet or open port 8000 on the router. If remote access is needed, put a separately configured HTTPS tunnel or private VPN in front of the localhost listener and retain bearer authentication.

## Secure operation

- Keep the repository private if possible even though secrets and data are ignored.
- Generate a unique token of at least 24 characters; rotate it if disclosed.
- Grant the service account read/write access only to this project’s `data` and `logs` folders.
- Keep Windows, Python, WinSW and any tunnel client patched.
- Back up the SQLite database while the API is stopped, or use SQLite’s backup facility.
- Never commit `.env`, EODHD responses, the SQLite database or exported price data.
- Bind to `127.0.0.1`; use an authenticated tunnel/VPN for remote access.

## Development

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest --cov=asx_data_feed
```

Tests do not call EODHD and do not require credentials.

## Postman test collection

The [`postman`](postman/) folder contains an importable collection and local environment. Seed four synthetic listing-age scenarios before running it:

```powershell
.\.venv\Scripts\asx-data-feed.exe seed-demo
```

The collection verifies a stock with more than 10 years of data, stocks with 5–10 and 3–5 years, a newly listed stock, and an invalid stock that must return HTTP 404. See [`postman/README.md`](postman/README.md) for setup instructions.
