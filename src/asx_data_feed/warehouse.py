"""SQLite-backed cache, durable job queue, quotas, and coverage tracking."""

from __future__ import annotations

import json
import time
from datetime import UTC, date, datetime, timedelta

from .db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS sync_cache (
    kind TEXT NOT NULL, symbol TEXT NOT NULL, checked_at REAL NOT NULL,
    payload TEXT NOT NULL, PRIMARY KEY(kind, symbol)
);
CREATE TABLE IF NOT EXISTS sync_jobs (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, symbol TEXT NOT NULL,
    start TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0, next_at REAL NOT NULL DEFAULT 0,
    error TEXT, UNIQUE(kind, symbol)
);
CREATE TABLE IF NOT EXISTS symbol_demand (
    symbol TEXT PRIMARY KEY, requests INTEGER NOT NULL, last_requested REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS symbol_requests (
    id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, requested_at REAL NOT NULL,
    requested_start TEXT, history_status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS request_quota (
    provider TEXT NOT NULL, period TEXT NOT NULL, calls INTEGER NOT NULL,
    PRIMARY KEY(provider, period)
);
CREATE TABLE IF NOT EXISTS sync_locks (
    name TEXT PRIMARY KEY, expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS quova_daily_credits (
    day TEXT PRIMARY KEY, calls INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS quota_requests (
    provider TEXT NOT NULL, started_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS quota_requests_time ON quota_requests(started_at);
"""


class QuotaUnavailable(RuntimeError):
    """Signal that a job should wait for the next available provider quota."""


class Warehouse:
    """Store cached sections and coordinate retriable work across processes."""

    def __init__(self, database: Database):
        self.database = database

    def initialize(self) -> None:
        with self.database.connect() as conn:
            conn.executescript(SCHEMA)

    def acquire(self, name: str, seconds: int) -> float | None:
        now = time.time()
        until = now + seconds
        with self.database.connect() as conn:
            result = conn.execute(
                """INSERT INTO sync_locks VALUES (?,?)
                   ON CONFLICT(name) DO UPDATE SET expires=excluded.expires
                   WHERE expires<=?""",
                (name, until, now),
            )
            return until if result.rowcount else None

    def release(self, name: str, lease: float) -> None:
        with self.database.connect() as conn:
            conn.execute(
                "DELETE FROM sync_locks WHERE name=? AND expires=?", (name, lease)
            )

    def cached(self, kind: str, symbol: str) -> tuple[float, dict]:
        with self.database.connect() as conn:
            row = conn.execute(
                "SELECT checked_at,payload FROM sync_cache WHERE kind=? AND symbol=?",
                (kind, symbol),
            ).fetchone()
        return (row["checked_at"], json.loads(row["payload"])) if row else (0, {})

    def save(self, kind: str, symbol: str, data: dict) -> None:
        with self.database.connect() as conn:
            if kind == "provider_status":
                if data.get("ok"):
                    data = {**data, "last_success": time.time()}
                else:
                    previous = conn.execute(
                        "SELECT checked_at,payload FROM sync_cache WHERE kind=? AND symbol=?",
                        (kind, symbol),
                    ).fetchone()
                    if previous:
                        old = json.loads(previous["payload"])
                        data = {
                            **data,
                            "last_success": previous["checked_at"]
                            if old.get("ok")
                            else old.get("last_success", 0),
                        }
            conn.execute(
                """INSERT INTO sync_cache VALUES (?,?,?,?)
                   ON CONFLICT(kind,symbol) DO UPDATE SET
                     checked_at=excluded.checked_at,payload=excluded.payload""",
                (kind, symbol, time.time(), json.dumps(data, allow_nan=False)),
            )

    def merge_quova_history(self, symbol, events, today, *, historical):
        """Merge historical and rolling dividend results without erasing known fields."""
        from .dividends import event_key

        with self.database.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT payload FROM sync_cache WHERE kind='quova_history' AND symbol=?",
                (symbol,),
            ).fetchone()
            prior = json.loads(row["payload"]) if row else {}
            merged = {
                (event_key(event), event.get("type")): event
                for event in prior.get("events", [])
            }
            for event in events:
                key = event_key(event)
                if key is None or key[0] > today.isoformat():
                    continue
                identity = (key, event.get("type"))
                old = merged.get(identity, {})
                fields = {
                    field: value for field, value in event.items() if value is not None
                }
                merged[identity] = {**old, **fields}
            payload = {
                "complete": historical or prior.get("complete", False),
                "events": list(merged.values()),
            }
            conn.execute(
                """
                INSERT INTO sync_cache(kind,symbol,checked_at,payload)
                VALUES ('quova_history',?,?,?)
                ON CONFLICT(kind,symbol) DO UPDATE SET checked_at=excluded.checked_at,
                    payload=excluded.payload
            """,
                (symbol, time.time(), json.dumps(payload)),
            )

    def pending_dividend_enrichment(self, today):
        """Select recently updated dividend payers for a credit lookup."""
        with self.database.connect() as conn:
            rows = conn.execute(
                """
                SELECT d.symbol FROM sync_cache d JOIN symbols s ON s.symbol=d.symbol
                LEFT JOIN sync_cache q ON q.kind='quova' AND q.symbol=d.symbol
                WHERE d.kind='dividends' AND s.active=1
                AND d.checked_at > COALESCE(q.checked_at,0)
                AND COALESCE(q.checked_at,0) < ?
                AND EXISTS (SELECT 1 FROM json_each(d.payload,'$.events') e
                    WHERE json_extract(e.value,'$.date') >= date(?, '-45 days'))
                ORDER BY COALESCE(q.checked_at,0) LIMIT 20
            """,
                (time.time() - 86400, today.isoformat()),
            ).fetchall()
        return [row["symbol"] for row in rows]

    def unqueued_archive_symbols(self, symbols):
        """Select a bounded batch of archive tickers without an existing history job."""
        with self.database.connect() as conn:
            return [
                row["symbol"]
                for row in conn.execute(
                    """
                    SELECT a.value AS symbol FROM json_each(?) a
                    WHERE NOT EXISTS (
                        SELECT 1 FROM sync_jobs j WHERE j.symbol=a.value
                        AND j.kind IN ('archived_history','delisted_history')
                    )
                    LIMIT 25
                """,
                    (json.dumps(symbols),),
                )
            ]

    def enqueue(self, kind: str, symbol: str, start: str = "") -> dict:
        """Insert or refresh one durable job for a kind and ticker."""
        with self.database.connect() as conn:
            conn.execute(
                """INSERT INTO sync_jobs(kind,symbol,start) VALUES (?,?,?)
                   ON CONFLICT(kind,symbol) DO UPDATE SET
                     start=CASE WHEN state='done' THEN excluded.start
                                ELSE min(start,excluded.start) END,
                     attempts=CASE WHEN state='done' THEN 0 ELSE attempts END,
                     next_at=CASE WHEN state='done' THEN 0 ELSE next_at END,
                     state=CASE WHEN state='done' THEN 'pending' ELSE state END""",
                (kind, symbol, start),
            )
            return dict(
                conn.execute(
                    "SELECT * FROM sync_jobs WHERE kind=? AND symbol=?", (kind, symbol)
                ).fetchone()
            )

    def claim(
        self, kind: str | None = None, *, exclude_kind: str | None = None
    ) -> dict | None:
        """Lease one ready job and reclaim expired leases after worker interruption."""
        now = time.time()
        with self.database.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """SELECT j.* FROM sync_jobs j LEFT JOIN symbol_demand d ON d.symbol=j.symbol
                   WHERE j.state IN ('pending','running','failed') AND j.next_at<=?
                     AND (? IS NULL OR j.kind=?)
                     AND (? IS NULL OR j.kind<>?)
                     AND NOT (
                       (j.kind IN ('quova','quova_history','research:profiles',
                        'research:corporate-actions','research:metrics','research:sessions','research:earnings')
                        OR j.kind LIKE 'research:%:%')
                       AND EXISTS (SELECT 1 FROM sync_cache WHERE kind='provider_status'
                                   AND symbol='quova' AND (json_extract(payload,'$.paused')=1
                                     OR json_extract(payload,'$.error')='Quova returned HTTP 402'))
                     )
                   ORDER BY CASE WHEN j.kind='history' AND d.symbol IS NULL THEN 3
                                 WHEN j.kind IN ('quova','adjustments') THEN 0
                                 WHEN j.kind='history' THEN 1
                                 WHEN j.kind IN ('quova_history','archived_history') THEN 4 ELSE 2 END,
                            CASE WHEN j.kind='quova_history' THEN j.attempts ELSE 0 END,
                            COALESCE(d.last_requested,0) DESC, COALESCE(d.requests,0) DESC
                   LIMIT 1""",
                (now, kind, kind, exclude_kind, exclude_kind),
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE sync_jobs SET state='running', next_at=? WHERE id=?",
                    (now + 900, row["id"]),
                )
            return dict(row) if row else None

    def finish(
        self, job: dict, error: str | None = None, *, quota: bool = False
    ) -> None:
        with self.database.connect() as conn:
            if error:
                attempts = job["attempts"] + (not quota)
                delay = 900 if quota else min(86400, 60 * 2 ** min(attempts, 10))
                if error.startswith(("HTTP 429", "HTTP 503")):
                    delay = max(delay, 1800 * 2 ** min(attempts - 1, 4))
                conn.execute(
                    "UPDATE sync_jobs SET state=?,attempts=?,next_at=?,error=? WHERE id=?",
                    (
                        "pending" if quota else "failed",
                        attempts,
                        time.time() + delay,
                        error,
                        job["id"],
                    ),
                )
            else:
                conn.execute(
                    """UPDATE sync_jobs SET state=CASE WHEN start=? THEN 'done' ELSE 'pending' END,
                       attempts=0,next_at=0,error=NULL WHERE id=?""",
                    (job["start"], job["id"]),
                )

    def record_request(self, symbol: str, start: str | None, status: str) -> None:
        now = time.time()
        with self.database.connect() as conn:
            conn.execute(
                """INSERT INTO symbol_demand VALUES (?,1,?)
                   ON CONFLICT(symbol) DO UPDATE SET requests=requests+1,
                   last_requested=excluded.last_requested""",
                (symbol, now),
            )
            conn.execute(
                """INSERT INTO symbol_requests(symbol,requested_at,requested_start,history_status)
                   VALUES (?,?,?,?)""",
                (symbol, now, start, status),
            )

    def reconcile(self, provider: str, period: str, used: int) -> None:
        with self.database.connect() as conn:
            conn.execute(
                """INSERT INTO request_quota VALUES (?,?,?)
                   ON CONFLICT(provider,period) DO UPDATE SET calls=max(calls,excluded.calls)""",
                (provider, period, used),
            )

    def reserve(
        self, provider: str, period: str, cost: int, budget: int, rpm: int
    ) -> str | None:
        """Reserve shared request and credit allowance before contacting a feed."""
        now = time.time()
        reserved_day = None
        with self.database.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT calls FROM request_quota WHERE provider=? AND period=?",
                (provider, period),
            ).fetchone()
            used = row["calls"] if row else 0
            conn.execute("DELETE FROM quota_requests WHERE started_at<=?", (now - 60,))
            recent = conn.execute(
                "SELECT count(*) FROM quota_requests WHERE provider=?",
                (provider,),
            ).fetchone()[0]
            if provider == "quova":
                day = datetime.now(UTC).date()
                oldest = (day - timedelta(days=30)).isoformat()
                rolling = conn.execute(
                    "SELECT COALESCE(sum(calls),0) FROM quova_daily_credits WHERE day>=?",
                    (oldest,),
                ).fetchone()[0]
                used = max(used, rolling)
            if used + cost > budget or recent >= rpm:
                raise QuotaUnavailable(f"{provider} quota or rate reserve reached")
            if provider == "quova":
                reserved_day = day.isoformat()
                conn.execute(
                    """INSERT INTO quova_daily_credits VALUES (?,?)
                       ON CONFLICT(day) DO UPDATE SET calls=calls+excluded.calls""",
                    (reserved_day, cost),
                )
            conn.execute(
                """INSERT INTO request_quota VALUES (?,?,?)
                   ON CONFLICT(provider,period) DO UPDATE SET calls=calls+excluded.calls""",
                (provider, period, cost),
            )
            conn.execute("INSERT INTO quota_requests VALUES (?,?)", (provider, now))
        return reserved_day

    def release_quova_credits(self, period: str, day: str, unused: int) -> None:
        """Release the unused part of a successful, metered request reservation."""
        with self.database.connect() as conn:
            conn.execute(
                "UPDATE request_quota SET calls=max(0,calls-?) WHERE provider='quova' AND period=?",
                (unused, period),
            )
            conn.execute(
                "UPDATE quova_daily_credits SET calls=max(0,calls-?) WHERE day=?",
                (unused, day),
            )

    def history_state(
        self,
        symbol: str,
        start: date | None,
        available: bool,
        latest: str | None = None,
    ) -> dict:
        from .ingestion import default_history_start

        _, coverage = self.cached("coverage", symbol)
        anchor = date.fromisoformat(latest) if latest else date.today()
        # Every snapshot also promises reference prices, even for a short daily range.
        reference_start = default_history_start(anchor, 10)
        requested = min(start or reference_start, reference_start).isoformat()
        if (
            coverage
            and coverage["start"] <= requested
            and (not latest or coverage["through"] >= latest)
        ):
            state = {
                "status": "complete",
                "checked_from": coverage["start"],
                "checked_through": coverage["through"],
            }
        else:
            job = self.enqueue("history", symbol, requested)
            state = {
                "status": "failed"
                if job["state"] == "failed"
                else ("partial" if available else "pending"),
                "job_id": job["id"],
                "retry_after_seconds": 60,
            }
            if job["error"]:
                state["message"] = job["error"]
        self.record_request(
            symbol, start.isoformat() if start else None, state["status"]
        )
        return state


def utc_stamp(value: float) -> str | None:
    """Format a Unix timestamp as an ISO-8601 UTC value or return null."""
    return datetime.fromtimestamp(value, UTC).isoformat() if value else None
