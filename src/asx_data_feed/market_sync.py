"""Manage scheduled market refresh, durable enrichment jobs, and retries."""

from __future__ import annotations

import logging
import time
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import asx_reference, enrichment, research_backup
from .benchmarks import BENCHMARKS
from .config import Settings
from .ingestion import default_history_start
from .models import EodBar
from .providers import quova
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
        current = {f"{code}.AU": fields for code, fields in rows.items()}
        if listing:
            changed = [
                symbol
                for symbol, fields in current.items()
                if symbol not in listing
                or any(
                    fields.get(key) != listing[symbol].get(key)
                    for key in ("name", "isin", "instrument_type")
                )
            ]
            for symbol in changed:
                self.store.save(
                    "inventory_review", symbol, {"status": "listing_changed"}
                )
                if self.settings.asx_reference_automation:
                    self.store.enqueue(
                        "listing_review", symbol, sydney_now().date().isoformat()
                    )
            for symbol in listing.keys() - current.keys():
                self.store.save(
                    "inventory_review", symbol, {"status": "missing_from_inventory"}
                )
            self.store.save(
                "inventory_changes",
                "AU",
                {
                    "changed": changed,
                    "missing": sorted(listing.keys() - current.keys()),
                },
            )
        self.database.retire_listings(current, sydney_now().date())
        self.store.save("universe", "AU", current)
        return current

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
        rejected_dates: list[str] = []
        bars = self.provider.fetch_eod(
            symbol, start, end, rejected_dates=rejected_dates
        )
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
                "rejected_dates": sorted(
                    set(prior.get("rejected_dates", ())) | set(rejected_dates)
                ),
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

    def load_benchmark(self, symbol: str, today: date) -> None:
        """Store full benchmark history initially and overlap recent closes on refresh."""
        name, code, return_type = BENCHMARKS[symbol]
        latest = self.database.latest_bar(symbol)
        start = (
            date.fromisoformat(latest["trading_date"]) - timedelta(days=7)
            if latest
            else date(1900, 1, 1)
        )
        provider_symbol = f"{code}.INDX"
        bars = self.provider.fetch_eod(provider_symbol, start, today, benchmark=True)
        excluded = date(2026, 6, 8)  # ASX cash market closed for King's Birthday.
        bars = [
            replace(bar, symbol=symbol)
            for bar in bars
            if bar.date.weekday() < 5 and bar.date != excluded
        ]
        if not bars:
            raise ProviderError(f"No benchmark history returned for {symbol}")
        self.database.upsert_bars(
            bars,
            listings={
                symbol: {
                    "name": name,
                    "currency": "AUD",
                    "instrument_type": "benchmark",
                    "provider_symbol": provider_symbol,
                    "return_type": return_type,
                }
            },
        )
        self.store.save(
            "benchmark",
            symbol,
            {
                "through": max(bar.date for bar in bars).isoformat(),
                "requested_through": today.isoformat(),
            },
        )

    def load_asx_reference(self, kind: str, today: date) -> None:
        """Refresh one authorised reference dataset and derive safe follow-up work."""
        if kind == "code_changes":
            events = asx_reference.code_changes(
                asx_reference.get(asx_reference.CODE_CHANGES).text
            )
            self.database.save_listing_events(events)
        elif kind == "removals":
            events = asx_reference.removals(
                asx_reference.get(asx_reference.REMOVALS).json()
            )
            self.database.save_listing_events(events)
            for event in events:
                if event["effective_date"] > today.isoformat():
                    continue
                ticker = event["symbol"]
                if not self.store.cached("merger_review", ticker)[0]:
                    self.store.enqueue("merger_review", ticker, event["effective_date"])
                if (
                    not self.database.latest_bar(ticker)
                    and not self.store.cached("delisted_history", ticker)[0]
                ):
                    self.store.enqueue(
                        "delisted_history", ticker, event["effective_date"]
                    )
        else:
            period, url = asx_reference.latest_lic_workbook(
                asx_reference.get(asx_reference.LIC_REPORTS).text
            )
            checked, previous = self.store.cached(kind, "AU")
            if (
                previous.get("url") != url
                or time.time() - previous.get("downloaded_at", checked) >= 7 * 86400
            ):
                symbols = asx_reference.lic_symbols(asx_reference.get(url).content)
                self.database.save_lic_report(symbols, period, url)
                previous["downloaded_at"] = time.time()
            self.store.save(
                kind,
                "AU",
                {
                    "url": url,
                    "period": period.isoformat(),
                    "downloaded_at": previous.get("downloaded_at", checked),
                },
            )
            return
        self.database.retire_listings(self.universe(), today)
        self.store.save(kind, "AU", {"count": len(events)})

    def load_quova(
        self,
        symbols: tuple[str, ...],
        today: date,
        *,
        historical: bool = False,
        identifiers: dict[str, str] | None = None,
    ) -> None:
        """Fetch dividend results and account for confirmed usage per request."""
        if not self.settings.quova_api_key:
            raise ProviderError("Quova key is not configured")
        period = today.strftime("%Y-%m")
        reserved_day = self.store.reserve(
            "quova",
            period,
            len(symbols),
            self.settings.quova_monthly_credits * 9 // 10
            if historical
            else self.settings.quova_monthly_credits,
            10,
        )
        usage: list[int] = []
        failures: dict[str, str] = {}
        try:
            results = fetch_announced_dividends(
                self.settings.quova_api_key,
                symbols,
                today,
                usage=usage,
                failures=failures,
                identifiers=identifiers,
                **({"start": date(1900, 1, 1)} if historical else {}),
            )
        except quova.AccountPaused as exc:
            quova.pause(self.store, exc)
            self.store.release_quova_credits(period, reserved_day, len(symbols))
            raise
        except ProviderError as exc:
            self.store.save(
                "provider_status", "quova", {"ok": False, "error": str(exc)}
            )
            raise
        if reserved_day and usage and usage[0] < len(symbols):
            self.store.release_quova_credits(
                period, reserved_day, len(symbols) - usage[0]
            )
        self.store.save("provider_status", "quova", {"ok": True})
        for symbol, events in results.items():
            if not historical:
                self.store.save("quova", symbol, {"events": events})
            self.store.merge_quova_history(symbol, events, today, historical=historical)
        unavailable = set()
        if historical and not identifiers:
            for symbol, code in failures.items():
                if code in {
                    "instrument_not_found",
                    "invalid_symbol",
                    "not_supported",
                    "data_unavailable",
                }:
                    self.store.save(
                        "quova_history_unavailable", symbol, {"reason": code}
                    )
                    unavailable.add(symbol)
        if any(
            symbol not in results and symbol not in unavailable for symbol in symbols
        ):
            raise ProviderError("Quova did not resolve one or more ASX symbols")

    def run_job(self, job: dict, today: date) -> None:
        """Dispatch a leased unit of market, archive, or reference work."""
        kind, symbol = job["kind"], job["symbol"]
        if not self.settings.asx_reference_automation and kind in {
            "code_changes",
            "removals",
            "lic_report",
            "merger_review",
            "listing_review",
        }:
            return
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
        elif kind == "quova_history":
            self.load_quova((symbol,), today, historical=True)
        elif kind == "benchmark":
            if symbol in BENCHMARKS:
                self.load_benchmark(
                    symbol, date.fromisoformat(job["start"]) if job["start"] else today
                )
        elif kind in {"code_changes", "removals", "lic_report"}:
            self.load_asx_reference(kind, today)
        elif kind in {"merger_review", "listing_review"}:
            year = date.fromisoformat(job["start"]).year
            pattern = (
                r"scheme|merger|acquisition|takeover"
                if kind == "merger_review"
                else r"admission|official quotation|conversion|investment company"
            )
            notices = asx_reference.notices(symbol, year, pattern)
            self.store.save(kind, symbol, {"notices": notices, "year": year})
        elif kind == "delisted_history":
            end = date.fromisoformat(job["start"])
            if symbol in self.universe():
                return
            rejected_dates: list[str] = []
            bars = self.provider.fetch_eod(
                symbol, date(1900, 1, 1), end, rejected_dates=rejected_dates
            )
            if bars:
                self.database.upsert_bars(bars)
                self.database.retire_listings(self.universe(), today)
                self.load_dividends(symbol, today)
            self.store.save(
                kind,
                symbol,
                {
                    "rows": len(bars),
                    "through": end.isoformat(),
                    "rejected_dates": rejected_dates,
                },
            )
        elif kind == "delisted_inventory":
            rows = self.provider._request("exchange-symbol-list/AU", {"delisted": 1})
            if not isinstance(rows, list) or len(rows) < 100:
                raise ProviderError("EODHD delisted inventory was unexpectedly small")
            symbols = {
                row["Code"].upper() + ".AU"
                for row in rows
                if isinstance(row.get("Code"), str)
            } - self.universe().keys()
            self.store.save(kind, "AU", {"symbols": sorted(symbols)})
        elif kind == "archived_history":
            if symbol in self.universe():
                return
            rejected_dates = []
            bars = self.provider.fetch_eod(
                symbol, date(1900, 1, 1), today, rejected_dates=rejected_dates
            )
            if bars:
                self.database.upsert_bars(bars)
                self.database.mark_inactive(symbol)
                self.load_dividends(symbol, today)
                last = max(bar.date for bar in bars)
                if (
                    self.settings.asx_reference_automation
                    and not self.store.cached("merger_review", symbol)[0]
                ):
                    self.store.enqueue("merger_review", symbol, last.isoformat())
            self.store.save(
                kind, symbol, {"rows": len(bars), "rejected_dates": rejected_dates}
            )
        elif kind == "delayed_quote":
            self.store.save(kind, symbol, self.provider.fetch_delayed_quote(symbol))
        elif kind == "listing":
            self.universe()
        elif kind == "market":
            self.refresh_market(sydney_now())
        else:
            raise ValueError(f"Unknown job kind: {kind}")

    def run_franking_batch(
        self, first: dict, today: date, *, batch_size: int = 10
    ) -> bool:
        """Finish each symbol independently and signal a shared quota deferral."""
        jobs = [first]
        while len(jobs) < batch_size and (job := self.store.claim("quova_history")):
            jobs.append(job)
        symbols = tuple(job["symbol"] for job in jobs)
        failure = None
        try:
            self.load_quova(symbols, today, historical=True)
        except QuotaUnavailable as exc:
            for job in jobs:
                self.store.finish(job, str(exc), quota=True)
            return False
        except ProviderError as exc:
            failure = str(exc)
        for job in jobs:
            _, result = self.store.cached("quova_history", job["symbol"])
            unavailable = self.store.cached("quova_history_unavailable", job["symbol"])[
                0
            ]
            self.store.finish(
                job, None if result.get("complete") or unavailable else failure
            )
        return True

    def queue_backfill(self, today: date) -> None:
        """Queue missing ten-year equity coverage in demand order."""
        start = default_history_start(today, 10).isoformat()
        with self.database.connect() as conn:
            tickers = conn.execute(
                """WITH inventory AS (
                   SELECT symbol FROM symbols WHERE active=1 AND symbol LIKE '%.AU' UNION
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
        """Refresh market state and run independent jobs within the worker window."""
        end = time.monotonic() + seconds
        now = sydney_now()
        utc_now = datetime.now(UTC)
        try:
            self.refresh_market(now)
        except (ProviderError, QuotaUnavailable) as exc:
            logger.warning("Market refresh deferred: %s", exc)
        # A primary retry can be hours later than the daily backup renewal.
        for waiting in enrichment.schedule_research(self.store):
            research_backup.refresh_backup(self, waiting, waiting["error"] or "")
        available = self.settings.quova_api_key and quova.account_available(
            self.store, self.settings.quova_api_key
        )
        if available:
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
            for symbol in self.store.pending_dividend_enrichment(now.date()):
                self.store.enqueue("quova", symbol)
        day = now.date()
        if (now.hour, now.minute) < (16, 30):
            day -= timedelta(days=1)
        target = enrichment.session_on_or_before(self.store, day).isoformat()
        for symbol in BENCHMARKS:
            checked, coverage = self.store.cached("benchmark", symbol)
            if coverage.get("through", "") < target and (
                coverage.get("requested_through") != target
                or time.time() - checked >= 2700
            ):
                self.store.enqueue("benchmark", symbol, target)
        if self.settings.asx_reference_automation:
            for kind in ("code_changes", "removals", "lic_report"):
                if time.time() - self.store.cached(kind, "AU")[0] >= 86400:
                    self.store.enqueue(kind, "AU")
        if available:
            with self.database.connect() as conn:
                history_due = conn.execute("""
                    SELECT s.symbol FROM symbols s
                    LEFT JOIN sync_cache c ON c.kind='quova_history' AND c.symbol=s.symbol
                    LEFT JOIN sync_jobs j ON j.kind='quova_history' AND j.symbol=s.symbol
                    WHERE s.symbol LIKE '%.AU' AND j.id IS NULL
                    LIMIT 50
                """).fetchall()
            for row in history_due:
                self.store.enqueue("quova_history", row["symbol"])
        self.backfill_mode = utc_now.hour == 23 and utc_now.minute < 55
        if self.backfill_mode:
            self.queue_backfill(now.date())
            checked, archive = self.store.cached("delisted_inventory", "AU")
            if time.time() - checked >= 7 * 86400:
                self.store.enqueue("delisted_inventory", "AU")
            for ticker in self.store.unqueued_archive_symbols(
                archive.get("symbols", [])
            ):
                self.store.enqueue("archived_history", ticker)
        franking_deferred = False
        while time.monotonic() < end:
            if self.backfill_mode and datetime.now(UTC).minute >= 55:
                break
            job = (
                self.store.claim(exclude_kind="quova_history")
                if franking_deferred
                else self.store.claim()
            )
            if not job:
                break
            try:
                if job["kind"] == "quova_history":
                    franking_deferred = not self.run_franking_batch(job, now.date())
                    continue
                self.run_job(job, now.date())
            except QuotaUnavailable as exc:
                self.store.finish(job, str(exc), quota=True)
                continue
            except (ProviderError, ValueError, KeyError, TypeError, IndexError) as exc:
                self.store.finish(job, str(exc))
                research_backup.refresh_backup(self, job, str(exc))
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
