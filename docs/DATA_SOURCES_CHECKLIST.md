# DailyBars data-source and completion checklist

Updated 6 December 2026. This file is the project handoff ledger. Update the
status and verification date here whenever a source, entitlement, field mapping,
or scheduled job changes. Never record key values, account passwords, or tunnel
tokens in this file.

## Current implementation state

| Area | State | Evidence / next action |
| --- | --- | --- |
| ASX daily prices and all-listing inventory | Implemented | EODHD bulk-last-day ingestion stores daily OHLCV and listing fields. Confirm current-session arrival in the dashboard after 16:30 Sydney. |
| Daily history and 3/5/10-year reference prices | Implemented, production batch complete | Store daily rows. Requests record symbol demand and queue missing history; worker prioritizes requested symbols and limits EODHD usage. Check `/v1/refresh-status` for coverage. |
| Historical repair and dividends | Implemented | EODHD history and distributions are cached; changed distributions queue adjusted-price repair. |
| Historical and upcoming dividends and franking | Implemented and backfilled | Quova events are saved and matched by ex-date, currency and unadjusted cash amount. Missing credits stay null. The worker refreshes recent and pending events. |
| Australian benchmarks | 31 production series | Check the live `benchmark` inventory, observed date ranges, and result type. Specialist and bond indices without an authorised daily connection remain deferred. |
| Delisted prices and listing identity | Archive backfill complete, verified events imported | The archive processed 2,097 codes. Dated ticker aliases, merger terms and removal evidence are stored separately from price bars. An absent ticker or an unverified candidate cannot establish a successor. |
| Listed investment companies | October 2026 snapshot imported | The ASX report provided 67 confirmed company classifications. Use the local monthly import and reviewed admission or conversion notices. |
| Company profiles and financial statements | Implemented, provider coverage varies | `/v1/financials/{symbol}` includes annual, half-year, TTM and quarterly requests, income/balance/cash-flow periods, EPS line items and derived ratios. Confirm each period's status and as-of date. ETFs do not receive company statements from this connector. |
| One-symbol research payload | Implemented | `/v1/research/{symbol}` returns independent source sections and freshness/status metadata. Optional `compare` computes overlap from manually imported fund holdings. |
| SEC company facts | Implemented, mapping-limited | Public data.sec.gov requests use the approved `SEC_CONTACT_EMAIL`; no SEC API key is required. Only securities with a usable CIK can be queried. Facts are returned as SEC XBRL data, not normalized Australian accounting statements. |
| OpenFIGI and GLEIF identifiers | Implemented, mapping-limited | OpenFIGI maps a listing ISIN. GLEIF resolves a 20-character LEI from the profile. No key is configured; OpenFIGI's unauthenticated rate limit applies. |
| Clinical trial lookup | Implemented, match quality unverified | ClinicalTrials.gov v2 is queried for health-sector symbols by sponsor name. Search matches need review; they do not prove an issuer relationship. |
| GDELT company news | Implemented and connection verified | A BHP.AU news refresh completed successfully on 6 December 2026 and returned a valid empty result for the preceding month. Public query is rate-limited locally; upstream 429/availability failures are isolated to the news section. Name matching can be ambiguous. |
| ABS CPI, RBA yields, World Bank commodity series | Implemented as shared macro sections | Cached per market, not a company-specific fundamental. The response contains the latest parsed observations. |
| ATO corporate transparency and CER emissions | Implemented as candidate matches | Legal-name matches are explicitly `identity_verified: false`. Do not use candidates as verified issuer facts. |
| Shorted / ASIC short-interest | Deliberately not integrated | Shorted requires authenticated automated API access. Its current terms prohibit mirroring/copying website materials to another server, so do not cache or expose it through DailyBars without explicit written permission and an approved access plan. No token is requested or stored. |
| Australian fund holdings / ASIC company disclosures / N-PORT imports | Import path available; data pending | `import_research.py` accepts dated source-linked records. No automatic verified holdings feed is configured. N-PORT is US fund data and will not cover ASX funds generally. |
| NPI Registry | Out of scope | NPI is the US National Provider Identifier registry, not a general company or ASX security dataset. It is not wired into symbol research. |
| Provider-failure isolation | Implemented | Each source refresh is an independent durable job. A provider exception marks that job failed and the worker continues with other jobs. The API still returns independent cached sections and statuses. |
| Source health dashboard | Implemented in code | Shows latest check age and failed job counts by provider/source. It reads recorded checks; it does not make quota-consuming live probes when the page loads. |
| Postman and technical docs | Release pack rebuilt | The external pack documents franking, benchmark comparisons, historical holdings and LIC discovery without internal provider notes. |

## Source reference and field availability

The API intentionally preserves provider availability and date metadata. An
empty, unsupported, unmapped, stale, or failed section must not be represented
as a verified zero or a complete issuer record.

