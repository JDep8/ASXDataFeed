"""Live market-data adapter with quota hooks and sanitized network failures."""

from __future__ import annotations

import json
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from ..models import EodBar
from .base import MarketDataProvider


class ProviderError(RuntimeError):
    """Represent an upstream or validation failure without exposing credentials."""


class EodhdProvider(MarketDataProvider):
    """Fetch and normalize market listings, bars, distributions, and quotes."""

    def __init__(
        self, api_token: str, base_url: str = "https://eodhd.com/api", timeout: int = 30
    ):
        if not api_token:
            raise ValueError("EODHD API token is required")
        self.api_token = api_token
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.reserve_request = None

    def _fetch(self, endpoint: str, symbol: str, start: date, end: date) -> list[dict]:
        parameters = {
            "from": start.isoformat(),
            "to": end.isoformat(),
        }
        if endpoint == "eod":
            parameters["period"] = "d"
        payload = self._request(
            f"{endpoint}/{quote(symbol.upper(), safe='.')}", parameters
        )
        if not isinstance(payload, list):
            raise ProviderError(f"EODHD {endpoint} response was not a list")
        return payload

    def _request(self, path: str, parameters: dict | None = None) -> object:
        if self.reserve_request and path != "user":
            cost = 100 if path.startswith("eod-bulk-last-day/") else 1
            self.reserve_request(5 if path == "news" else cost)
        query = urlencode(
            {
                **(parameters or {}),
                "api_token": self.api_token,
                "fmt": "json",
            }
        )
        url = f"{self.base_url}/{path}?{query}"
        request = Request(
            url, headers={"Accept": "application/json", "User-Agent": "ASXDataFeed/0.1"}
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                payload = json.load(response)
        except HTTPError as exc:
            raise ProviderError(f"EODHD returned HTTP {exc.code}") from None
        except (URLError, TimeoutError, json.JSONDecodeError):
            raise ProviderError("EODHD request or response parsing failed") from None
        return payload

    def fetch_listings(self, exchange: str, codes: tuple[str, ...]) -> dict[str, dict]:
        payload = self._request(
            f"exchange-symbol-list/{quote(exchange, safe='')}",
            {"symbols": ",".join(codes)} if codes else None,
        )
        if not isinstance(payload, list):
            raise ProviderError("EODHD listing response was not a list")
        return {
            row["Code"].upper(): {
                "name": row.get("Name") or None,
                "country": row.get("Country") or None,
                "listing_exchange": row.get("Exchange") or None,
                "currency": row.get("Currency") or None,
                "instrument_type": row.get("Type") or None,
                "isin": row.get("Isin") or None,
            }
            for row in payload
            if isinstance(row, dict) and isinstance(row.get("Code"), str)
        }

    def fetch_delayed_quote(self, symbol: str) -> dict:
        payload = self._request(f"real-time/{quote(symbol.upper(), safe='.')}")
        if not isinstance(payload, dict) or payload.get("code") != symbol.upper():
            raise ProviderError("EODHD did not return a delayed quote for this symbol")
        return {
            "source": "eodhd",
            "delayed": True,
            **{
                field: payload.get(field)
                for field in (
                    "code",
                    "timestamp",
                    "gmtoffset",
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume",
                    "previousClose",
                    "change",
                    "change_p",
                )
            },
        }

    def fetch_dividends(self, symbol: str, start: date, end: date) -> list[dict]:
        events = []
        for row in self._fetch("div", symbol, start, end):
            try:
                ex_date = date.fromisoformat(row["date"])
                if not start <= ex_date <= end:
                    continue
                events.append(
                    {
                        "date": ex_date.isoformat(),
                        "declaration_date": row.get("declarationDate") or None,
                        "record_date": row.get("recordDate") or None,
                        "payment_date": row.get("paymentDate") or None,
                        "period": row.get("period") or None,
                        "amount_per_share": float(row["unadjustedValue"]),
                        "split_adjusted_amount_per_share": float(row["value"]),
                        "currency": row["currency"],
                        "source": "eodhd",
                    }
                )
                percent = parse_franking(row.get("franking"))
                if percent is not None:
                    events[-1]["franked_percent"] = percent
            except (KeyError, TypeError, ValueError):
                raise ProviderError(
                    f"Invalid EODHD dividend row for {symbol}"
                ) from None
        return sorted(events, key=lambda row: row["date"])

    def fetch_eod(
        self,
        symbol: str,
        start: date,
        end: date,
        *,
        benchmark: bool = False,
        rejected_dates: list[str] | None = None,
    ) -> list[EodBar]:
        payload = self._fetch("eod", symbol, start, end)
        split_payload = [] if benchmark else self._fetch("splits", symbol, start, end)
        splits: dict[str, float] = {}
        for item in split_payload:
            try:
                numerator, denominator = item["split"].split("/", 1)
                ratio = float(numerator) / float(denominator)
                if ratio <= 0:
                    raise ValueError("split ratio must be positive")
                splits[item["date"]] = ratio
            except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
                if rejected_dates is None:
                    raise ProviderError(
                        f"Invalid EODHD split row for {symbol}"
                    ) from exc
                rejected_dates.append(f"split:{item.get('date') or 'unknown'}")
        bars: list[EodBar] = []
        for item in payload:
            try:
                bars.append(
                    EodBar(
                        symbol=symbol.upper(),
                        date=date.fromisoformat(item["date"]),
                        open=float(item["open"]),
                        high=float(item["high"]),
                        low=float(item["low"]),
                        close=float(item["close"]),
                        adjusted_close=float(
                            item.get("adjusted_close") or item["close"]
                        ),
                        volume=int(float(item.get("volume") or 0)),
                        dividend=0,
                        split_ratio=splits.get(item["date"], 1.0),
                        source="eodhd",
                    )
                )
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                if rejected_dates is None:
                    raise ProviderError(
                        f"Invalid EODHD price row for {symbol}"
                    ) from exc
                rejected_dates.append(str(item.get("date") or "unknown"))
        return bars


def parse_franking(value: object) -> float | None:
    try:
        percent = float(str(value).strip().removesuffix("%"))
    except ValueError:
        return None
    return percent if 0 <= percent <= 100 else None
