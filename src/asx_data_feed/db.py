"""SQLite schema and persistence for listings, daily bars, and historical events."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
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
CREATE INDEX IF NOT EXISTS idx_eod_prices_source ON eod_prices(source);
CREATE TABLE IF NOT EXISTS dividend_history (
    symbol TEXT PRIMARY KEY REFERENCES symbols(symbol),
    events_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS listing_events (
    symbol TEXT NOT NULL,
    effective_date TEXT NOT NULL,
    kind TEXT NOT NULL,
    successor TEXT,
    payload TEXT NOT NULL,
    PRIMARY KEY (symbol, effective_date, kind)
);
CREATE INDEX IF NOT EXISTS listing_event_successor ON listing_events(successor, effective_date);
CREATE TABLE IF NOT EXISTS listing_classifications (
    symbol TEXT NOT NULL,
    origin TEXT NOT NULL,
    type TEXT NOT NULL,
    effective_date TEXT NOT NULL,
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, origin)
);
CREATE TABLE IF NOT EXISTS symbol_listings (
    symbol TEXT PRIMARY KEY REFERENCES symbols(symbol),
    metadata_json TEXT NOT NULL
);
"""

# Two index ranges preserve the single-source invariant without scanning history.
MIXED_PRICE_SOURCE = """
SELECT 1 WHERE EXISTS (SELECT 1 FROM eod_prices WHERE source<?)
            OR EXISTS (SELECT 1 FROM eod_prices WHERE source>?)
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
            other = connection.execute(MIXED_PRICE_SOURCE, (source, source)).fetchone()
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
            if connection.execute(MIXED_PRICE_SOURCE, (source, source)).fetchone():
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

    def save_listing_events(self, events: Sequence[dict]) -> None:
        """Validate and upsert dated listing facts with their evidence links."""
        rows = []
        for event in events:
            kind = event["kind"]
            symbol = event["symbol"].upper()
            successor = (event.get("successor") or "").upper() or None
            day = date.fromisoformat(event["effective_date"]).isoformat()
            if kind not in {"rename", "name_change", "merger", "delisting"}:
                raise ValueError("Unknown listing event type")
            if not symbol.endswith(".AU") or not event["source"].startswith("https://"):
                raise ValueError("A sourced Australian listing event is required")
            if kind in {"rename", "merger"} and (
                not successor or successor == symbol or not successor.endswith(".AU")
            ):
                raise ValueError("A distinct Australian successor is required")
            rows.append((symbol, day, kind, successor, json.dumps(event)))
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO listing_events VALUES (?,?,?,?,?)
                ON CONFLICT(symbol,effective_date,kind) DO UPDATE SET
                    successor=excluded.successor, payload=excluded.payload
            """,
                rows,
            )

    def listing_events(self, symbol: str) -> list[dict]:
        """Return events where the ticker is the affected listing or its successor."""
        with self.connect() as conn:
            return [
                json.loads(row["payload"])
                for row in conn.execute(
                    """
                    SELECT payload FROM listing_events WHERE symbol=? OR successor=?
                    ORDER BY effective_date, kind
                """,
                    (symbol.upper(), symbol.upper()),
                )
            ]

    def retire_listings(self, universe: dict, today: date) -> None:
        """Use verified listing events together with current inventory to set active flags."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT s.symbol FROM symbols s JOIN listing_events e ON s.symbol=e.symbol
                WHERE e.kind IN ('rename','delisting','merger') AND e.effective_date<=?
            """,
                (today.isoformat(),),
            ).fetchall()
            conn.executemany(
                "UPDATE symbols SET active=? WHERE symbol=?",
                [(int(row["symbol"] in universe), row["symbol"]) for row in rows],
            )

    def mark_inactive(self, symbol: str) -> None:
        """Keep stored prices while excluding a confirmed archive ticker from active jobs."""
        with self.connect() as conn:
            conn.execute("UPDATE symbols SET active=0 WHERE symbol=?", (symbol,))

    def save_lic_report(self, symbols: set[str], period: date, source: str) -> None:
        """Replace the monthly LIC classification snapshot atomically."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute("""
                SELECT MAX(effective_date) FROM listing_classifications WHERE origin='report'
            """).fetchone()[0]
            if current and period.isoformat() < current:
                return
            conn.execute("DELETE FROM listing_classifications WHERE origin='report'")
            conn.executemany(
                "INSERT INTO listing_classifications VALUES (?, 'report', 'LIC', ?, ?)",
                [(symbol, period.isoformat(), source) for symbol in symbols],
            )
            conn.executemany(
                """
                DELETE FROM listing_classifications WHERE symbol=? AND origin='notice'
                AND type='LIC' AND effective_date<=?
            """,
                [(symbol, period.isoformat()) for symbol in symbols],
            )

    def save_classification_notice(
        self, symbol, classification, effective_date, source
    ):
        """Preserve a verified listing notice until the matching report confirms it."""
        if classification not in {"LIC", "LIT", "Common Stock"}:
            raise ValueError("Unknown listing classification")
        if not symbol.upper().endswith(".AU") or not source.startswith("https://"):
            raise ValueError("A sourced Australian classification is required")
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO listing_classifications VALUES (?, 'notice', ?, ?, ?)
                ON CONFLICT(symbol,origin) DO UPDATE SET type=excluded.type,
                    effective_date=excluded.effective_date, source=excluded.source
                WHERE excluded.effective_date >= listing_classifications.effective_date
            """,
                (symbol.upper(), classification, effective_date.isoformat(), source),
            )

    def list_symbols(self) -> list[dict]:
        """List stored instruments, classifications, and price coverage."""
        with self.connect() as connection:
            rows = connection.execute(
                """WITH price_coverage AS (
                       SELECT symbol, MIN(trading_date) AS first_date,
                              MAX(trading_date) AS last_date, COUNT(*) AS price_count
                       FROM eod_prices GROUP BY symbol
                   )
                   SELECT s.symbol, s.name, s.exchange, s.currency, s.active,
                          COALESCE(
                            (SELECT type FROM listing_classifications c WHERE c.symbol=s.symbol
                             AND effective_date<=date('now')
                             ORDER BY (origin='notice') DESC, effective_date DESC LIMIT 1),
                            json_extract(l.metadata_json,'$.instrument_type')) AS instrument_type,
                          json_extract(l.metadata_json,'$.return_type') AS return_type,
                          json_extract(l.metadata_json,'$.provider_symbol') AS provider_symbol,
                          p.first_date, p.last_date, COALESCE(p.price_count, 0) AS price_count
                   FROM symbols s LEFT JOIN price_coverage p ON p.symbol=s.symbol
                   LEFT JOIN symbol_listings l ON l.symbol=s.symbol
                   ORDER BY s.symbol"""
            ).fetchall()
        return [dict(row) for row in rows]

    def symbol_metadata(self, symbol: str) -> dict:
        with self.connect() as connection:
            row = connection.execute(
                """SELECT s.name, s.exchange, s.currency, s.active, s.updated_at,
                          l.metadata_json,
                          (SELECT type FROM listing_classifications c WHERE c.symbol=s.symbol
                           AND effective_date<=date('now')
                           ORDER BY (origin='notice') DESC, effective_date DESC LIMIT 1) AS classification
                   FROM symbols s LEFT JOIN symbol_listings l ON l.symbol=s.symbol
                   WHERE s.symbol=?""",
                (symbol.upper(),),
            ).fetchone()
        if not row:
            return {}
        metadata = dict(row)
        metadata["listing"] = json.loads(metadata.pop("metadata_json") or "null")
        classification = metadata.pop("classification")
        if classification:
            metadata["listing"] = {
                **(metadata["listing"] or {}),
                "instrument_type": classification,
            }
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

    def linked_history(self, symbol, start=None, end=None, limit=None, as_of=None):
        """Read date-bounded bars across verified same-listing ticker aliases."""
        with self.connect() as conn:
            spans = self._linked_intervals(conn, symbol.upper(), as_of)
            rows = []
            for ticker, lower, upper in spans:
                rows.extend(
                    conn.execute(
                        """
                    SELECT * FROM eod_prices WHERE symbol=? AND trading_date>=?
                    AND trading_date<? AND trading_date<=? ORDER BY trading_date LIMIT ?
                """,
                        (
                            ticker,
                            max(lower, start.isoformat() if start else lower),
                            upper,
                            end.isoformat() if end else upper,
                            limit if limit is not None else -1,
                        ),
                    )
                )
            rows.sort(key=lambda row: row["trading_date"])
            return [dict(row) for row in rows[:limit]]

    def latest_linked_bar(self, symbol: str, as_of: date | None = None):
        """Find the newest bar for the listing selected by the optional identity date."""
        with self.connect() as conn:
            candidates = []
            for ticker, lower, upper in self._linked_intervals(
                conn, symbol.upper(), as_of
            ):
                row = conn.execute(
                    """
                    SELECT * FROM eod_prices WHERE symbol=? AND trading_date>=?
                    AND trading_date<? ORDER BY trading_date DESC LIMIT 1
                """,
                    (ticker, lower, upper),
                ).fetchone()
                if row:
                    candidates.append(row)
            latest = max(candidates, key=lambda row: row["trading_date"], default=None)
            return dict(latest) if latest else None

    def linked_intervals(self, symbol: str, as_of: date | None = None):
        """Return alias intervals for date-aligned price and dividend lookup."""
        with self.connect() as conn:
            return self._linked_intervals(conn, symbol.upper(), as_of)

    def _linked_intervals(self, conn, symbol, as_of):
        floor, ceiling = "0001-01-01", "9999-12-31"
        metadata = conn.execute(
            "SELECT active FROM symbols WHERE symbol=?", (symbol,)
        ).fetchone()
        if as_of:
            anchor = as_of.isoformat()
        elif metadata and metadata["active"]:
            anchor = ceiling
        else:
            last = conn.execute(
                """
                SELECT MAX(trading_date) FROM eod_prices WHERE symbol=?
            """,
                (symbol,),
            ).fetchone()[0]
            outgoing = conn.execute(
                """
                SELECT MAX(effective_date) FROM listing_events
                WHERE symbol=? AND kind IN ('rename','delisting','merger')
            """,
                (symbol,),
            ).fetchone()[0]
            anchor = last or (
                (date.fromisoformat(outgoing) - timedelta(days=1)).isoformat()
                if outgoing
                else ceiling
            )
        pending = [(symbol, anchor)]
        spans = set()
        while pending:
            ticker, point = pending.pop()
            rows = conn.execute(
                """
                SELECT symbol, successor, effective_date, kind FROM listing_events
                WHERE (symbol=? OR successor=?) AND kind IN ('rename','delisting','merger')
                ORDER BY effective_date
            """,
                (ticker, ticker),
            ).fetchall()
            lower = max(
                [floor]
                + [r["effective_date"] for r in rows if r["effective_date"] <= point]
            )
            upper = min(
                [ceiling]
                + [r["effective_date"] for r in rows if r["effective_date"] > point]
            )
            span = (ticker, lower, upper)
            if span in spans:
                continue
            spans.add(span)
            incoming = [
                r
                for r in rows
                if r["kind"] == "rename"
                and r["successor"] == ticker
                and r["effective_date"] == lower
            ]
            outgoing = [
                r
                for r in rows
                if r["kind"] == "rename"
                and r["symbol"] == ticker
                and r["effective_date"] == upper
            ]
            if len(incoming) == 1:
                prior = date.fromisoformat(lower) - timedelta(days=1)
                pending.append((incoming[0]["symbol"], prior.isoformat()))
            if len(outgoing) == 1:
                pending.append((outgoing[0]["successor"], upper))
        return sorted(spans, key=lambda interval: interval[1])

    def all_history(self, symbol: str) -> list[dict]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM eod_prices WHERE symbol=? ORDER BY trading_date",
                (symbol.upper(),),
            ).fetchall()
        return [dict(row) for row in rows]
