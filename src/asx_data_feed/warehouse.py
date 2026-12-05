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
            conn.execute(
                """INSERT INTO sync_cache VALUES (?,?,?,?)
                   ON CONFLICT(kind,symbol) DO UPDATE SET
                     checked_at=excluded.checked_at,payload=excluded.payload""",
                (kind, symbol, time.time(), json.dumps(data, allow_nan=False)),
            )

    def enqueue(self, kind: str, symbol: str, start: str = "") -> dict:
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

    def claim(self) -> dict | None:
        now = time.time()
        with self.database.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """SELECT j.* FROM sync_jobs j LEFT JOIN symbol_demand d ON d.symbol=j.symbol
                   WHERE j.state IN ('pending','running','failed') AND j.next_at<=?
                   ORDER BY CASE WHEN j.kind='history' AND d.symbol IS NULL THEN 3
                                 WHEN j.kind IN ('quova','adjustments') THEN 0
                                 WHEN j.kind='history' THEN 1 ELSE 2 END,
                            COALESCE(d.last_requested,0) DESC, COALESCE(d.requests,0) DESC
                   LIMIT 1""",
                (now,),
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
    ) -> None:
        now = time.time()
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
                conn.execute(
                    """INSERT INTO quova_daily_credits VALUES (?,?)
                       ON CONFLICT(day) DO UPDATE SET calls=calls+excluded.calls""",
                    (day.isoformat(), cost),
                )
            conn.execute(
                """INSERT INTO request_quota VALUES (?,?,?)
                   ON CONFLICT(provider,period) DO UPDATE SET calls=calls+excluded.calls""",
                (provider, period, cost),
            )
            conn.execute("INSERT INTO quota_requests VALUES (?,?)", (provider, now))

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
