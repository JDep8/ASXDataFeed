"""SQLite schema and persistence for listings, daily bars, and historical events."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

from .models import EodBar

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS symbols (
    symbol TEXT PRIMARY KEY,
    name TEXT,
    exchange TEXT NOT NULL DEFAULT 'AU',
    currency TEXT NOT NULL DEFAULT 'AUD',
    active INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS eod_prices (
    symbol TEXT NOT NULL REFERENCES symbols(symbol),
    trading_date TEXT NOT NULL,
    open REAL NOT NULL CHECK (open > 0),
    high REAL NOT NULL CHECK (high > 0),
    low REAL NOT NULL CHECK (low > 0),
    close REAL NOT NULL CHECK (close > 0),
    adjusted_close REAL NOT NULL CHECK (adjusted_close > 0),
    volume INTEGER NOT NULL CHECK (volume >= 0),
    dividend REAL NOT NULL DEFAULT 0 CHECK (dividend >= 0),
    split_ratio REAL NOT NULL DEFAULT 1 CHECK (split_ratio > 0),
    source TEXT NOT NULL,
    ingested_at TEXT NOT NULL,
    PRIMARY KEY (symbol, trading_date)
);
CREATE INDEX IF NOT EXISTS idx_eod_prices_date ON eod_prices(trading_date);
CREATE TABLE IF NOT EXISTS dividend_history (
    symbol TEXT PRIMARY KEY REFERENCES symbols(symbol),
    events_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS symbol_listings (
    symbol TEXT PRIMARY KEY REFERENCES symbols(symbol),
    metadata_json TEXT NOT NULL
);
"""


class Database:
    """Persist and query validated market observations in one SQLite database."""

    def __init__(self, path: Path | str):
        self.path = Path(path)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.executescript(SCHEMA)

    def validate_source(self, source: str) -> None:
        with self.connect() as connection:
            other = connection.execute(
                "SELECT 1 FROM eod_prices WHERE source <> ? LIMIT 1", (source,)
            ).fetchone()
        if other:
            raise ValueError(
                "Database contains prices from another provider. Use a separate database."
            )

    def dividend_history(self, symbol: str) -> list[dict]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT events_json FROM dividend_history WHERE symbol=?",
                (symbol.upper(),),
            ).fetchone()
        return json.loads(row["events_json"]) if row else []

    def upsert_bars(
        self,
        bars: Sequence[EodBar],
        *,
        dividends: dict[str, list[dict]] | None = None,
        listings: dict[str, dict] | None = None,
        overwrite: bool = True,
    ) -> int:
        if not bars:
            return 0
        now = datetime.now(UTC).isoformat()
        symbols = sorted({bar.symbol.upper() for bar in bars})
        sources = {bar.source for bar in bars}
        if len(sources) != 1:
            raise ValueError("A batch must contain prices from one provider.")
        source = sources.pop()
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute(
                "SELECT 1 FROM eod_prices WHERE source <> ? LIMIT 1", (source,)
            ).fetchone():
                raise ValueError(
                    "Database contains prices from another provider. Use a separate database."
                )
            connection.executemany(
                """INSERT INTO symbols(symbol, updated_at) VALUES (?, ?)
                   ON CONFLICT(symbol) DO UPDATE SET updated_at=excluded.updated_at""",
                [(symbol, now) for symbol in symbols],
            )
            conflict = (
                """DO UPDATE SET
                       open=excluded.open, high=excluded.high, low=excluded.low,
                       close=excluded.close, adjusted_close=excluded.adjusted_close,
                       volume=excluded.volume, dividend=excluded.dividend,
                       split_ratio=excluded.split_ratio, source=excluded.source,
                       ingested_at=excluded.ingested_at"""
                if overwrite
                else """DO UPDATE SET
                       open=excluded.open, high=excluded.high, low=excluded.low,
                       close=excluded.close, volume=excluded.volume,
                       ingested_at=excluded.ingested_at"""
            )
            connection.executemany(
                f"""INSERT INTO eod_prices(
                       symbol, trading_date, open, high, low, close, adjusted_close,
                       volume, dividend, split_ratio, source, ingested_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(symbol, trading_date) {conflict}""",
                [
                    (
                        bar.symbol.upper(),
                        bar.date.isoformat(),
                        bar.open,
                        bar.high,
                        bar.low,
                        bar.close,
                        bar.adjusted_close,
                        bar.volume,
                        bar.dividend,
                        bar.split_ratio,
                        bar.source,
                        now,
                    )
                    for bar in bars
                ],
            )
            if dividends is not None:
                connection.executemany(
                    """INSERT INTO dividend_history(symbol, events_json) VALUES (?, ?)
                       ON CONFLICT(symbol) DO UPDATE SET events_json=excluded.events_json""",
                    [
                        (symbol.upper(), json.dumps(events))
                        for symbol, events in dividends.items()
                    ],
                )
            if listings:
                connection.executemany(
                    """INSERT INTO symbol_listings(symbol, metadata_json) VALUES (?, ?)
                       ON CONFLICT(symbol) DO UPDATE SET metadata_json=excluded.metadata_json""",
                    [
                        (symbol, json.dumps(details))
                        for symbol, details in listings.items()
                    ],
                )
                connection.executemany(
                    """UPDATE symbols SET name=COALESCE(?, name), currency=COALESCE(?, currency)
                       WHERE symbol=?""",
                    [
                        (details["name"], details["currency"], symbol)
                        for symbol, details in listings.items()
                    ],
                )
        return len(bars)

    def list_symbols(self) -> list[dict]:
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT s.symbol, s.name, s.exchange, s.currency, s.active,
                          MIN(p.trading_date) AS first_date,
                          MAX(p.trading_date) AS last_date,
                          COUNT(p.trading_date) AS price_count
                   FROM symbols s LEFT JOIN eod_prices p ON p.symbol=s.symbol
                   GROUP BY s.symbol ORDER BY s.symbol"""
            ).fetchall()
        return [dict(row) for row in rows]

    def symbol_metadata(self, symbol: str) -> dict:
        with self.connect() as connection:
            row = connection.execute(
                """SELECT s.name, s.exchange, s.currency, s.active, s.updated_at,
                          l.metadata_json
                   FROM symbols s LEFT JOIN symbol_listings l ON l.symbol=s.symbol
                   WHERE s.symbol=?""",
                (symbol.upper(),),
            ).fetchone()
        if not row:
            return {}
        metadata = dict(row)
        metadata["listing"] = json.loads(metadata.pop("metadata_json") or "null")
        return metadata

    def latest_bar(self, symbol: str) -> dict | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM eod_prices WHERE symbol=? ORDER BY trading_date DESC LIMIT 1",
                (symbol.upper(),),
            ).fetchone()
        return dict(row) if row else None

    def history(
        self,
        symbol: str,
        start: date | None = None,
        end: date | None = None,
        limit: int = 1000,
    ) -> list[dict]:
        clauses = ["symbol=?"]
        parameters: list[object] = [symbol.upper()]
        if start:
            clauses.append("trading_date>=?")
            parameters.append(start.isoformat())
        if end:
            clauses.append("trading_date<=?")
            parameters.append(end.isoformat())
        parameters.append(limit)
        query = f"SELECT * FROM eod_prices WHERE {' AND '.join(clauses)} ORDER BY trading_date LIMIT ?"
        with self.connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [dict(row) for row in rows]

    def all_history(self, symbol: str) -> list[dict]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM eod_prices WHERE symbol=? ORDER BY trading_date",
                (symbol.upper(),),
            ).fetchall()
        return [dict(row) for row in rows]
