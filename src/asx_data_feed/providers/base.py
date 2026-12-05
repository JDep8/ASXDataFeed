"""Provider interface shared by live and synthetic market-data adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date

from ..models import EodBar


class MarketDataProvider(ABC):
    """Required listing, daily-bar, and distribution retrieval operations."""

    @abstractmethod
    def fetch_eod(self, symbol: str, start: date, end: date) -> list[EodBar]:
        """Fetch inclusive end-of-day bars for one symbol."""