| Source | Data supplied / limit | Authentication or cost state | API section |
| --- | --- | --- | --- |
| [EODHD](https://eodhd.com/) | ASX listings, bulk daily prices, symbol history, historical distributions and splits, delayed quote, market fields | Existing paid entitlement and local key; usage reserved by worker | `returns`, `prices`, `market_snapshot`, `refresh-status` |
| [Quova](https://quova.io/) | Company profile, financial statements/metrics, announced distributions and exchange calendar where entitled | Existing key and configured monthly credit budget; not every endpoint/asset is entitled | `financials`, `profiles`, `metrics`, `corporate-actions`, `upcoming_dividends` |
| [SEC company facts](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) | SEC submissions and XBRL facts for mapped CIKs; no SEC key, User-Agent required | Approved contact email is set locally | `sec` |
| [OpenFIGI](https://www.openfigi.com/api/documentation) | Identifier mapping, not financial fundamentals | Public unauthenticated tier; rate limits apply | `figi` |
| [GLEIF](https://api.gleif.org/) | Legal Entity Identifier records and relationship data | Public API, no key configured | `gleif` |
| [ClinicalTrials.gov API v2](https://clinicaltrials.gov/data-api/about-api) | Registered study fields, phases and status; issuer sponsorship match is uncertain | Public API | `trials` |
| [GDELT](https://www.gdeltproject.org/) | News article metadata and links; no guarantee of complete company coverage | Public endpoint; throttling observed | `news` |
| [ABS Data API](https://www.abs.gov.au/about/data-services/application-programming-interfaces-apis) | Australian CPI macro observations | Public | `abs` |
| [RBA statistical tables](https://www.rba.gov.au/statistics/tables/) | Interest-rate and financial-market series | Public workbook | `rba` |
| [World Bank commodity data](https://www.worldbank.org/en/research/commodity-markets) | Monthly commodity benchmark series, not issuer-specific prices | Public workbook | `commodities` |
| [ATO corporate transparency](https://data.gov.au/data/dataset/corporate-transparency) | Published corporate tax-transparency records for entities in the dataset only | Public dataset; exact-name candidates are unverified | `ato` |
| [Clean Energy Regulator](https://cer.gov.au/) | Published emissions and energy records, reporting period specific | Public dataset; exact-name candidates are unverified | `emissions` |
| [Shorted](https://shorted.com.au/docs/api) | ASIC short-position-derived service and other endpoints | No approved integration. Current terms require authenticated automation and prohibit copying/mirroring to another server; obtain written permission/approved entitlement first. | Not exposed |
| Manual imports | Fund holdings, ASIC extracts, issuer-specific metrics and evidence-backed identifiers | User supplied, source and as-of date required | `holdings`, `asic`, `issuer_metrics`, `asx_fund`, etc. |

## API call pattern

Use up to three calls for the requested data set:

1. `GET /v1/returns/{symbol}` for identity, latest close, dated distributions,
   reference prices and optional daily history.
2. `GET /v1/financials/{symbol}?period=annual` for statements and EPS. Use
   `half`, `ttm` or `quarterly` when needed.
3. `GET /v1/research/{symbol}` for supplemental provider and public data. Add
   `?compare=OTHER.AU` for imported fund holding-overlap analysis.

All three responses may contain cached values while a refresh is pending.
Inspect section-level `status`, `checked_at`, `source` and `job_id`. A 200
response does not mean every data source returned a complete record. History
coverage can be `partial`, `pending`, `failed` or `complete` independently of
the latest close.

## Storage and backfill decision

Keep daily OHLCV records. The production archive backfill recorded 5,421,981
valid bars for 2,087 delisted ticker jobs. Ten archive jobs returned no valid
bars. Use `/v1/refresh-status` for current storage and coverage counts and
`first_date` and `last_date` for a single instrument. Archived instruments
remain queryable, including when no date-backed successor is known.

The production market worker queues missing ten-year history during the daily
23:00–23:54 UTC window, prioritizes requested symbols, and reserves EODHD
daily quota. Whole-market daily close ingestion is scheduled for 16:30 Sydney
time; if EODHD has not published the close at that moment, later worker cycles
retry the session. Track `listed_symbols`, `priced_symbols`, `daily_bars`,
`ten_year_reference_symbols`, job states, quota, and free disk space in
`/v1/refresh-status` and the dashboard.

## Handoff checklist

- [x] Keep EODHD and Quova credentials in the local `.env`; never commit values.
- [x] Set SEC contact email in local `.env` for the SEC User-Agent.
- [x] Add isolated source jobs and provider health indicators.
- [x] Keep the daily price store; return history by symbol and requested date.
- [x] Add financials and research routes and external Postman examples.
- [ ] Run the external Postman financials and research examples after the next
      deployment and verify Cloudflare Access and application response statuses.
- [ ] After a worker cycle, review dashboard source health, last market date,
      backfill coverage, disk and quota. Do not treat a checked but unavailable
      section as populated data.
- [ ] From elevated PowerShell, rerun `scripts/register-market-tasks.ps1` after
      this release. The current non-elevated verification session cannot see
      the three scheduled tasks. Confirm their Ready state, startup trigger for
      the market worker, 16:30 Sydney ingestion, and missed-start backup.
- [ ] Verify the API, tunnel, worker and backup task start after a full reboot.
- [ ] Obtain written Shorted permission and an authorized access plan before
      reconsidering short-interest integration. No purchase or caching is active.
- [ ] Evaluate an optional weekly response view only if client bandwidth or
      chart performance becomes a measured issue; retain daily stored bars.

## Provider failure behaviour

Provider fetches happen in the background, not while assembling a symbol
response. Each provider section has its own cache key and durable job. A failed
source is marked `failed` for that section; other job types continue in the
worker, while the API can still return available cached sections. Unexpected
exceptions are recorded as a generic provider failure without putting
credentials or raw request URLs in the dashboard. The dashboard reports the
last stored check and current failed-job count; it does not make a live network
request on each page view.
