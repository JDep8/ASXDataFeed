"""Seed isolated synthetic histories for regression and API examples."""

from __future__ import annotations

from datetime import date, timedelta

from .db import Database
from .ingestion import default_history_start, ingest
from .providers.simulated import SimulatedProvider

DEMO_SYMBOLS = {
    "LONG.AU": 11,
    "MID8.AU": 8,
    "MID4.AU": 4,
}
NEW_SYMBOL = "NEW.AU"
DEMO_SYMBOL_NAMES = {
    "LONG.AU": "Long History (Demo)",
    "MID8.AU": "Eight-Year History (Demo)",
    "MID4.AU": "Four-Year History (Demo)",
    "NEW.AU": "New Listing (Demo)",
}


def seed_demo_database(database: Database, as_of: date) -> dict[str, int]:
    """Seed synthetic histories that exercise each historical price availability boundary."""
    provider = SimulatedProvider()
    counts: dict[str, int] = {}
    for symbol, years in DEMO_SYMBOLS.items():
        counts.update(
            ingest(
                database,
                provider,
                (symbol,),
                default_history_start(as_of, years),
                as_of,
            )
        )
    counts.update(
        ingest(database, provider, (NEW_SYMBOL,), as_of - timedelta(days=60), as_of)
    )
    return counts
