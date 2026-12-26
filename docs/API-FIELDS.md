# DailyBars v1 field dictionary

This dictionary describes field names, types, meanings, and availability. A
field not present in a response variant is optional unless its route says
otherwise. JSON `null` means unknown or not safely calculable; `0` is a real
numeric value. Empty arrays are valid results with no items.

## `/health`

| Field | Type | Meaning |
| --- | --- | --- |
| `status` | String | Liveness result; `ok` means the API process answered. |
| `version` | String | API release version. |

## `/v1/symbols`

The response is `{ "items": [...] }`.

| Item field | Type | Meaning |
| --- | --- | --- |
| `symbol` | String | Exchange-qualified instrument code. |
| `name` | String or null | Display name. |
| `exchange` | String | Exchange code. |
| `currency` | String | Currency code for quoted values. |
| `active` | Boolean | Whether the instrument is currently marked active. |
| `first_date` | Date or null | First stored daily bar date. |
| `last_date` | Date or null | Most recent stored daily bar date. |
| `price_count` | Integer | Number of stored daily bars. |

## Daily bar object

Returned by `/v1/prices/{symbol}/latest`, in history `items[]`, and as
`latest_quote` or history `items[]` in the snapshot.

| Field | Type | Meaning |
| --- | --- | --- |
| `symbol` | String | Exchange-qualified instrument code. |
| `trading_date` | Date | Session date for this bar. |
| `open`, `high`, `low`, `close` | Number | Unadjusted daily prices in the response currency. |
| `adjusted_close` | Number | Adjusted closing-price series value. It is not interchangeable with raw `close`. |
| `volume` | Integer | Shares or units traded during the session. |
| `dividend` | Number | Per-share distribution amount attached to the bar, or zero if none is recorded on that date. |
| `split_ratio` | Number | Share multiplier on the session; `1` means no split is recorded. |
| `source` | String | Optional opaque series label. Treat it as informational; do not branch business logic on its value. |
| `ingested_at` | Timestamp | UTC time the bar was stored. |

## Classification and corporate actions

Inventory items can include `instrument_type` (including `benchmark` and
`LIC`) and `return_type` for benchmarks. Benchmark `close` is in index
points. Use `first_date`, `last_date`, and `price_count` to determine stored
coverage.

`GET /v1/symbols/{symbol}/corporate-actions` returns `symbol` and `items`.
Each event has a `kind`, `symbol`, and `effective_date`. A `rename` or
`merger` can include a `successor`. Merger consideration fields such as
`shares_per_share` and `consideration_type` may be present when available.
`name_change` can indicate
a name update under the same ticker. `delisting` indicates an end to the
listing. `review_candidates` and `inventory_review` are optional review
metadata. Use `items` for verified events.

## `/v1/prices/{symbol}/history`

The response contains `symbol` and `items`. `items` are daily bar objects,
oldest first. Request parameters are `start` and `end` (inclusive dates) and
`limit` (integer, default 1000, range 1–5000). This route returns stored rows
and does not queue missing history.

## `/v1/returns/{symbol}` snapshot

### Identity and current price

| Field | Type | Meaning |
| --- | --- | --- |
| `symbol` | String | Uppercase exchange-qualified code. |
| `symbol_name` | String or null | Display name. |
| `listing` | Object or null | Listing attributes described below. |
| `exchange` | String or null | Exchange code. |
| `currency` | String | Currency code for prices and cash amounts when known; otherwise the service default. |
| `active` | Boolean or null | Current active-listing flag when known. |
| `symbol_updated_at` | Timestamp or null | Last update time for the stored symbol metadata. |
| `as_of` | Date | Trading date represented by `latest_close` and `latest_quote`. |
| `latest_close` | Number | Raw close on `as_of`. |
| `latest_quote` | Daily bar object | The complete latest stored daily bar. Despite the name, this is not an intraday quote. |
| `latest_price_ingested_at` | Timestamp | UTC time the latest bar was stored. |
| `latest_price_age_days` | Integer | Calendar days between the API's current date and the latest bar date. |
| `first_price_date` | Date | Earliest stored bar date for the symbol. |
| `price_count` | Integer | Count of all stored bars for the symbol. |
| `data_source` | String | Optional opaque label describing the stored series. Treat as informational. |
| `behind_latest_session` | Boolean or null | In managed mode, whether this symbol's latest bar is older than the most recently completed market session. |

