# DailyBars API v1

## Authentication

Use https://api.dailybars.com.au from your application backend. Send CF-Access-Client-Id and CF-Access-Client-Secret on every request. Store both as backend secrets.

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
| `/health` | Liveness and version. Use the same credentials as the other endpoints. |
| `/v1/symbols` | Instrument inventory in items. Fields include symbol, name, exchange, currency, active, first_date, last_date and price_count. |
| `/v1/returns/{symbol}` | Primary app endpoint. Returns the latest close, reference prices, dividends, listing and freshness. Optional start includes stored trading days through today. Optional include_delayed_quote=true requests a separate delayed observation. |
| `/v1/financials/{symbol}?period=annual` | Normalized company profile and annual, half-year, TTM or quarterly income, balance-sheet and cash-flow statements, plus derived ratios. Statement periods are cached and refreshed in the background. |
| `/v1/research/{symbol}` | Cached enrichment sections for profile, corporate actions, market metrics, identifiers, filings, news, research calendars, public datasets and manually imported issuer/fund data. Optional `compare` adds ETF holding overlap when holdings are imported for both symbols. |
| `/v1/prices/{symbol}/latest` | Latest stored daily bar. |
| `/v1/prices/{symbol}/history` | Optional inclusive start/end. Limit defaults to 1000, maximum 5000. Returns symbol and items, oldest first. Does not queue backfill. For longer spans, use date windows. |
| `/v1/refresh-status` | Managed-ingestion flag, latest market session, grouped job counts and recent quota records. |

For a symbol integration, call **Symbol snapshot**, then **Company financials** and **Research and enrichment** when those fields are needed. Each response reports section-level availability and freshness. A request can queue stale data; use its cached values while a section is `pending` or `stale`, and poll later. Unknown mappings and unavailable sections remain explicitly marked rather than inferred.

### Financial statement fields

The financial response contains `symbol`, `profile`, `period`, `statements` (`income`, `balance`, `cash_flow`) and `ratios`. Each statement has its own `status`, optional `source` label, `checked_at`, and optional `data.periods`. A period contains `fiscalYear`, `fiscalPeriod`, `periodEnd`, `currency` and a `values` array of `{lineItem, value}` records. Period selection accepts `annual`, `half`, `ttm` or `quarterly`. Coverage varies by instrument and reporting period. The derived ratios include net debt, debt/equity, cash conversion, dividend payout, interest coverage, margins, year-over-year growth, book value per share and (when dates, currency and share basis align) valuation ratios such as P/E, price/book and free-cash-flow yield. Null means unavailable or not safely comparable.

### Research fields

Each research section carries `status`; populated results can include `data`, an optional `source` label, `checked_at`, and refresh metadata. Sections include `profiles`, `corporate-actions`, `metrics`, `sessions`, `earnings_calendar`, `figi`, `gleif`, `sec`, `news`, `trials`, `asic`, `nport`, `asx_fund`, `emissions`, `ato`, `abs`, `rba`, `commodities`, `issuer_metrics`, and `holdings`. `shorted` explicitly reports `not_integrated`. Sections report `not_configured`, `missing_mapping_or_configuration`, `awaiting_import`, `unavailable`, `pending`, `stale`, `failed` or `ready` where applicable. Imported records retain their `as_of` date. Some public-record and name-based matches are candidates only and are not identity-verified.

## Coverage and operational answers

### 2. Instrument coverage

The configured inventory is the Australian `.AU` listing universe. On 6 December 2026 it contained 2,421 listings: 1,878 common stocks, 486 ETFs, 18 funds, 37 notes and 2 preferred stocks. The price database contained 1,960 symbols at that check. LICs do not have a separate classification here; an LIC may appear under common stock. Other countries and exchanges are not included in the scheduled ingestion.

