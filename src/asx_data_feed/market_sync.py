"""Manage scheduled market refresh, durable enrichment jobs, and retries."""

from __future__ import annotations

import logging
import time
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import enrichment
from .config import Settings
from .ingestion import default_history_start
from .models import EodBar
from .providers.eodhd import EodhdProvider, ProviderError
from .providers.quova import fetch_announced_dividends
from .warehouse import QuotaUnavailable, Warehouse, utc_stamp

logger = logging.getLogger(__name__)


def sydney_now() -> datetime:
    """Return the current wall-clock time in the exchange's local time zone."""
    return datetime.now(ZoneInfo("Australia/Sydney"))


class MarketSync:
    """Coordinate quota-aware fetching and independent persistent background jobs."""

    def __init__(self, settings: Settings, warehouse: Warehouse):
        self.settings = settings
        self.store = warehouse
        self.database = warehouse.database
        self.provider = EodhdProvider(
            settings.eodhd_api_token, settings.eodhd_base_url, timeout=12
        )
        utc_day = datetime.now(UTC).date().isoformat()
        try:
            quota = self.provider._request("user")
            used = (
                int(quota["apiRequests"])
                if quota.get("apiRequestsDate") == utc_day
                else 0
            )
            daily_limit = int(quota["dailyRateLimit"])
        except (ProviderError, KeyError, TypeError, ValueError) as exc:
            # The EODHD quota check gates only EODHD jobs. Other providers can
            # still use this worker, and a later scheduled run retries the check.
            self.store.save(
                "provider_status",
                "eodhd",
                {
                    "ok": False,
                    "error": f"EODHD quota check unavailable ({type(exc).__name__})",
                },
            )
            daily_limit = 0
        else:
            self.store.save("provider_status", "eodhd", {"ok": True})
            self.store.reconcile("eodhd", utc_day, used)
        self.backfill_mode = False
        self.utc_day = utc_day
        self.daily_limit = daily_limit
        self.provider.reserve_request = self.reserve_eodhd

    def reserve_eodhd(self, cost: int) -> None:
        if datetime.now(UTC).date().isoformat() != self.utc_day:
            raise QuotaUnavailable(
                "EODHD UTC quota changed; the next worker will reconcile"
            )
        reserve = 1000 if self.backfill_mode else 100
        self.store.reserve("eodhd", self.utc_day, cost, self.daily_limit - reserve, 300)

    def universe(self) -> dict:
        checked, listing = self.store.cached("universe", "AU")
        if listing and time.time() - checked < 86400:
            return listing
        rows = self.provider.fetch_listings("AU", ())
        if len(rows) < 500:
            raise ProviderError("ASX listing response was unexpectedly small")
        listing = {f"{code}.AU": fields for code, fields in rows.items()}
        self.store.save("universe", "AU", listing)
        return listing

    def load_session(self, day: date, listings: dict) -> str:
        day_text = day.isoformat()
        params = {"date": day_text}
        prices = self.provider._request(
            "eod-bulk-last-day/AU", {**params, "filter": "extended"}
        )
        if not isinstance(prices, list) or not prices:
            raise ProviderError("No ASX bulk prices were published")
        dates = {row["date"] for row in prices}
        if dates != {day_text}:
            if len(dates) == 1 and max(dates) < day_text:
                return "previous_session"
            raise ProviderError("ASX bulk response has inconsistent trading dates")
        seen = {}
        market_fields = {}
        for row in prices:
            try:
                symbol = f"{row['code'].upper()}.AU"
                bar = EodBar(
                    symbol=symbol,
                    date=day,
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    adjusted_close=float(row.get("adjusted_close") or row["close"]),
                    volume=int(float(row.get("volume") or 0)),
                    source="eodhd",
                )
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            seen[symbol] = bar
            market_fields[symbol] = {
                field: row.get(field)
                for field in (
                    "MarketCapitalization",
                    "Beta",
                    "ema_50d",
                    "ema_200d",
                    "hi_250d",
                    "lo_250d",
                    "avgvol_14d",
                    "avgvol_50d",
                    "avgvol_200d",
                )
            }
        _, prior = self.store.cached("latest_session", "AU")
        minimum = max(500, int(prior.get("bars", 0) * 0.75))
        if len(seen) < minimum:
            raise ProviderError(f"ASX bulk price coverage too small: {len(seen)} bars")
        self.database.upsert_bars(
            tuple(seen.values()),
            listings={
                symbol: listings[symbol] for symbol in seen if symbol in listings
            },
            overwrite=False,
        )
        self.store.save("bulk_details", day_text, market_fields)
        for action in ("dividends", "splits"):
            events = self.provider._request(
                "eod-bulk-last-day/AU", {**params, "type": action}
            )
            if not isinstance(events, list) or any(
                row.get("date") != day_text for row in events
            ):
                raise ProviderError(f"Wrong session in ASX bulk {action}")
            for row in events:
                if row.get("code"):
                    self.store.enqueue("adjustments", f"{row['code'].upper()}.AU")
            self.store.save(f"bulk_{action}", day_text, {"events": events})
        result = {
            "date": day_text,
            "bars": len(seen),
            "invalid_rows": len(prices) - len(seen),
        }
        self.store.save("session", day_text, result)
        if day_text >= prior.get("date", ""):
            self.store.save("latest_session", "AU", result)
        logger.info("ASX session %s saved: %s bars", day_text, len(seen))
        return "complete"

    def refresh_market(self, now: datetime, *, force: date | None = None) -> None:
        lease = self.store.acquire("market", 900)
        if lease is None:
            return
        try:
            self._refresh_market(now, force=force)
        finally:
            self.store.release("market", lease)

    def _refresh_market(self, now: datetime, *, force: date | None = None) -> None:
        today = now.date()
        if force is not None:
            if force > today:
                raise ValueError("Cannot refresh a future ASX session")
            result = self.load_session(force, self.universe())
            if result != "complete":
                raise ProviderError("Requested ASX session is not yet available")
            return
        target = (
            today
            if now.hour >= 16 and now.minute >= 30 or now.hour >= 17
            else today - timedelta(days=1)
        )
        target = enrichment.session_on_or_before(self.store, target)
        _, latest = self.store.cached("latest_session", "AU")
        start = (
            date.fromisoformat(latest["date"]) + timedelta(days=1) if latest else target
        )
        listings = self.universe() if start <= target else None
        day = start
        attempted = 0
        while day <= target and attempted < 4:
            if enrichment.session_on_or_before(self.store, day) == day:
                checked, marker = self.store.cached("session", day.isoformat())
                if not marker.get("bars") and time.time() - checked >= 2700:
                    attempted += 1
                    try:
                        if self.load_session(day, listings) == "previous_session":
                            self.store.save(
                                "session", day.isoformat(), {"status": "not_published"}
                            )
                    except (ProviderError, QuotaUnavailable) as exc:
                        self.store.save(
                            "session",
                            day.isoformat(),
                            {"status": "retry", "error": str(exc)},
                        )
                        logger.warning("ASX session %s pending: %s", day, exc)
                        break
            day += timedelta(days=1)
        # Recover unresolved older days even after a newer session was committed.
        with self.database.connect() as conn:
            unresolved = conn.execute(
                """SELECT symbol FROM sync_cache WHERE kind='session' AND symbol<?
                   AND json_extract(payload,'$.status') IN ('retry','not_published')
                   AND checked_at<? ORDER BY symbol LIMIT 2""",
                (target.isoformat(), time.time() - 86400),
            ).fetchall()
        for row in unresolved:
            day = date.fromisoformat(row["symbol"])
            try:
                if (
                    self.load_session(day, listings or self.universe())
                    == "previous_session"
                ):
                    self.store.save(
                        "session", day.isoformat(), {"status": "no_session_reported"}
                    )
            except ProviderError as exc:
                self.store.save(
                    "session", day.isoformat(), {"status": "retry", "error": str(exc)}
                )
                logger.warning("ASX session %s pending: %s", day, exc)

    def load_history(
        self, symbol: str, requested_start: date, today: date, *, repair: bool = False
    ) -> None:
        _, prior = self.store.cached("coverage", symbol)
        first_bar = self.database.history(symbol, limit=1)
        prior_start = date.fromisoformat(prior["start"]) if prior else requested_start
        start = min(requested_start, prior_start)
        if repair and first_bar:
            start = min(start, date.fromisoformat(first_bar[0]["trading_date"]))
        end = today
        if prior and not repair:
            prior_through = date.fromisoformat(prior["through"])
            if requested_start < prior_start and prior_through >= today - timedelta(
                days=1
            ):
                end = prior_start - timedelta(days=1)
            elif requested_start >= prior_start:
                start = prior_through + timedelta(days=1)
                if start > today:
                    return
        bars = self.provider.fetch_eod(symbol, start, end)
        if not bars and not self.database.latest_bar(symbol):
            raise ProviderError("EODHD did not return any stored trading history")
        if bars:
            listing = self.universe().get(symbol)
            self.database.upsert_bars(
                bars, listings={symbol: listing} if listing else None
            )
        through = max(
            today if end == today else end,
            date.fromisoformat(prior["through"]) if prior else end,
        )
        self.store.save(
            "coverage",
            symbol,
            {
                "start": min(start, prior_start).isoformat(),
                "through": through.isoformat(),
            },
        )

    def load_dividends(self, symbol: str, today: date) -> None:
        earliest = self.database.history(symbol, limit=1)
        if not earliest:
            raise ProviderError("Symbol needs a price snapshot first")
        start = min(
            default_history_start(today, 10),
            date.fromisoformat(earliest[0]["trading_date"]),
        )
        events = self.provider.fetch_dividends(symbol, start, today)
        checked, old = self.store.cached("dividends", symbol)
        self.store.save("dividends", symbol, {"events": events})
        if checked and old["events"] != events:
            self.store.enqueue("adjustments", symbol)

    def load_quova(self, symbols: tuple[str, ...], today: date) -> None:
        if not self.settings.quova_api_key:
            raise ProviderError("Quova key is not configured")
        self.store.reserve(
            "quova",
            today.strftime("%Y-%m"),
            len(symbols),
            self.settings.quova_monthly_credits,
            10,
        )
        try:
            results = fetch_announced_dividends(
                self.settings.quova_api_key, symbols, today
            )
        except ProviderError as exc:
            self.store.save(
                "provider_status", "quova", {"ok": False, "error": str(exc)}
            )
            raise
        self.store.save("provider_status", "quova", {"ok": True})
        for symbol, events in results.items():
            self.store.save("quova", symbol, {"events": events})
        if any(symbol not in results for symbol in symbols):
            raise ProviderError("Quova did not resolve one or more ASX symbols")

    def run_job(self, job: dict, today: date) -> None:
        kind, symbol = job["kind"], job["symbol"]
        if kind.startswith("research:"):
            enrichment.refresh(self, kind.removeprefix("research:"), symbol, today)
        elif kind in {"history", "adjustments"}:
            start = (
                date.fromisoformat(job["start"])
                if job["start"]
                else default_history_start(today, 10)
            )
            self.load_history(symbol, start, today, repair=kind == "adjustments")
            if kind == "adjustments" or not self.store.cached("dividends", symbol)[0]:
                self.load_dividends(symbol, today)
        elif kind == "dividends":
            self.load_dividends(symbol, today)
        elif kind == "splits":
            start = default_history_start(today, 10)
            events = self.provider._fetch("splits", symbol, start, today)
            checked, old = self.store.cached("splits", symbol)
            self.store.save(
                "splits", symbol, {"through": today.isoformat(), "events": events}
            )
            if (not checked and events) or (checked and old.get("events") != events):
                self.store.enqueue("adjustments", symbol)
        elif kind == "quova":
            self.load_quova((symbol,), today)
        elif kind == "delayed_quote":
            self.store.save(kind, symbol, self.provider.fetch_delayed_quote(symbol))
        elif kind == "listing":
            self.universe()
        elif kind == "market":
            self.refresh_market(sydney_now())
        else:
            raise ValueError(f"Unknown job kind: {kind}")

    def queue_backfill(self, today: date) -> None:
        start = default_history_start(today, 10).isoformat()
        with self.database.connect() as conn:
            tickers = conn.execute(
                """WITH inventory AS (
                   SELECT symbol FROM symbols UNION
                   SELECT j.key FROM sync_cache, json_each(payload) j WHERE kind='universe'
                   ) SELECT s.symbol FROM inventory s
                   LEFT JOIN sync_cache c ON c.symbol=s.symbol AND c.kind='coverage'
                   LEFT JOIN symbol_demand d ON d.symbol=s.symbol
                   WHERE (c.symbol IS NULL OR json_extract(c.payload,'$.start')>?)
                   AND NOT EXISTS (SELECT 1 FROM sync_jobs q WHERE q.kind='history'
                     AND q.symbol=s.symbol AND q.state!='done')
                   ORDER BY COALESCE(d.requests,0) DESC, s.symbol LIMIT 150""",
                (start,),
            ).fetchall()
        for row in tickers:
            self.store.enqueue("history", row["symbol"], start)

    def worker(self, *, seconds: int = 210) -> None:
        end = time.monotonic() + seconds
        now = sydney_now()
        utc_now = datetime.now(UTC)
        try:
            self.refresh_market(now)
        except (ProviderError, QuotaUnavailable) as exc:
            logger.warning("Market refresh deferred: %s", exc)
        if self.settings.quova_api_key:
            enrichment.section(self.store, "sessions", "AU", 7)
            checked, _ = self.store.cached("provider_status", "quova")
            if time.time() - checked > 86400:
                self.store.enqueue("quova", "BHP.AU")
            with self.database.connect() as conn:
                due = conn.execute(
                    """SELECT c.symbol FROM sync_cache c WHERE c.kind='quova'
                       AND c.checked_at<? AND EXISTS (
                           SELECT 1 FROM json_each(c.payload, '$.events') j
                           WHERE json_extract(j.value,'$.payment_date')>=?
                           AND json_extract(j.value,'$.status') IN ('announced','confirmed')
                       ) LIMIT 20""",
                    (time.time() - 86400, now.date().isoformat()),
                ).fetchall()
            for row in due:
                self.store.enqueue("quova", row["symbol"])
        self.backfill_mode = utc_now.hour == 23 and utc_now.minute < 55
        if self.backfill_mode:
            self.queue_backfill(now.date())
        while time.monotonic() < end:
            if self.backfill_mode and datetime.now(UTC).minute >= 55:
                break
            job = self.store.claim()
            if not job:
                break
            try:
                self.run_job(job, now.date())
            except QuotaUnavailable as exc:
                self.store.finish(job, str(exc), quota=True)
                continue
            except (ProviderError, ValueError, KeyError, TypeError, IndexError) as exc:
                self.store.finish(job, str(exc))
                logger.warning(
                    "%s refresh for %s failed: %s", job["kind"], job["symbol"], exc
                )
            except Exception as exc:  # noqa: BLE001 - isolate each provider job
                # A failure in one optional provider must not abort unrelated jobs.
                # Keep unexpected exception details out of logs and dashboard output.
                message = f"Unexpected provider failure ({type(exc).__name__})"
                self.store.finish(job, message)
                logger.error(
                    "%s refresh for %s failed unexpectedly (%s)",
                    job["kind"],
                    job["symbol"],
                    type(exc).__name__,
                )
            else:
                self.store.finish(job)
        self.store.save("worker", "local", {"ok": True})