`listing` can contain:

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | String or null | Listing name. |
| `country` | String or null | Country code or name. |
| `listing_exchange` | String or null | Listing venue. |
| `currency` | String or null | Listing currency code. |
| `instrument_type` | String or null | Instrument classification. |
| `isin` | String or null | International securities identifier. |

### Reference periods

`periods` is an array containing one item for each of 3, 5, and 10 years.
Values are point-in-time prices; the API does not calculate CAGR.

| Field | Type | Meaning |
| --- | --- | --- |
| `years` | Integer | Anniversary interval. |
| `target_date` | Date | Calendar anniversary of `as_of`. |
| `available` | Boolean | Whether a suitable starting session and ending session exist. |
| `status` | String, optional | Reason a reference is unavailable or still pending in managed mode. |
| `start_date`, `end_date` | Date | Actual first and last sessions used. |
| `start_close`, `end_close` | Number | Raw starting and ending closes. |
| `split_adjusted_start_close` | Number | Starting close restated to the ending share basis using recorded splits. |
| `start_adjusted_close`, `end_adjusted_close` | Number | Adjusted series values at the actual starting and ending sessions. |

The selected first session must fall on or within ten calendar days after the
target anniversary. A longer gap is reported unavailable rather than
interpolated.

### Splits and distributions

`splits` is an array of `{date, ratio}` objects. `date` is the session date and
`ratio` is the recorded share multiplier.

`dividends.past` is an array of dated cash distribution objects. Fields can
include:

| Field | Type | Meaning |
| --- | --- | --- |
| `date` | Date | Ex-distribution date. |
| `declaration_date`, `record_date`, `payment_date` | Date or null | Declaration, holder-record, and cash-payment dates when supplied. |
| `amount_per_share` | Number | Cash amount per share or unit. |
| `split_adjusted_amount_per_share` | Number or null | Historical amount expressed on an adjusted share basis. |
| `currency` | String or null | Currency code for the amount. |
| `period` | String or null | Period descriptor when supplied. |
| `franked_percent` | Number or null | Portion represented as franked income, when known. |
| `franking_credit_per_share` | Number or null | Per-share tax credit, separate from cash. |
| `drp` | Boolean, string, or null | Reinvestment-plan detail when supplied. |
| `tax_rate_percent` | Number or null | Tax-rate detail when supplied. |
| `conduit_foreign_income` | Number, string, or null | Conduit foreign-income detail when supplied. |
| `type` | String or null | Distribution category when supplied. |
| `source` | String, optional | Opaque informational event label. |

`dividends.expected` is `null` when no forward event dataset is available.
Otherwise it is an object with `items` and may include `through`. Each item can
include `ex_date`, `declared_date`, `record_date`, `payment_date`,
`amount_per_share`, `currency`, `status`, `type`, `franked_percent`,
`franking_credit_per_share`, `drp`, `tax_rate_percent`,
`conduit_foreign_income`, and an optional opaque `source` label. Only events
with an announced or confirmed status and a future payment date are included
in the snapshot's expected list. An empty `items` array means no qualifying
events were returned. Missing franking fields stay `null`.

Cash forecasts should use `payment_date`; eligibility checks should use the
ex-distribution date. Multiply `amount_per_share` by the caller's own share
count when calculating a holding's gross cash amount.

### Optional snapshot fields

| Field | Type | Meaning |
| --- | --- | --- |
| `history` | Object | Present when `start` is supplied; contains `start`, `end`, `count`, `items`, and managed coverage fields. |
| `reference_history` | Object | Managed coverage state for reference history when `start` is omitted. |
| `freshness` | Object | Per-section check time, current status, and optional job/retry details. |
| `market_snapshot` | Object or null | Nullable market metrics associated with the latest market date. |
| `analytics` | Object | Derived trailing price, distribution, volatility, and drawdown metrics when calculable. |
| `delayed_quote` | Object or null | Present only when `include_delayed_quote=true`; separate from `latest_quote`. |
| `delayed_quote_error` | String | Optional non-secret explanation when an on-demand delayed observation could not be returned. |
| `attribution` | Object | Optional implementation-managed informational metadata. Keys and values are not stable API identifiers. |

