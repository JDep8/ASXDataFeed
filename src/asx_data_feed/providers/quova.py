"""Fetch and normalize announced distribution events for requested symbols."""

from __future__ import annotations

import json
from datetime import date, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .eodhd import ProviderError


def fetch_announced_dividends(
    key: str,
    symbols: tuple[str, ...],
    today: date,
    *,
    start: date | None = None,
    usage: list[int] | None = None,
    failures: dict[str, str] | None = None,
    identifiers: dict[str, str] | None = None,
) -> dict[str, list[dict]]:
    """Fetch upcoming and recently announced per-symbol distribution events."""
    names = {f"ASX:{symbol.removesuffix('.AU')}": symbol for symbol in symbols}
    requested = {
        (identifiers or {}).get(symbol, canonical): symbol
        for canonical, symbol in names.items()
    }
    returned_names = {key.upper(): value for key, value in (names | requested).items()}
    query = urlencode(
        {
            "symbols": ",".join(requested),
            "from": (start or today - timedelta(days=180)).isoformat(),
            "to": (today if start else today + timedelta(days=365)).isoformat(),
        }
    )
    request = Request(
        f"https://api.quova.io/v1/dividends?{query}",
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
    )
    try:
        with urlopen(request, timeout=45 if start else 15) as response:
            payload = json.load(response)
    except HTTPError as exc:
        raise ProviderError(f"Quova returned HTTP {exc.code}") from None
    except TimeoutError:
        raise ProviderError("Quova request timed out") from None
    except URLError as exc:
        raise ProviderError(
            f"Quova connection failed ({type(exc.reason).__name__})"
        ) from None
    except ValueError:
        raise ProviderError("Quova returned invalid JSON") from None

    credits = (payload.get("meta") or {}).get("credits")
    if usage is not None and type(credits) is int and credits >= 0:
        usage.append(credits)
    if failures is not None:
        for error in payload.get("errors") or ():
            symbol = returned_names.get(str(error.get("symbol", "")).upper())
            if symbol and isinstance(error.get("code"), str):
                failures[symbol] = error["code"]
    results = {}
    for listing in payload.get("data", []):
        instrument = listing.get("instrument") or {}
        symbol = returned_names.get(str(listing.get("symbol", "")).upper())
        symbol = symbol or returned_names.get(str(instrument.get("symbol", "")).upper())
        if not symbol:
            continue
        events = []
        for item in listing.get("dividends", []):
            au = item.get("au") or {}
            events.append(
                {
                    "ex_date": item.get("exDate"),
                    "record_date": item.get("recordDate"),
                    "declared_date": item.get("declaredDate"),
                    "payment_date": item.get("payDate"),
                    "amount_per_share": item.get("amount"),
                    "currency": item.get("currency"),
                    "status": item.get("status"),
                    "type": item.get("type"),
                    "franked_percent": au.get("frankedPct"),
                    "franking_credit_per_share": au.get("frankingCredit"),
                    "source": "quova",
                    "drp": item.get("drp"),
                    "tax_rate_percent": au.get("taxRatePct"),
                    "conduit_foreign_income": au.get("conduitForeignIncome"),
                }
            )
        results[symbol] = events
    return results
