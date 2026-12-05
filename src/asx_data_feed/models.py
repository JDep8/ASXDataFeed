"""Validated data models shared by provider adapters and storage."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True, slots=True)
class EodBar:
    """One normalized daily OHLCV bar with corporate-action adjustments."""

    symbol: str
    date: date
    open: float
    high: float
    low: float
    close: float
    adjusted_close: float
    volume: int
    dividend: float = 0.0
    split_ratio: float = 1.0
    source: str = "unknown"

    def __post_init__(self) -> None:
        if min(self.open, self.high, self.low, self.close, self.adjusted_close) <= 0:
            raise ValueError("price values must be positive")
        if self.volume < 0 or self.dividend < 0 or self.split_ratio <= 0:
            raise ValueError(
                "volume/dividend must be non-negative and split ratio positive"
            )