`freshness` section objects can contain `checked_at`, `status`, `job_id`,
`retry_after_seconds`, and `message`. Keys commonly include `prices`,
`listing`, `splits`, `dividends`, `upcoming_dividends`, and `delayed_quote`.
The `status` describes the refresh state, not whether the corresponding value
is numerically non-zero.

`market_snapshot` can contain `MarketCapitalization`, `Beta`, `ema_50d`,
`ema_200d`, `hi_250d`, `lo_250d`, `avgvol_14d`, `avgvol_50d`, and
`avgvol_200d`. These represent market capitalization, beta, exponential
averages, period highs and lows, and average-volume windows. Values may be
`null` when unavailable.

`analytics` can contain:

| Field | Meaning |
| --- | --- |
| `window_start`, `observations` | First date and number of observations in the trailing window. |
| `average_volume_20`, `relative_volume` | Mean of the previous 20 sessions and latest volume divided by that mean. |
| `daily_adjusted_change`, `ytd_adjusted_change` | Latest one-session adjusted change and year-to-date adjusted change, as fractions. |
| `maximum_drawdown`, `distance_from_peak` | Largest peak-to-trough decline and current distance from the rolling peak, as fractions. |
| `days_since_peak` | Calendar days since the latest rolling peak. |
| `annualized_volatility` | Standard deviation of daily adjusted changes annualized using 252 sessions. |
| `high_52w`, `low_52w` | Split-adjusted high and low across the trailing 52-week interval. |
| `dated_distributions_by_currency` | Map keyed by currency code. Each value can contain `trailing_cash`, `previous_cash`, `payments`, `yield`, and `growth`. |

### Managed history object

History and reference-history coverage objects can contain:

| Field | Type | Meaning |
| --- | --- | --- |
| `start`, `end` | Date | Requested or checked range. |
| `count` | Integer | Number of returned bars, when the object is a daily history response. |
| `items` | Array | Daily bar objects, oldest first. |
| `status` | String | `complete`, `partial`, `pending`, or `failed`; periods may also use `insufficient_history`. |
| `checked_from`, `checked_through` | Date | Stored coverage boundaries. |
| `job_id` | Integer | Identifier for queued work. |
| `retry_after_seconds` | Integer | Suggested minimum wait before polling again. |
| `message` | String | Optional non-secret status detail. |

## `/v1/financials/{symbol}`

| Field | Type | Meaning |
| --- | --- | --- |
| `symbol` | String | Exchange-qualified instrument code. |
| `period` | String | Selected statement view: `annual`, `half`, `ttm`, or `quarterly`. |
| `status` | String, optional | Can be `fund` for an instrument classified as a fund. |
| `profile` | Section object | Independently refreshed company profile section. |
| `statements.income`, `statements.balance`, `statements.cash_flow` | Section objects | Independently refreshed financial statement sections. |
| `ratios` | Object or null | Derived values when sufficient aligned statement and price data exist. |
| `fx` | Section object, optional | Conversion details when statement and quote currencies differ. |

A section object can contain `status`, `checked_at`, `data`, `job_id`,
`retry_after_seconds`, and `message`. Common statuses are `ready`, `pending`,
`stale`, `failed`, `not_configured`, and `unavailable`.

Each statement's `data.periods[]` item contains `fiscalYear`, `fiscalPeriod`,
`periodEnd`, `currency`, and `values`. `values[]` contains `{lineItem, value}`
objects, where `lineItem` is a normalized statement-item name and `value` is a
number or null. Reported EPS is represented by the applicable line item when
available. Common line-item names include `revenue`, `gross_profit`,
`operating_income`, `net_income`, `total_debt`, `cash_and_equivalents`,
`shareholders_equity`, `total_assets`, `operating_cash_flow`,
`dividends_per_share`, `eps_basic`, `eps_diluted`, `free_cash_flow`,
`shares_outstanding`, and `interest_expense`. The set varies by instrument and
period.

