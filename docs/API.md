# DailyBars v1 API

## Authentication

Use https://api.dailybars.com.au from the application backend. Send CF-Access-Client-Id and CF-Access-Client-Secret headers on every request. Keep both in the backend secret store. Cloudflare forwards an assertion whose signature, issuer, audience and expiry DailyBars verifies. The external client needs only the two Cloudflare headers. On HOMESERVER, use http://127.0.0.1:8000 with Authorization: Bearer <ASX_API_TOKEN> on /v1 routes. Provider credentials stay on the server.

```powershell
$headers = @{
  'CF-Access-Client-Id' = $env:DAILYBARS_CF_CLIENT_ID
  'CF-Access-Client-Secret' = $env:DAILYBARS_CF_CLIENT_SECRET
}
Invoke-RestMethod 'https://api.dailybars.com.au/v1/returns/BHP.AU?start=2026-11-01' -Headers $headers
```

## Routes

All are GET. Use exchange-qualified symbols such as BHP.AU, CBA.AU and CSL.AU. Dates use YYYY-MM-DD and stored ingestion timestamps are UTC.

| Route | Contract |
| --- | --- |
| `/health` | Liveness and version. The local endpoint needs no credentials. Test a protected data route separately. |
| `/v1/symbols` | Local inventory in items. Fields include symbol, name, exchange, currency, active, first_date, last_date and price_count. |
| `/v1/returns/{symbol}` | Primary app endpoint. Returns the latest close, reference prices, dividends, listing and freshness. Optional start includes stored trading days through today. Optional include_delayed_quote=true requests a separate delayed observation. |
| `/v1/prices/{symbol}/latest` | Latest stored daily bar. |
| `/v1/prices/{symbol}/history` | Optional inclusive start/end. Limit defaults to 1000, maximum 5000. Returns symbol and items, oldest first. Does not queue backfill. For longer spans, use date windows. |
| `/v1/refresh-status` | Managed-ingestion flag, latest market session, grouped job counts and recent quota records. |
| `/dashboard` | Operations HTML on loopback or via the optional dashboard-specific Cloudflare browser login. |
| `/docs`, `/openapi.json` | Local interactive docs and parameters. Dynamic response bodies are documented here. |

## Snapshot payload

| Field | Meaning |
| --- | --- |
| symbol, symbol_name, listing, exchange, currency, active | Identity. Listing can include country, instrument type, venue and ISIN. |
| as_of, latest_close, latest_quote | Actual latest trading date, raw close and OHLCV bar. A bar includes adjusted_close, dividend, split_ratio, source and ingested_at. |
| symbol_updated_at, latest_price_ingested_at, latest_price_age_days | Symbol metadata update time, bar ingestion time and calendar age of the bar. Use as_of for the market date. |
| first_price_date, price_count, data_source | Stored coverage and provider. |
| periods | 3-, 5-, and 10-year records. Each includes years, target_date and available. Available records have start_date, end_date, start_close, end_close, split_adjusted_start_close, start_adjusted_close and end_adjusted_close. The start is the first stored session from the anniversary through ten days after it. No CAGR is calculated. |
| splits | Observed split dates and ratios. |
| dividends.past | Cash events with date, amount_per_share, payment date and currency when supplied, and matched franking fields where available. For EODHD use these events rather than the daily bar dividend field. |
| dividends.expected | Null until forward data is available, otherwise source and items. Live items represent announced or confirmed events payable today or later. An empty array means no qualifying events were returned. |
| freshness | Per-section checked_at, status, and optional job_id/message. Statuses include ready, stale, pending, failed and not_configured. Stale cached data can still be present. |
| market_snapshot | Nullable bulk fields for the latest bar date. Fields include MarketCapitalization, Beta, ema_50d, ema_200d, hi_250d, lo_250d and avgvol_14d/50d/200d. |
| history | With start, includes start, end, count, items and managed coverage state. Trading bars are oldest first. There is no row limit on this route. |
| reference_history | Managed coverage state when start is omitted. |
| delayed_quote | Present with the delayed option. Can be null while a managed worker fetches it. |

Dividend cash equals units held multiplied by amount_per_share, in the event currency. Use payment_date for cash forecasts and ex_date for eligibility logic. Keep franked_percent and franking_credit_per_share separate from cash and handle missing values.

## Status handling

- 200 means a snapshot is usable. Check history status and individual freshness fields before presenting missing data as complete.
- 202 means the symbol is known with no stored bars yet. Keep the original request parameters and poll again using retry_after_seconds, currently 60 when supplied. Use bounded backoff.
- 401 means the origin rejected authentication. 403 or an Access login response usually indicates a credential or policy issue at the edge. Check status and Content-Type before JSON parsing.
- 404 means unknown symbol or no stored bars in the requested range. The dashboard also returns 404 when its dedicated browser assertion is missing or invalid.
- 422 means invalid parameters. Retry network or 5xx failures with bounded backoff and jitter.

Coverage states are complete, partial, pending and failed. A completed provider check can still leave a newer listing without sufficient history for a reference period. Display available data while missing history is pending.
