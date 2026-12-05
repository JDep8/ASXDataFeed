# DailyBars HTTP API v1

This document defines the externally supported HTTP contract: authentication,
routes, parameters, response behavior, and data interpretation. All routes are
read-only `GET` requests. Request processing may record demand or queue
background refresh work; it does not wait for that work to finish.

## API address and authentication

Base URL: `https://api.dailybars.com.au`

For every external request, send these two headers:

| Header | Value |
| --- | --- |
| `CF-Access-Client-Id` | The Cloudflare Access service-client ID. |
| `CF-Access-Client-Secret` | The matching Cloudflare Access service-client secret. |

These are the only client credentials in the external Postman environment. Do
not add a bearer token or any service-internal integration key. Those
credentials are managed by the service and are not part of the caller contract.
Keep both Cloudflare values in Postman's local secret values or your
application's backend secret store; never put them in source control or a
shared collection export.

```http
GET https://api.dailybars.com.au/v1/returns/BHP.AU
CF-Access-Client-Id: {{cfAccessClientId}}
CF-Access-Client-Secret: {{cfAccessClientSecret}}
Accept: application/json
```

The public HTTPS gateway validates these headers before forwarding a request.
An unauthenticated request can receive a gateway `403` or an HTML sign-in/deny
page, rather than a JSON API error. A gateway-approved request receives JSON
from the API. Do not treat a gateway error page as an API response body.

## Request conventions

- Methods: `GET` only.
- Successful API responses use JSON (`Content-Type: application/json`).
- Symbols use exchange-qualified codes such as `BHP.AU`; matching is
  case-insensitive and responses use uppercase codes.
- Dates use the inclusive `YYYY-MM-DD` format.
- Timestamps are ISO-8601 UTC strings unless a field is explicitly described
  as Unix seconds.
- Monetary prices and per-unit amounts are JSON numbers in the response's
  stated currency. They are not pre-multiplied by a caller's holdings.
- A JSON `null` means the value is unavailable or not safely calculable. An
  empty array means a request returned no items. An omitted field is not
  promised by that response variant.
- Snapshot, financial, and research routes return cached data promptly. A
  section may be `pending`, `stale`, `partial`, or `failed` while background
  work continues; inspect its status and timestamps before assuming coverage is
  complete.

## Routes

| Route | Purpose | Authentication |
| --- | --- | --- |
| `GET /health` | Liveness and API version. | The public HTTPS gateway still requires the two Cloudflare headers. |
| `GET /openapi.json` | Machine-readable OpenAPI description of the business routes. | Required at the public HTTPS gateway. |
| `GET /docs` | Interactive Swagger UI for the OpenAPI description. | Required at the public HTTPS gateway. |
| `GET /redoc` | ReDoc view of the OpenAPI description. | Required at the public HTTPS gateway. |
| `GET /v1/symbols` | Current instrument inventory and stored price coverage. | Required. |
| `GET /v1/returns/{symbol}` | One-symbol snapshot: latest close, 3/5/10-year references, distributions, optional daily history, and managed freshness. | Required. |
| `GET /v1/financials/{symbol}` | Cached company profile, financial statements, EPS line items, and safely derived ratios. | Required. |
| `GET /v1/research/{symbol}` | Independent supplemental data sections and optional imported-holdings comparison. | Required. |
| `GET /v1/prices/{symbol}/latest` | Latest stored daily bar. | Required. |
| `GET /v1/prices/{symbol}/history` | Bounded daily-bar range. | Required. |
| `GET /v1/refresh-status` | Managed-ingestion state, coverage, background jobs, and tracked usage buckets. | Required. |

### Symbol snapshot

`GET /v1/returns/{symbol}` accepts:

| Parameter | Type | Meaning |
| --- | --- | --- |
| `start` | Date, optional | Include daily bars from this date through the latest stored date. The date is inclusive. The route has no row-count limit. A request can queue any missing history. |
| `include_delayed_quote` | Boolean, optional, default `false` | Include `delayed_quote` when requested. Its value can be `null` while a background refresh is pending or unavailable. |

The response includes `symbol`, identity and listing fields, `as_of`,
`latest_close`, `latest_quote`, `periods`, `dividends`, freshness, and managed
coverage. Managed deployments can also include `market_snapshot`, `analytics`,
`attribution`, `behind_latest_session`, and `reference_history`. Supplying
`start` adds a `history` object. See the [field reference](API-FIELDS.md) for
every response field and nested object.

For an unknown symbol with no stored data, the API returns `404`. If the symbol
is known but its first bars are not stored yet, it returns `202` with a
`history` status and retry information. A `200` snapshot can still report
partial or pending history.

