# DailyBars client workflows

All examples are relative to the HTTPS base URL in the external Postman
environment. Dates use `YYYY-MM-DD`. Authenticate using the credentials
configured in that environment.

Backfills use the existing v1 response structure. Expect data availability
and coverage to improve as jobs finish, including nullable franking fields
and archived price intervals.

## Find franking on a dividend

Request `GET /v1/returns/BHP.AU` and inspect `dividends.past[]`. Match the
dividend using `date`, `currency`, and `amount_per_share`. Read
`franked_percent` as a percentage from 0 to 100 and
`franking_credit_per_share` as a currency amount per share. A numeric zero is
a known zero. A null or absent field means unavailable. Carry that unknown
state into the after-tax card. For upcoming payments, use
`dividends.expected.items[]` when the expected section is available.

## Compare an Australian benchmark

Request `GET /v1/symbols` and select items with
`instrument_type == "benchmark"`. Use `return_type` to distinguish
`price`, `total_return`, and `volatility`. The Australian benchmark catalogue is listed below.

| Ticker | Series | Return type |
| --- | --- | --- |
| `XAO` | All Ordinaries | `price` |
| `XTL` | ASX 20 | `price` |
| `XFL` | ASX 50 | `price` |
| `XTO` | ASX 100 | `price` |
| `XJO` | ASX 200 | `price` |
| `XJOAI` | ASX 200 Accumulation | `total_return` |
| `XKO` | ASX 300 | `price` |
| `XMD` | ASX MidCap 50 | `price` |
| `XSO` | ASX Small Ordinaries | `price` |
| `XEC` | ASX Emerging Companies | `price` |
| `XJR` | ASX 200 Resources | `price` |
| `XPJ` | ASX 200 A-REIT | `price` |
| `XTX` | ASX All Technology | `price` |
| `VIX` | ASX 200 VIX | `volatility` |
| `XBK` | ASX 200 Banks | `price` |
| `XDJ` | ASX 200 Consumer Discretionary | `price` |
| `XEJ` | ASX 200 Energy | `price` |
| `XFJ` | ASX 200 Financials | `price` |
| `XHJ` | ASX 200 Health Care | `price` |
| `XIJ` | ASX 200 Information Technology | `price` |
| `XMJ` | ASX 200 Materials | `price` |
| `XNJ` | ASX 200 Industrials | `price` |
| `XSJ` | ASX 200 Consumer Staples | `price` |
| `XTJ` | ASX 200 Telecommunication Services | `price` |
| `XUJ` | ASX 200 Utilities | `price` |
| `XGD` | All Ordinaries Gold | `price` |
| `XAF` | ASX All Australian 50 | `price` |
| `XAT` | ASX All Australian 200 | `price` |
| `XDI` | ASX Dividend Opportunities | `price` |
| `XMM` | ASX 300 Metals and Mining | `price` |
| `XXJ` | ASX 200 Financials ex A-REIT | `price` |

Fetch `GET /v1/prices/XJO/history?start=2026-11-01&end=2026-12-04` for
daily price levels, and request the same dates for `XJOAI` for total-return
levels. For the latest close use `GET /v1/prices/XJO/latest`. For long
histories, start at the inventory item's `first_date`, set `limit=5000`,
and paginate by moving `start` to the calendar day after the last returned
`trading_date`. Align the daily rows on common trading dates, then rebase
each series to its own first common close for a percentage comparison.
Coverage can start on different dates. Treat a date with no stored close as a
gap. A volatility index is a separate indicator and should use its own axis.

## Follow a historic holding

Request `GET /v1/symbols/MLT.AU/corporate-actions` with the original ticker.
Read confirmed events from `items`. A `rename` links a ticker to its
`successor` on the `effective_date`. A `merger` may include a successor
and verified consideration fields. Use the deal terms to follow a holding
into its successor while retaining each instrument's separate price history.

Retrieve an older listing using
`GET /v1/prices/MLT.AU/history?as_of=2021-08-20&start=2021-08-01&end=2021-08-31`.
`as_of` selects which listing a ticker referred to on that date. The date
range selects the bars. See each bar's `symbol` for the ticker associated
with that row. In the inventory, `active=0` identifies an inactive listing
and its stored history remains queryable. A `404` on a history request means
no stored bars match the request. An empty event list means no verified event
is currently recorded.

## Identify listed investment companies

Request `GET /v1/symbols` and filter `items` to
`instrument_type == "LIC"`. For current LICs also require `active=1`.
Use the returned `symbol` on the usual price and snapshot routes. For example, `AFI.AU` is a listed investment company. A classification can be
null when unavailable.