`ratios` can contain `period_end`, `currency`, `net_debt`, `debt_to_equity`,
`cash_conversion`, `payout_ratio`, `interest_coverage`, `gross_profit_margin`,
`operating_income_margin`, `net_income_margin`, `revenue_growth_yoy`,
`eps_basic_growth_yoy`, `free_cash_flow_growth_yoy`, `return_on_shareholders_equity`,
`return_on_total_assets`, `book_value_per_share`, `price_date`,
`price_in_reporting_currency`, `pe`, `earnings_yield`, `price_to_book`,
`price_to_sales`, `free_cash_flow_yield`, and
`estimated_runway_months_at_operating_burn`. Any ratio can be `null` when its
inputs or comparison basis are missing or unsafe.

## `/v1/research/{symbol}`

The response contains `symbol` and independent section objects. Each section
has `status` and may include `data`, `checked_at`, `job_id`,
`retry_after_seconds`, or `message`. Section statuses can include `ready`,
`pending`, `stale`, `failed`, `not_configured`,
`missing_mapping_or_configuration`, `awaiting_import`, `unavailable`, and
`not_integrated`.

| Section field | Meaning |
| --- | --- |
| `profiles` | Company display, classification, and identity details. |
| `corporate-actions` | Dated capital or issuer events. |
| `metrics` | Reported company metrics. |
| `sessions` | Exchange-session calendar values. |
| `earnings_calendar` | Calendar events matched to the requested symbol. |
| `figi`, `gleif`, `sec` | Identifier, entity-record, and filing/fact sections when matching fields are available. |
| `news`, `trials` | News metadata and study-match records. |
| `asic`, `nport`, `asx_fund`, `issuer_metrics`, `holdings` | Dated imported company or fund records. |
| `ato`, `emissions` | Candidate records; name matches are not identity-verified. |
| `abs`, `rba`, `commodities` | Shared macroeconomic or commodity observations, not symbol-specific financials. |
| `shorted` | Current status is `not_integrated`. |
| `holdings_summary` | Present when holdings are available; summarizes covered weight, sector/country allocation, and optional comparison. |

For `abs` and `news`, the top-level section status and data describe the
primary source. Check for `section.fallback` even when `status` is `failed`.
A fallback includes its own `provider`, `source`, `checked_at` and `data`.
Display the backup source and timestamp when using these values. The RBA
G1 backup includes quarterly `TIME_PERIOD` and `OBS_VALUE` pairs. If
`renewal_due` is true, its daily check is due and the last readings are
available for at most 15 more minutes. An empty EODHD article list means
no matches for that ticker in the stated date range.

`holdings_summary` can contain `covered_weight`, maps `sectors` and
`countries`, `top_ten_weight`, optional `observed_overlap`,
`comparison_covered_weight`, `compare`, and `comparison_date`. Weights are
fractions from zero to one.

Research `data` shapes vary by section and may gain additive fields. Clients
should use each section's documented status envelope and preserve unknown keys
rather than assume that every section contains a fixed set of values.

## `/v1/refresh-status`

When managed ingestion is enabled, the response can contain:

| Field | Type | Meaning |
| --- | --- | --- |
| `managed_ingestion` | Boolean | Whether durable background updates are active. |
| `latest_market_session` | Object or null | Latest session summary; can contain `date`, `bars`, and `invalid_rows`. |
| `coverage` | Object | Counts and storage details listed below. |
| `jobs` | Array | Aggregated job counts; each item contains `kind`, `state`, `count`. |
| `quota` | Array | Tracked usage entries; each contains opaque `provider` bucket ID, `period`, and `calls`. |

`coverage` can contain `listed_symbols`, `priced_symbols`, `daily_bars`,
`ten_year_reference_symbols`, and `disk_free_bytes`. The byte count is available
storage on the volume containing the database.

## Date, units, and metadata rules

- Prices and distribution amounts are per share or unit, in the stated
  currency.
- Percentages and returns are fractions unless the field name explicitly ends
  in `_percent`.
- Date-only fields have no implied time zone. Timestamp fields ending in
  `_at` are UTC ISO-8601 values.
- Unix-second fields are explicitly identified as such.
- Optional metadata labels such as `source`, `data_source`, `provider`, and
  `attribution` are informational. They are not credentials, are not stable
  identifiers for client logic, and have no client-side configuration role.
