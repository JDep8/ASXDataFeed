# DailyBars Postman collection

Import [DailyBars.external.postman_collection.json](DailyBars.external.postman_collection.json)
and [DailyBars.external.postman_environment.json](DailyBars.external.postman_environment.json).
Select **DailyBars External**. The environment uses the production HTTPS base
URL and has local-only values for the Cloudflare Access Client ID and Client
Secret. Those are the only credentials sent by the external collection; do not
add a provider key or bearer token.

## Verify access

Run **Health**, then **Symbol snapshot**. Health should return HTTP 200. The
symbol response should return HTTP 200 with JSON. Continue with **Company
financials**, **Research and enrichment**, **Bounded daily history**,
**Symbol inventory**, and **Refresh status**. A successful response may contain
sections marked `pending`, `stale`, `unavailable`, or `not_configured`; inspect
the status fields for each section. **Missing symbol** intentionally expects
HTTP 404.

Set the Access credentials in Postman's local values only. Keep them out of the
shared collection and environment exports. Do not add the provider credentials
to API requests; those stay in the service configuration.

See [the API contract](../docs/API.md), [field dictionary](../docs/API-FIELDS.md),
and [client workflows](../docs/API-USE-CASES.md) for request and response
details.