### Financial statements

`GET /v1/financials/{symbol}` accepts:

| Parameter | Type | Allowed values | Default |
| --- | --- | --- | --- |
| `period` | String | `annual`, `half`, `ttm`, `quarterly` | `annual` |

Income, balance-sheet, and cash-flow sections have separate status and
freshness. EPS appears as a statement line item when it is present in the
reported period. Ratios are returned only when the required periods, units, and
price basis can be aligned. ETFs and funds can return `status: "fund"` with an
empty `statements` object.

### Research and comparison

`GET /v1/research/{symbol}` accepts:

| Parameter | Type | Meaning |
| --- | --- | --- |
| `compare` | Symbol, optional | Add a holdings-overlap summary when dated imported holdings exist for both symbols. |

The response contains independent sections. A `200` means the research
response was assembled; it does not mean every section has data. Read the
`status` for each section. Sections with no matching identifier or optional
configuration remain marked as unavailable, unmapped, or not configured.

### Daily bars

`GET /v1/prices/{symbol}/latest` returns one bar object.

`GET /v1/prices/{symbol}/history` accepts:

| Parameter | Type | Meaning |
| --- | --- | --- |
| `start` | Date, optional | Inclusive first date. |
| `end` | Date, optional | Inclusive last date. |
| `limit` | Integer | Maximum items, default `1000`, allowed range `1`–`5000`. |

Items are ordered oldest first. This bounded route does not queue missing
history. Use `/v1/returns/{symbol}?start=...` when managed history backfill is
needed.

### Refresh status

`GET /v1/refresh-status` returns `managed_ingestion`. When managed ingestion is
enabled, it also includes `latest_market_session`, `coverage`, `jobs`, and
`quota`. An unmanaged installation returns `{"managed_ingestion": false}`.

## HTTP status and retry behavior

| Status | Meaning and action |
| --- | --- |
| `200` | Response assembled. Check section-level status and history coverage. |
| `202` | Known symbol has no stored bars yet; retain the request and retry after the supplied delay. |
| `401` | API authentication failed. Check the two external Cloudflare credential values and whether they belong to the configured service client. |
| `403` | Gateway policy denied the request. The response may be HTML. |
| `404` | Unknown symbol, or no stored bar exists in the requested range. |
| `422` | Invalid symbol parameter, date order, period, or limit. Read the JSON `detail`. |
| `5xx` | Temporary service failure. Retry with bounded exponential backoff and jitter. |

When the API returns JSON errors, the standard body is `{"detail": ...}`.
FastAPI validation errors can provide an array of details. A gateway response
may use a different body format.

For `202`, use `retry_after_seconds` when supplied, then increase the delay
gradually and cap retries. A new history request is queued and processed in the
background. The worker checks its queue every five minutes; actual completion
time depends on queue depth and available service capacity. No completion SLA
is currently measured.

## Coverage and operational characteristics

- The configured symbol inventory is the Australian `.AU` universe, including
  stocks, ETFs and other listed instruments. The inventory does not provide a
  separate LIC classification. Other countries and exchanges are not included
  in scheduled ingestion.
- The inventory is current-listing oriented. Historical rows already stored
  remain queryable, but a complete delisted-instrument catalogue is not
  maintained. Renames, mergers and ticker changes are not automatically
  reconciled into one security history.
- Franking fields are nullable. In the local sample checked 6 December 2026,
  67 historical events had neither `franked_percent` nor
  `franking_credit_per_share`; eight separately enriched events had a
  percentage, and four of those eight lacked a per-share credit. This small
  sample does not establish an all-market missing rate.
- The API has no configured per-client rate limit. The gateway can impose its
  own policy. Background refresh quotas are tracked separately and do not
  represent a caller request limit.
- At the last account check, background ingestion was configured for 100,000
  weighted calls per day, resetting at 00:00 GMT. The worker reserves capacity
  for scheduled refresh and backfill. A supplemental monthly budget is
  configured at 2,000 credits with a 10-request-per-minute worker cap. Current
  account entitlements can change; `/v1/refresh-status` and the dashboard show
  tracked usage.
- A new symbol is normally picked up by the worker within five minutes. The
  initial price-history job requests ten years of daily data. Missing
  distributions can be queued separately. Completion time varies; there is no
  measured completion-time SLA.

## Postman

Import the external collection and environment from the accompanying pack.
Select **DailyBars External**, enter only the Cloudflare Access client ID and
secret in local secret values, and run **Health** followed by **Symbol
snapshot**. The environment has the HTTPS base URL and example symbols
pre-filled; its exported credential values are blank.
