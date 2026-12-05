"""Provider selection and date-window ingestion for historical and daily bars."""

from __future__ import annotations

import logging
from datetime import date, timedelta

from .config import Settings
from .db import Database
from .providers import EodhdProvider, MarketDataProvider, SimulatedProvider

logger = logging.getLogger(__name__)


def build_provider(settings: Settings) -> MarketDataProvider:
    """Construct the configured provider after validating required settings."""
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
    """Fetch each requested symbol's bars and persist valid observations."""
    real_feed = isinstance(provider, EodhdProvider)
    database.validate_source("eodhd" if real_feed else "simulated")
    listings: dict[str, dict] = {}
    if real_feed:
        by_exchange: dict[str, list[str]] = {}
        for symbol in symbols:
            code, _, exchange = symbol.upper().rpartition(".")
            by_exchange.setdefault(exchange, []).append(code)
        for exchange, codes in by_exchange.items():
            listings.update(
                {
                    f"{code}.{exchange}": details
                    for code, details in provider.fetch_listings(
                        exchange, tuple(codes)
                    ).items()
                }
            )
    counts: dict[str, int] = {}
    for symbol in symbols:
        bars = provider.fetch_eod(symbol, start, end)
        dividends = (
            {symbol: provider.fetch_dividends(symbol, start, end)}
            if real_feed and bars
            else None
        )
        if real_feed and not bars:
            raise RuntimeError(f"No EODHD price history returned for {symbol}")
        ticker = symbol.upper()
        listing = {ticker: listings[ticker]} if ticker in listings else None
        counts[symbol] = database.upsert_bars(
            bars, dividends=dividends, listings=listing
        )
        logger.info("Ingested %d bars for %s", counts[symbol], symbol)
    return counts


def default_history_start(end: date, years: int = 11) -> date:
    """Return an anniversary-safe start date, including leap-day handling."""
    try:
        return end.replace(year=end.year - years)
    except ValueError:
        return end.replace(year=end.year - years, day=28)


def daily_window(database: Database, symbol: str, today: date) -> tuple[date, date]:
    """Choose the missing interval around a target day for incremental refresh."""
    latest = database.latest_bar(symbol)
    start = (
        date.fromisoformat(latest["trading_date"]) + timedelta(days=1)
        if latest
        else today - timedelta(days=14)
    )
    return min(start, today), today
