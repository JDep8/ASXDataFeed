# Australian market coverage technical design

DailyBars will use the existing EODHD and Quova accounts and public ASX
reference records obtained through authorised access. The managed worker owns
provider ingestion. API reads stay
local. Each job uses the existing durable queue and retries independently.

## Benchmarks

A registry maps public tickers to provider series and records return type.
The starting registry covers verified Australian capitalisation, sector,
property, technology and volatility series. The ASX index directory remains
the coverage checklist for additional strategies, bonds and return variants.
Benchmarks use ordinary price storage and paginated price routes. Stock
maintenance excludes their tickers. Fetch full provider history initially and
overlap recent sessions on refresh to accept corrections. Skip closed cash
sessions and record actual stored coverage. Use the verified XAO provider mapping for All Ordinaries.

## Franking

Add a durable historical Quova job per stock. Use one requested history range
per ticker, require an explicit resolved instrument response, and reserve
credits through the existing monthly and rate limits. Give history jobs a
lower priority and preserve credits for routine refreshes. Upsert historical
events by dividend identity, with recent refreshes overlaying known fields.
The returns API joins only unambiguous matches and can serve historical
Quova-only events. Never calculate unavailable credit amounts. Keep existing
upcoming snapshot semantics.

## Listing identity

Use sourced, dated transitions and removal events in SQLite. Forward and
reverse traversal is allowed for verified same-security code changes only.
History reads are bounded by each alias validity interval. A date can
disambiguate a recycled code. Mergers expose successor and consideration
as metadata. Prices remain associated with their original listing intervals.
Compare the existing EODHD inventory daily and backfill available delisted
history. Import verified code changes, removals, merger terms, and
corrections through the same validation path. An inventory disappearance
creates a review item.

## LIC classifications

Import the ASX monthly workbook and identify company share rows specifically
in the Listed Investment Vehicles section. Store classifications independently
of EODHD metadata with source and effective date. Official admission or
conversion overrides use the same persisted classification with precedence
over the report until a newer report confirms it.

## Verification

Verify migrations on a scratch database, retry safety, date-bounded aliases,
merger separation, stock versus benchmark scheduling, and historical dividend
joins. Run the repository tests and lint. Live probes stay within existing
subscriptions. Production backfills run via normal managed worker deployment.

## API and operations

The benchmark registry in `src/asx_data_feed/benchmarks.py` is the canonical
ticker map. `GET /v1/symbols` identifies benchmark rows with
`instrument_type: benchmark` and includes `return_type` and `provider_symbol`.
The existing price endpoints use index points; paginate long histories using
the next trading date as `start`. An empty provider window never erases prices.
`XAO.INDX` was selected by official symbol and checked against the published
14 and 30 October 2026 closes at market precision. Both provider aliases agree at
that precision. The ASX 200 Accumulation holiday observation on 8 June 2026 is
excluded from the published series.

Price and returns endpoints accept `as_of` to select the listing identity when
a code was reused. It does not cap the returned date range; use the history
`end` parameter for that. The original ticker remains in each returned bar.
`GET /v1/symbols/{symbol}/corporate-actions` surfaces confirmed events and
separate candidate notices for review. A missing ticker in one inventory
snapshot never creates a corporate action. Historical reviews are applied
using `asx-data-feed import-listing-reference PATH`. Input example:

    {
      "events": [{
        "kind": "merger",
        "symbol": "MLT.AU",
        "successor": "SOL.AU",
        "effective_date": "2021-10-05",
        "shares_per_share": 0.1863,
        "source": "https://www.asx.com.au/asx/v2/statistics/displayAnnouncement.do?display=pdf&idsId=02430984"
      }],
      "classifications": [{
        "symbol": "AFI.AU",
        "type": "LIC",
        "effective_date": "YYYY-MM-DD",
        "source": "https://www.asx.com.au/example-verified-admission-notice"
      }]
    }

Benchmark histories are populated by the existing managed worker. Public ASX
reference tables use local imports by default. Archived inventory uses the existing low-priority EODHD backfill
window. Quova backfill uses up to 90% of the configured allowance and leaves
the final 10% available to regular jobs. The initial catalogue contains 31
EODHD-backed series. All Ordinaries Accumulation, specialised strategy variants
and Australian bond indices still require provider mappings or another
authorised daily source. No paid feed is required for the implemented catalogue.



## Coverage decisions under the existing budget

