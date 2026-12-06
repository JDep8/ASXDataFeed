# DailyBars external Postman quick start

## Import and configure

1. Import `DailyBars.external.postman_collection.json`.
2. Import `DailyBars.external.postman_environment.json` and select
   **DailyBars External**.
3. The `baseUrl` is prefilled as `https://api.dailybars.com.au`.
4. Set local secret values for `cfAccessClientId` and `cfAccessClientSecret`.
   Keep their shared/exported values blank.
5. Do not add an `Authorization` bearer token or any other credential variable.

Every request sends only `CF-Access-Client-Id` and
`CF-Access-Client-Secret`. Do not place the values in collection scripts,
request URLs, examples, or shared exports.

## Example variables

| Variable | Example | Use |
| --- | --- | --- |
| `baseUrl` | `https://api.dailybars.com.au` | HTTPS API base URL. |
| `cfAccessClientId` | Set locally | Cloudflare Access client ID. |
| `cfAccessClientSecret` | Set locally | Matching Cloudflare Access client secret. |
| `symbol` | `BHP.AU` | Main example symbol. |
| `secondSymbol` | `CBA.AU` | Second example symbol and optional comparison. |
| `thirdSymbol` | `CSL.AU` | Example for latest close. |
| `historyStart` | `2026-11-01` | Inclusive start date for history examples. |
| `historyEnd` | `2026-12-04` | Inclusive end date for bounded history. |

## Suggested request order

Run **Health**, **Symbol snapshot**, **Company financials**, and **Research and
enrichment** first. Then try **Bounded daily history**, **Symbol inventory**,
and **Refresh status**. A `200` response can still contain individual sections
with `pending`, `stale`, `unavailable`, or `not_configured` status. The
**Missing symbol** example intentionally expects `404`.

See `docs/API.md` for routes and behavior and `docs/API-FIELDS.md` for the
complete field dictionary.

## Build against API v1 during backfills

The backfill uses the existing v1 routes, fields, and types. As data arrives,
historical arrays can grow, dates and counts can update, and nullable fields
can gain values. Handle empty arrays, missing optional fields, and pending
statuses. Clients can begin integration now and should tolerate future
additive fields.

For a personal web or mobile app, put the two Cloudflare credentials in a
backend or local development proxy and call that proxy from the app. Keep
the secret out of browser bundles and distributed app builds.

For integration questions, see the [client workflows](../docs/API-USE-CASES.md).
The collection includes examples for dividend franking, benchmark discovery
and prices, historical holdings, and LIC classification.
