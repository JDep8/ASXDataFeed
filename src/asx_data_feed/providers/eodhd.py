from __future__ import annotations

import json
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from ..models import EodBar
from .base import MarketDataProvider


class ProviderError(RuntimeError):
    pass


class EodhdProvider(MarketDataProvider):
    def __init__(
        self, api_token: str, base_url: str = "https://eodhd.com/api", timeout: int = 30
    ):
        if not api_token:
            raise ValueError("EODHD API token is required")
        self.api_token = api_token
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _fetch(self, endpoint: str, symbol: str, start: date, end: date) -> list[dict]:
        parameters = {
            "api_token": self.api_token,
            "fmt": "json",
            "from": start.isoformat(),
            "to": end.isoformat(),
        }
        if endpoint == "eod":
            parameters["period"] = "d"
        query = urlencode(parameters)
        url = f"{self.base_url}/{endpoint}/{quote(symbol.upper(), safe='.')}?{query}"
        request = Request(
            url, headers={"Accept": "application/json", "User-Agent": "ASXDataFeed/0.1"}
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                payload = json.load(response)
        except HTTPError as exc:
            raise ProviderError(f"EODHD returned HTTP {exc.code}") from exc
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ProviderError(f"EODHD request failed: {exc}") from exc
        if not isinstance(payload, list):
            raise ProviderError(f"EODHD {endpoint} response was not a list")
        return payload

    def fetch_eod(self, symbol: str, start: date, end: date) -> list[EodBar]:
        payload = self._fetch("eod", symbol, start, end)
        split_payload = self._fetch("splits", symbol, start, end)
        splits: dict[str, float] = {}
        for item in split_payload:
            try:
                numerator, denominator = item["split"].split("/", 1)
                ratio = float(numerator) / float(denominator)
                if ratio <= 0:
                    raise ValueError("split ratio must be positive")
                splits[item["date"]] = ratio
            except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
                raise ProviderError(f"Invalid EODHD split row for {symbol}") from exc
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
            except (KeyError, TypeError, ValueError) as exc:
                raise ProviderError(f"Invalid EODHD price row for {symbol}") from exc
        return bars
