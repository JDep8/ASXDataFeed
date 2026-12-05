"""Deterministic synthetic provider used only for demos and regression tests."""

from __future__ import annotations

import hashlib
import math
from datetime import date, timedelta

from ..models import EodBar
from .base import MarketDataProvider


class SimulatedProvider(MarketDataProvider):
    """Deterministic synthetic weekday data for development; never real market data."""

    def fetch_eod(self, symbol: str, start: date, end: date) -> list[EodBar]:
        if end < start:
            return []
        seed = int(hashlib.sha256(symbol.upper().encode()).hexdigest()[:8], 16)
        base = 20.0 + (seed % 18000) / 100
        epoch = date(2000, 1, 3)
        bars: list[EodBar] = []
        current = start
        while current <= end:
            if current.weekday() < 5:
                days = (current - epoch).days
                trend = math.exp(0.00022 * days)
                cycle = 1 + 0.06 * math.sin((days + seed % 365) / 47)
                close = round(base * trend * cycle, 4)
                drift = 0.008 * math.sin((days + seed % 29) / 3)
                open_price = round(close * (1 - drift), 4)
                high = round(max(open_price, close) * 1.012, 4)
                low = round(min(open_price, close) * 0.988, 4)
                dividend = (
                    round(close * 0.006, 4)
                    if current.month in {3, 9} and current.day <= 7
                    else 0.0
                )
                total_return_index = round(close * math.exp(0.04 * days / 365.2425), 4)
                bars.append(
                    EodBar(
                        symbol=symbol.upper(),
                        date=current,
                        open=open_price,
                        high=high,
                        low=low,
                        close=close,
                        adjusted_close=total_return_index,
                        volume=100_000 + ((seed + days * 7919) % 2_000_000),
                        dividend=dividend,
                        source="simulated",
                    )
                )
            current += timedelta(days=1)
        return bars
