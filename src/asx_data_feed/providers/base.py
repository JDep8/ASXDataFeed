from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date

from ..models import EodBar


class MarketDataProvider(ABC):
    @abstractmethod
    def fetch_eod(self, symbol: str, start: date, end: date) -> list[EodBar]:
        """Fetch inclusive end-of-day bars for one symbol."""