def freshness(
    warehouse: Warehouse, symbol: str, quote_requested: bool, quova_enabled: bool
) -> dict:
    """Report section freshness and enqueue stale maintenance without waiting."""
    now = time.time()
    result = {}
    current = sydney_now()
    expected_day = current.date()
    if (current.hour, current.minute) < (16, 30):
        expected_day -= timedelta(days=1)
    expected_day = enrichment.session_on_or_before(warehouse, expected_day)
    schedule = {"dividends": 3600, "quova": 86400, "delayed_quote": 90}
    if not quote_requested:
        del schedule["delayed_quote"]
    if not quova_enabled:
        del schedule["quova"]
    for kind, ttl in schedule.items():
        checked, _ = warehouse.cached(kind, symbol)
        row = {"checked_at": utc_stamp(checked), "status": "ready"}
        if now - checked > ttl:
            job = warehouse.enqueue(kind, symbol)
            row.update(status="stale" if checked else "pending", job_id=job["id"])
            if job["state"] == "failed":
                row.update(status="failed", message=job["error"])
        result[kind] = row
    for key, kind, value, ttl in (
        ("listing", "universe", "AU", 86400),
        ("splits", "splits", symbol, 86400),
        ("prices", "latest_session", "AU", 2 * 86400),
    ):
        checked, snapshot = warehouse.cached(kind, value)
        current_enough = checked and (
            snapshot.get("date", "") >= expected_day.isoformat()
            if key == "prices"
            else now - checked <= ttl
        )
        result[key] = {
            "checked_at": utc_stamp(checked),
            "status": "ready" if current_enough else "stale",
        }
        if result[key]["status"] == "stale" and key in {"listing", "prices", "splits"}:
            job_kind = {"listing": "listing", "prices": "market", "splits": "splits"}[
                key
            ]
            result[key]["job_id"] = warehouse.enqueue(job_kind, value)["id"]
    return result
