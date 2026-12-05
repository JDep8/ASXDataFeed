# DailyBars v1 field reference

Dates use `YYYY-MM-DD`. UTC timestamps include their offset unless a field is explicitly an epoch value. JSON null, an omitted optional section and an empty array express different states. Use the response status and freshness data alongside the value.

## Prices and instruments

| Field | Meaning |
| --- | --- |
| `symbol`, `name`, `exchange`, `currency`, `active` | Instrument code, display name, market, currency code and active flag. The snapshot uses `symbol_name` for the display name. |
| `first_date`, `last_date`, `price_count` | Earliest and latest trading dates available for an instrument, and its stored bar count. |
| `listing.name`, `listing.country`, `listing.listing_exchange`, `listing.currency`, `listing.instrument_type`, `listing.isin` | Listing metadata. Individual values may be null. |
| `trading_date`, `open`, `high`, `low`, `close`, `volume` | A trading day and its quoted price and share-volume observations. |
| `adjusted_close` | Closing price adjusted by the data source for splits and distributions. Use consistent adjusted prices at both ends of a return calculation. |
| `split_ratio`, `dividend` | Bar-level split multiplier and cash amount. A split ratio of 1 indicates no split recorded for that bar. Use the dividend event list for dated cash distributions. |
| `source`, `ingested_at` | Data source and timestamp when the observation was recorded. |

## Historical reference prices

Each period exposes `years`, `target_date` and `available`. When available, `start_date` and `end_date` identify the actual sessions. `start_close` and `end_close` are raw closes. `split_adjusted_start_close` adjusts the starting close to the ending share basis. `start_adjusted_close` and `end_adjusted_close` are provider-adjusted observations. Missing periods may include `status`.

## Dividend events

| Field | Meaning |
| --- | --- |
| `date` (past), `ex_date` (expected) | Ex-dividend date. |
| `declaration_date` (past), `declared_date` (expected) | Date the dividend was declared, when supplied. |
| `record_date`, `payment_date` | Record and payment dates, when supplied. Use the payment date for cash timing. |
| `amount_per_share`, `currency` | Cash amount per share or fund unit and its currency. |
| `split_adjusted_amount_per_share` (past) | Historical cash amount restated on a split-adjusted share basis. |
| `period` (past), `type` (expected), `status` (expected) | Source period label, event category and announcement status. |
| `franked_percent`, `franking_credit_per_share` | Franked percentage and separate per-share franking credit, when supplied. A missing value leaves the tax component unknown. |
| `source` | Event data source. |

## Delayed observations and market metrics

`delayed_quote` can contain `source`, `delayed`, `code`, `timestamp` (Unix seconds), `gmtoffset`, `open`, `high`, `low`, `close`, `volume`, `previousClose`, `change` and `change_p`. The last two are absolute and percentage price changes from the previous close. A delayed observation is separate from the last completed daily bar.

`market_snapshot` can contain `MarketCapitalization`, `Beta`, `ema_50d`, `ema_200d`, `hi_250d`, `lo_250d`, `avgvol_14d`, `avgvol_50d` and `avgvol_200d`. These are market cap, beta, exponential moving averages, period highs and lows, and average volume respectively. Preserve field casing. Coverage varies by instrument.

## Coverage and status

- History: `start`, `end`, `count` and `items` describe the returned range. `status`, `checked_from` and `checked_through` describe coverage. An outstanding request can include `job_id`, `retry_after_seconds` and `message`.
- Freshness: sections can include `prices`, `listing`, `splits`, `dividends`, `upcoming_dividends` and `delayed_quote`. Each section can expose `checked_at`, `status`, `job_id` and `message`.
- Refresh status: `managed_ingestion` indicates whether managed updates are active. `latest_market_session` can contain `date`, `bars` and `invalid_rows`. `jobs` groups records by `kind`, `state` and `count`. `quota` reports tracked usage as `provider`, `period` and `calls`. A quota count can represent weighted credits.

## Company financials (`/v1/financials/{symbol}`)

| Field | Meaning |
| --- | --- |
| `symbol`, `period` | Requested exchange-qualified symbol and statement view (`annual`, `half`, `ttm`, `quarterly`). |
| `profile` | Independently cached company profile, with source and status metadata. |
| `statements.income`, `statements.balance`, `statements.cash_flow` | Independently cached statement sections. Each can be `ready`, `pending`, `stale`, `failed`, `not_configured` or `unavailable`. |
| `statements.*.data.periods[]` | Provider records with `fiscalYear`, `fiscalPeriod`, `periodEnd`, `currency` and `values[]`. Each value has a provider-normalized `lineItem` and numeric `value`. EPS is included when the provider reports the relevant line item. |
| `ratios` | Derived values when the necessary statement periods, units and prices align. Missing or unsafe comparisons remain null. |

## Research enrichment (`/v1/research/{symbol}`)

Each section is independent. Its `status` describes availability; populated
sections may also provide `data`, `source`, `checked_at`, `job_id` and
`retry_after_seconds`. `awaiting_import` means a source-linked import has not
been supplied. `missing_mapping_or_configuration` means the symbol does not
have the identifier/configuration required to look up that source. `shorted`
currently reports `not_integrated`; DailyBars does not copy or cache Shorted
responses. Macro sections (`abs`, `rba`, `commodities`) are shared observations,
not company-specific figures. ATO and emissions matches are unverified
candidates. Clinical trial sponsor-name matches also need issuer-level review.

Research section names and purpose:

| Section | Contents |
| --- | --- |
| `profiles`, `metrics`, `corporate-actions` | Company description, identifiers, reported metrics and corporate events from the entitled company-data provider. |
| `sessions`, `earnings_calendar` | Exchange session calendar and any supported earnings-calendar result. |
| `figi`, `gleif`, `sec` | FIGI mapping, LEI entity record and SEC submissions/XBRL facts when the listing maps to those identifiers. |
| `news`, `trials` | News metadata and health-sector clinical study matches; coverage and name matches are not guaranteed. |
| `abn`, `abn_lookup`, `asic`, `nport`, `asx_fund`, `issuer_metrics`, `holdings` | Evidence-backed locally imported issuer/fund records and, when configured, ABN Lookup enrichment. Imports carry their original source and as-of date. |
| `ato`, `emissions` | Australian public corporate-transparency and emissions records; name matches are not identity verified. |
| `abs`, `rba`, `commodities` | Shared macroeconomic and commodity observations. |