| Gap | Included option | Deferred option |
| --- | --- | --- |
| Additional Australian index series | Add verified EODHD mappings within the existing entitlement. Require an exact index and return variant, a usable daily window, and permission to store and serve the series. Record the first and last dates and validate sample closes. | All Ordinaries Accumulation, specialised strategy series and bond total-return indices stay unlisted until an authorised daily series is available at no extra charge. |
| Historical company changes and mergers | Use locally obtained ASX code changes and verified issuer notices with the existing importer. deListed material can help locate older events for individual review. Import only the confirmed effective dates, identities and terms. | Skip paid historical archives and unverified mappings. |
| Ongoing company changes and LICs | Run the daily EODHD inventory comparison and weekly delisted inventory refresh within existing quota. Review inventory flags and import confirmed notices and the monthly workbook locally. | Enable the optional ASX poller only if existing written permissions cover automated public-site access and the intended use. |

The EODHD account returned HTTP 404 for attempted All Ordinaries accumulation
aliases XAOA, XAOAI, AXOA and AXAOA and for several strategy symbols including
XBW, XHD and XRI. RBA table F7 is monthly and its chart-pack accumulation
series is restricted. RBA daily government yields are a different measurement
from bond total-return index levels. Use the public materials for cross-checks
where permitted. Sources are the
[ASX index family](https://www.asx.com.au/investors/learn-about-our-investment-solutions/indices),
[RBA data availability](https://www.rba.gov.au/chart-pack/data-availability.html),
[RBA F7 notes](https://www.rba.gov.au/statistics/tables/pdf/f07.pdf),
and [deListed corporate-action archive](https://www.delisted.com.au/capital-gains-tax/corporate-actions).

### Default workflow

1. Discover changes daily through the existing EODHD listings call. Affected
   symbols expose an inventory review status alongside their corporate actions.
2. Import an authorised local copy of the ASX code-change page with
   `asx-data-feed import-asx-code-changes PATH`. Import verified removals,
   completed mergers and admission or conversion notices with
   `asx-data-feed import-listing-reference PATH`.
3. Import the authorised local workbook each month with
   `asx-data-feed import-lic-report PATH --period YYYY-MM-01 --source URL`.
   The importer records the source and preserves verified notice overrides.
4. Keep `ASX_REFERENCE_AUTOMATION=false` unless existing permissions explicitly
   allow automated access and use of the ASX pages and feeds involved. This is
   independent of the EODHD benchmark licence. See the
   [ASX public-site terms](https://www.asx.com.au/legals/terms-of-use).

Existing subscriptions provide the live benchmark and archive inputs.
The local reference workflow requires review time and adds no provider fees.

## Production closeout for 6 December 2026

| Area | Verified production result |
| --- | --- |
| Australian benchmarks | 31 tickers with full available daily histories. The authenticated service returned current stored closes for XAO, XFL, XJO, XJOAI and XKO. |
| Prices and delisted archive | All 2,418 price-history jobs and 2,097 archive jobs finished. Across the archive, 2,087 ticker jobs contributed 5,421,981 valid daily bars. Ten returned no valid bars. A further 6,009 malformed price or split entries were recorded in the rejection audit. |
| Listing identity | Imported 630 ticker changes and 260 name changes from dated records spanning 2018–2026. Four verified merger records and one verified removal are live. The GUD/AOV API check returned both dated ticker intervals. Older merger and removal coverage depends on confirmed evidence. |
| Franking | Checked 4,508 stored tickers. Saved 7,712 credit values across 507 tickers. Explicitly unavailable results cover 1,366 tickers. Another 1,119 results remain deferred after repeated unresolved responses, including a final retry of the 18 active listings in that group. Unavailable fields remain null. |
| LICs | The October 2026 snapshot provided 67 classifications. All 67 are visible through the inventory. Admission and conversion events can update classification between snapshots through the local reference importer. |

The archive pass used the existing allowances. SQLite source checks use
indexed ranges so the single-source constraint remains practical as history
grows. Invalid rows are counted without discarding valid bars. The franking
worker records confirmed billing, keeps unresolved jobs retryable, and
stops claiming more franking jobs in a cycle when the shared quota is busy.

## Follow-up verification for 7 December 2026

- Franking closed 3,411 of 4,509 ticker jobs. That includes 2,023 history
  responses and 1,388 explicitly unavailable results. Of the 1,098 unresolved
  tickers, 19 were active. Targeted retries recovered no additional credits.
  Among 34,128 stored historical dividend records checked, 25,606 had a franked
  percentage, 7,611 had a credit per share, and 6,490 had both.
- The API returned the Allkem to Arcadium Lithium merger and the later Arcadium
  delisting. The two verified events are replayable with
  `asx-data-feed import-listing-reference reference/asx-listing-events-2026-12-07.json`.
  Five recorded mergers have a share exchange ratio and four have an explicit
  consideration type. Cash and mixed-deal coverage remains incomplete.
- The ten archive tickers without valid bars remain gaps. Specialised benchmark
  series beyond the supported set remain deferred pending verified full-history
  coverage under existing rights at no additional cost.