The scheduled listing inventory contains current listings. Historical prices already stored for a symbol remain queryable if that symbol later leaves the inventory, but DailyBars does not build a complete delisted-symbol catalogue or guarantee that an unobserved delisted symbol can be requested. Renames, mergers and ticker changes are not reconciled into a common security history. A new code is a separate symbol unless the caller or a future mapping feed explicitly connects it.

### 3. Franking completeness

Missing franking data remains `null`; it is never treated as zero or as fully franked. In the local sample checked on 6 December 2026, 67 stored historical dividend events had neither `franked_percent` nor `franking_credit_per_share` in their base records. Eight separately enriched events had `franked_percent` on all eight, while four of those eight lacked `franking_credit_per_share`. Only one of the 67 historical events had a matching enrichment record. This is a small, uneven sample across a few symbols, not an ASX-wide missing-rate estimate. The API cannot currently promise how often franking values will be available for a particular symbol.

### 4. Limits and quotas

| Limit | Current setting |
| --- | --- |
| DailyBars caller requests | No application-level per-client rate limit is currently configured. Authentication and any gateway policy still apply. |
| Daily market-data account | The account dashboard showed 100,000 weighted calls per day; the worker reads the account's current limit at startup. The allowance resets at 00:00 GMT. A whole-market daily bulk request costs 100 calls. |
| Worker reserve | The worker preserves 100 calls during ordinary operation and 1,000 calls during the backfill window. It also caps tracked market-data requests at 300 per minute. |
| Supplemental data budget | Configured at 2,000 credits per month, with a 10-request-per-minute worker cap. The scheduler reserves one quarter of that monthly budget for dividend updates. |

The Dashboard and `/v1/refresh-status` expose tracked usage and queue state. External quotas can change with account plans; the live account limit is read when the worker starts. Shared public datasets can also apply their own limits.

### 5. First history backfill for a new symbol

The worker checks its queue every five minutes. With an empty queue, a new request should be picked up on the next worker cycle, usually within five minutes. The first history job requests the ten-year daily series in one history request; missing past distributions can require a separate request. The project does not yet record a reliable per-symbol completion-time history, so there is no measured completion SLA. Queue depth, response time and quota deferrals can make completion take longer. Until the first bars exist, the API returns `202`; when bars exist but requested history is incomplete, it returns the available data with a partial or pending history status. Poll using `retry_after_seconds` and bounded backoff. Other enrichment sections are queued independently and do not delay the price-history response.

## Snapshot payload

| Field | Meaning |
| --- | --- |
| symbol, symbol_name, listing, exchange, currency, active | Identity. Listing can include country, instrument type, venue and ISIN. |
| as_of, latest_close, latest_quote | Actual latest trading date, raw close and OHLCV bar. A bar includes adjusted_close, dividend, split_ratio, source and ingested_at. |
| symbol_updated_at, latest_price_ingested_at, latest_price_age_days | Symbol metadata update time, bar ingestion time and calendar age of the bar. Use as_of for the market date. |
| first_price_date, price_count, data_source | Stored coverage and a technical data-series label. |
| periods | 3-, 5-, and 10-year records. Each includes years, target_date and available. Available records have start_date, end_date, start_close, end_close, split_adjusted_start_close, start_adjusted_close and end_adjusted_close. The start is the first stored session from the anniversary through ten days after it. No CAGR is calculated. |
| splits | Observed split dates and ratios. |
| dividends.past | Cash events with date, amount_per_share, payment date and currency when supplied, and matched franking fields where available. Use these dated events as the canonical distribution list. |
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
- 404 means unknown symbol or no stored bars in the requested range.
- 422 means invalid parameters. Retry network or 5xx failures with bounded backoff and jitter.

Coverage states are complete, partial, pending and failed. A completed refresh can still leave a newer listing without sufficient history for a reference period. Display available data while missing history is pending.

## Postman

Import the DailyBars External collection and environment. Select the environment and fill cfAccessClientId and cfAccessClientSecret. The HTTPS base URL is prefilled. Start with Symbol snapshot for BHP.AU.

See the [field reference](API-FIELDS.md) for field meanings, units and availability.
