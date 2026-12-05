# DailyBars client workflows

All examples are relative to the HTTPS base URL in the external Postman
environment. Dates use `YYYY-MM-DD`. Authenticate using the credentials
configured in that environment.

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
`price`, `total_return`, and `volatility`. Example tickers include:

| Ticker | Series |
| --- | --- |
| `XAO` | All Ordinaries |
| `XFL` | ASX 50 |
| `XJO` | ASX 200 price index |
| `XJOAI` | ASX 200 accumulation index |
| `XKO` | ASX 300 |

Fetch `GET /v1/prices/XJO/history?start=2026-11-01&end=2026-12-04` for
daily price levels, and request the same dates for `XJOAI` for total-return
levels. For the latest close use `GET /v1/prices/XJO/latest`. For long
histories, start at the inventory item's `first_date`, set `limit=5000`,
and paginate by moving `start` to the calendar day after the last returned
`trading_date`. Align the daily rows on common trading dates, then rebase
each series to its own first common close for a percentage comparison.
Coverage can start on different dates.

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
Use the returned `symbol` on the usual price and snapshot routes. A
classification can be null when unavailable.
