from __future__ import annotations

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
"""


class Database:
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

    def upsert_bars(self, bars: Sequence[EodBar]) -> int:
        if not bars:
            return 0
        now = datetime.now(UTC).isoformat()
        symbols = sorted({bar.symbol.upper() for bar in bars})
        with self.connect() as connection:
            connection.executemany(
                """INSERT INTO symbols(symbol, updated_at) VALUES (?, ?)
                   ON CONFLICT(symbol) DO UPDATE SET updated_at=excluded.updated_at""",
                [(symbol, now) for symbol in symbols],
            )
            connection.executemany(
                """INSERT INTO eod_prices(
                       symbol, trading_date, open, high, low, close, adjusted_close,
                       volume, dividend, split_ratio, source, ingested_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(symbol, trading_date) DO UPDATE SET
                       open=excluded.open, high=excluded.high, low=excluded.low,
                       close=excluded.close, adjusted_close=excluded.adjusted_close,
                       volume=excluded.volume, dividend=excluded.dividend,
                       split_ratio=excluded.split_ratio,
                       source=excluded.source, ingested_at=excluded.ingested_at""",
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
