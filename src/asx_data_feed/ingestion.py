from __future__ import annotations

import logging
from datetime import date, timedelta

from .config import Settings
from .db import Database
from .providers import EodhdProvider, MarketDataProvider, SimulatedProvider

logger = logging.getLogger(__name__)


def build_provider(settings: Settings) -> MarketDataProvider:
    settings.validate_provider()
    if settings.provider == "eodhd":
        return EodhdProvider(settings.eodhd_api_token or "", settings.eodhd_base_url)
    return SimulatedProvider()


def ingest(
    database: Database,
    provider: MarketDataProvider,
    symbols: tuple[str, ...],
    start: date,
    end: date,
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for symbol in symbols:
        bars = provider.fetch_eod(symbol, start, end)
        counts[symbol] = database.upsert_bars(bars)
        logger.info("Ingested %d bars for %s", counts[symbol], symbol)
    return counts


def default_history_start(end: date, years: int = 11) -> date:
    try:
        return end.replace(year=end.year - years)
    except ValueError:
        return end.replace(year=end.year - years, day=28)


def daily_window(database: Database, symbol: str, today: date) -> tuple[date, date]:
    latest = database.latest_bar(symbol)
    start = (
        date.fromisoformat(latest["trading_date"]) + timedelta(days=1)
        if latest
        else today - timedelta(days=14)
    )
    return min(start, today), today
