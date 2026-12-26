"""Cached symbol research. Provider calls run exclusively in the durable worker."""

import itertools
import math
import os
import re
import statistics
import time
from datetime import date, timedelta

import httpx

from . import public_data, research_backup
from .providers import quova
from .providers.eodhd import ProviderError
from .warehouse import utc_stamp

DAY = 86400
STATEMENTS = ("income", "balance", "cash_flow")
IMPORTS = (
    "asic",
    "nport",
    "asx_fund",
    "emissions",
    "ato",
    "abs",
    "rba",
    "commodities",
    "issuer_metrics",
    "holdings",
)


# Independent checks use the existing cached listings. Other tickers remain on demand.
# Refresh before the dashboard freshness threshold to allow time for retries.
SCHEDULE = {
    "news": ("BHP.AU", DAY),
    "trials": ("CSL.AU", 6 * DAY),
    "abs": ("AU", 6 * DAY),
    "rba": ("AU", DAY),
    "commodities": ("AU", 6 * DAY),
}


def schedule_research(store):
    """Queue due checks and return scheduled jobs waiting for a primary retry."""
    waiting = []
    now = time.time()
    for name, (symbol, interval) in SCHEDULE.items():
        kind = "research:" + name
        checked, _ = store.cached(kind, symbol)
        if now >= checked + interval:
            # enqueue preserves an existing retry deadline or running lease.
            job = store.enqueue(kind, symbol)
            if job and job["state"] == "failed" and job["next_at"] > now:
                waiting.append(job)
    return waiting


def section(store, name, symbol, days=30, enabled=True):
    """Return cached section data and queue a refresh when its TTL has passed."""
    checked, payload = store.cached("research:" + name, symbol)
    result = {"checked_at": utc_stamp(checked), **payload}
    if not enabled:
        return {"status": "not_configured"}
    if time.time() - checked >= days * DAY:
        job = store.enqueue("research:" + name, symbol)
        result.update(
            status="stale" if checked else "pending",
            job_id=job["id"],
            retry_after_seconds=300,
        )
        if job["error"]:
            result.update(status=job["state"], message=job["error"])
    if alternate := research_backup.current_backup(store, name, symbol, checked):
        result["fallback"] = alternate
        if result.get("status") == "ready":
            result["status"] = "stale"
    return result


def read_json(url, *, params=None, headers=None, body=None):
    """Perform a bounded JSON request and raise a sanitized provider error."""
    try:
        response = httpx.request(
            "POST" if body else "GET",
            url,
            params=params,
            headers=headers,
            json=body,
            timeout=18,
        )
        if url.startswith("https://api.quova.io/") and response.status_code == 402:
            raise quova.AccountPaused(response.content)
        if (
            url.startswith("https://api.quova.io/")
            and response.status_code == 404
            and response.json().get("code") == "not_supported"
        ):
            return {"data": [], "unsupported": True}
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status:
            raise ProviderError(public_data.http_reason(status)) from None
        raise ProviderError(
            f"Research source unavailable ({type(exc).__name__})"
        ) from None


def refresh(sync, name, symbol, today):
    """Refresh one isolated enrichment job and persist its status and payload."""
    store = sync.store
    cache_key = "research:" + name
    ticker = "ASX:" + symbol.removesuffix(".AU")
    profile = store.cached("research:profiles", symbol)[1].get("data") or {}
    listing = store.cached("universe", "AU")[1].get(symbol, {})
    source = "https://quova.io/"
    data = None
    if (
        name in ("profiles", "corporate-actions", "metrics", "sessions", "earnings")
        or ":" in name
    ):
        params = {"symbols": ticker}
        path = name
        cost = 1
        if ":" in name:
            period, statement = name.split(":")
            path, cost = "financials", 2
            params.update(period=period, statement=statement)
        if name == "sessions":
            path, cost = "exchanges/XASX/calendar", 0
            params = {
                "from": str(today - timedelta(days=21)),
                "to": str(today + timedelta(days=35)),
            }
        if name == "earnings":
            path = "calendar/earnings"
            params = {
                "regions": "AU",
                "from": str(today - timedelta(days=3)),
                "to": str(today + timedelta(days=45)),
            }
        if not sync.settings.quova_api_key:
            raise ProviderError("Quova key missing")
        # Leave a quarter of the configured pool for dividend updates.
        budget = sync.settings.quova_monthly_credits
        reserved_day = store.reserve(
            "quova",
            today.strftime("%Y-%m"),
            cost,
            budget if not cost else budget * 3 // 4,
            10,
        )
        try:
            response = read_json(
                "https://api.quova.io/v1/" + path,
                params=params,
                headers={"Authorization": "Bearer " + sync.settings.quova_api_key},
            )
        except quova.AccountPaused as exc:
            quova.pause(store, exc)
            if cost:
                store.release_quova_credits(today.strftime("%Y-%m"), reserved_day, cost)
            raise
        if response.get("meta", {}).get("nextCursor"):
            raise ProviderError("Incomplete research response")
        rows = response["data"]
        if name in ("sessions", "earnings"):
            data = None if response.get("unsupported") else rows
        else:
            data = next((r for r in rows if r.get("symbol") == ticker), None)
            if data is None and any(
                e.get("code") not in ("not_supported", "not_found", "no_data")
                for e in response.get("errors", [])
            ):
                raise ProviderError("Quova symbol request failed")
            if data and path == "financials":
                previous = store.cached(cache_key, symbol)[1].get("data") or {}
                periods = {p["periodEnd"]: p for p in previous.get("periods", [])}
                periods.update({p["periodEnd"]: p for p in data["periods"]})
                data["periods"] = [periods[k] for k in sorted(periods)]
    elif name in public_data.URLS:
        source, data = public_data.fetch(name)
    elif name == "figi":
        source = "https://www.openfigi.com/"
        data = read_json(
            "https://api.openfigi.com/v3/mapping",
            body=[{"idType": "ID_ISIN", "idValue": listing["isin"], "micCode": "XASX"}],
        )[0].get("data")
    elif name == "gleif":
        source = "https://www.gleif.org/"
        lei = profile["lei"]
        if not re.fullmatch("[A-Z0-9]{20}", lei):
            raise ProviderError("Invalid LEI")
        data = read_json("https://api.gleif.org/api/v1/lei-records/" + lei)["data"]
    elif name == "sec":
        source = "https://www.sec.gov/"
        cik = str(int(profile["cik"])).zfill(10)
        headers = {"User-Agent": "DailyBars " + os.environ["SEC_CONTACT_EMAIL"]}
        facts = read_json(
            f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json", headers=headers
        )
        latest = {}
        for namespace, concepts in facts["facts"].items():
            for concept, details in concepts.items():
                latest[namespace + ":" + concept] = {
                    unit: max(records, key=lambda x: (x["end"], x["filed"]))
                    for unit, records in details["units"].items()
                    if records
                }
        data = {"cik": cik, "entity": facts["entityName"], "latest_facts": latest}
    elif name == "trials":
        source = "https://clinicaltrials.gov/"
        data = read_json(
            "https://clinicaltrials.gov/api/v2/studies",
            params={
                "query.spons": '"'
                + re.sub(r" (Ltd|Limited)$", "", listing["name"], flags=re.IGNORECASE)
                + '"',
                "pageSize": 50,
                "fields": "NCTId,BriefTitle,LeadSponsorName,Phase,OverallStatus,CompletionDate",
            },
        )
        if not isinstance(data, dict) or not isinstance(data.get("studies"), list):
            raise ProviderError("Unrecognised clinical trials response")
    elif name == "news":
        source = "https://www.gdeltproject.org/"
        if store.acquire("gdelt", 6) is None:
            raise ProviderError("News source cooldown")
        response = read_json(
            "https://api.gdeltproject.org/api/v2/doc/doc",
            params={
                "query": '"' + listing["name"] + '"',
                "mode": "ArtList",
                "format": "json",
                "maxrecords": 20,
                "timespan": "1month",
            },
        )
        if not isinstance(response, dict) or (
            response and not isinstance(response.get("articles"), list)
        ):
            raise ProviderError("Unrecognised news response")
        data = response.get("articles", [])
    elif name == "fx":
        source = "https://eodhd.com/"
        pair, day = symbol.split(":")
        end = date.fromisoformat(day)
        rows = sync.provider._fetch(
            "eod", pair + ".FOREX", end - timedelta(days=7), end
        )
        if rows:
            row = max(rows, key=lambda r: r["date"])
            data = {"pair": pair, "date": row["date"], "rate": float(row["close"])}
    else:
        raise ValueError("Unknown research source")
    if data is None and store.cached(cache_key, symbol)[1].get("data"):
        raise ProviderError("Previously available research missing")
    store.save(
        cache_key,
        symbol,
        {
            "source": source,
            "status": "ready" if data is not None else "unavailable",
            "data": data,
        },
    )


def ratio(a, b):
    """Calculate a ratio only when both values and a positive denominator exist."""
    return a / b if a is not None and b is not None and b > 0 else None


def values(period):
    """Map normalized statement line items to their reported values."""
    return {v["lineItem"]: v.get("value") for v in period.get("values", [])}


def fundamentals(store, symbol, listing, period, enabled):
    """Assemble normalized financial statements and safely derivable ratios."""
    profile = section(store, "profiles", symbol, 90, enabled)
    result = {"symbol": symbol, "profile": profile, "period": period, "ratios": None}
    if (listing.get("instrument_type") or "").lower() in ("etf", "fund"):
        return {**result, "status": "fund", "statements": {}}
    statements = {
        k: section(store, period + ":" + k, symbol, 30, enabled) for k in STATEMENTS
    }
    result["statements"] = statements
    series = {
        k: (v.get("data") or {}).get("periods", []) for k, v in statements.items()
    }
    if not series["income"]:
        return result
    latest = series["income"][-1]
    end, currency = latest["periodEnd"], latest["currency"]
    fields = {}
    prior = {}
    for records in series.values():
        for p in records:
            if p["currency"] != currency:
                continue
            if p["periodEnd"] == end:
                fields.update(values(p))
            elif (
                p["fiscalYear"] == latest["fiscalYear"] - 1
                and p["fiscalPeriod"] == latest["fiscalPeriod"]
            ):
                prior.update(values(p))
    get = fields.get
    debt, cash = get("total_debt"), get("cash_and_equivalents")
    ratios = {
        "period_end": end,
        "currency": currency,
        "net_debt": debt - cash if debt is not None and cash is not None else None,
        "debt_to_equity": ratio(debt, get("shareholders_equity")),
        "cash_conversion": ratio(get("operating_cash_flow"), get("net_income")),
        "payout_ratio": ratio(get("dividends_per_share"), get("eps_basic")),
        "interest_coverage": ratio(
            get("operating_income"), abs(get("interest_expense") or 0)
        ),
    }
    for key in ("gross_profit", "operating_income", "net_income"):
        ratios[key + "_margin"] = ratio(get(key), get("revenue"))
    for key in ("revenue", "eps_basic", "free_cash_flow"):
        growth = ratio(get(key), prior.get(key))
        ratios[key + "_growth_yoy"] = growth - 1 if growth is not None else None
    for key in ("shareholders_equity", "total_assets"):
        if (
            get(key) is not None
            and prior.get(key) is not None
            and period in ("annual", "ttm")
        ):
            ratios["return_on_" + key] = ratio(
                get("net_income"), (get(key) + prior[key]) / 2
            )
    result["ratios"] = ratios
    if (
        period in ("annual", "ttm")
        and cash is not None
        and (get("operating_cash_flow") or 0) < 0
    ):
        ratios["estimated_runway_months_at_operating_burn"] = (
            12 * cash / -get("operating_cash_flow")
        )
    ratios["book_value_per_share"] = ratio(
        get("shareholders_equity"), get("shares_outstanding")
    )
    bar = store.database.latest_bar(symbol)
    quote_currency = listing.get("currency")
    if (
        period not in ("annual", "ttm")
        or not bar
        or not currency
        or not quote_currency
        or bar["trading_date"] < end
    ):
        return result
    price = bar["close"]
    if currency != quote_currency:
        fx = section(
            store, "fx", quote_currency + currency + ":" + bar["trading_date"], 365
        )
        result["fx"] = fx
        if not fx.get("data"):
            return result
        price *= fx["data"]["rate"]
    # Skip per-share valuation after an unreconciled capital change.
    if any(
        b["split_ratio"] != 1
        for b in store.database.history(symbol, date.fromisoformat(end), limit=5000)
    ):
        return result
    shares = get("shares_outstanding")
    cap = price * shares if shares else None
    ratios.update(
        price_date=bar["trading_date"],
        price_in_reporting_currency=price,
        pe=ratio(price, get("eps_diluted")),
        earnings_yield=ratio(get("eps_diluted"), price),
        price_to_book=ratio(cap, get("shareholders_equity")),
        price_to_sales=ratio(cap, get("revenue")),
        free_cash_flow_yield=ratio(get("free_cash_flow"), cap),
    )
    return result


def session_on_or_before(store, day):
    """Resolve a date to a known exchange session or the preceding weekday."""
    calendar = store.cached("research:sessions", "AU")[1].get("data") or {}
    dates = sorted(r["date"] for r in calendar.get("sessions", []))
    if dates and dates[0] <= str(day) <= dates[-1]:
        return date.fromisoformat(max(d for d in dates if d <= str(day)))
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def coverage(store):
    """Summarize stored symbol/bar coverage and free database-drive space."""
    import shutil

    with store.database.connect() as conn:
        counts = conn.execute("""
            SELECT count(*) priced_symbols, coalesce(sum(n),0) daily_bars,
              coalesce(sum(EXISTS(SELECT 1 FROM eod_prices b WHERE b.symbol=a.symbol
                AND b.trading_date BETWEEN date(a.d,'-10 years')
                AND date(a.d,'-10 years','+10 days'))),0) ten_year_reference_symbols
            FROM (SELECT symbol,max(trading_date) d,count(*) n FROM eod_prices GROUP BY symbol) a
        """).fetchone()
    return {
        **dict(counts),
        "listed_symbols": len(store.cached("universe", "AU")[1]),
        "disk_free_bytes": shutil.disk_usage(store.database.path.parent).free,
    }


def analytics(rows, events, currency, today):
    """Compute trailing price, volatility, drawdown, and dividend measures."""
    last = rows[-1]
    day = date.fromisoformat(last["trading_date"])
    cutoff = str(day - timedelta(days=364))
    recent = [b for b in rows if b["trading_date"] >= cutoff]
    result = {"window_start": recent[0]["trading_date"], "observations": len(recent)}
    volumes = [b["volume"] for b in rows[-21:-1]]
    if len(volumes) == 20:
        result.update(
            average_volume_20=statistics.mean(volumes),
            relative_volume=ratio(last["volume"], statistics.mean(volumes)),
        )
    adjusted = [b["adjusted_close"] for b in recent]
    if len(adjusted) > 1 and all(p and p > 0 for p in adjusted):
        changes = [b / a - 1 for a, b in itertools.pairwise(adjusted)]
        peak, drawdown, peak_day = adjusted[0], 0, recent[0]["trading_date"]
        for bar, p in zip(recent, adjusted):
            if p >= peak:
                peak, peak_day = p, bar["trading_date"]
            drawdown = min(drawdown, p / peak - 1)
        result.update(
            daily_adjusted_change=changes[-1],
            maximum_drawdown=drawdown,
            distance_from_peak=adjusted[-1] / peak - 1,
            days_since_peak=(day - date.fromisoformat(peak_day)).days,
        )
        if len(changes) >= 20:
            result["annualized_volatility"] = statistics.stdev(changes) * math.sqrt(252)
        previous = next(
            (b for b in reversed(rows) if b["trading_date"][:4] < str(day.year)), None
        )
        if (
            previous
            and previous["adjusted_close"]
            and previous["trading_date"] >= f"{day.year - 1}-12-20"
        ):
            result["ytd_adjusted_change"] = (
                adjusted[-1] / previous["adjusted_close"] - 1
            )
    if rows[0]["trading_date"] <= cutoff:
        factor = 1
        highs, lows = [], []
        for bar in reversed(recent):
            highs.append(bar["high"] / factor)
            lows.append(bar["low"] / factor)
            factor *= bar["split_ratio"] or 1
        result.update(high_52w=max(highs), low_52w=min(lows))
    paid = {}
    for event in events:
        payment = event.get("payment_date")
        if not payment or payment > str(today) or not event.get("currency"):
            continue
        age = (today - date.fromisoformat(payment)).days
        if age >= 730:
            continue
        group = paid.setdefault(
            event["currency"], {"trailing_cash": 0, "previous_cash": 0, "payments": 0}
        )
        group["trailing_cash" if age < 365 else "previous_cash"] += event.get(
            "split_adjusted_amount_per_share", event["amount_per_share"]
        )
        group["payments"] += int(age < 365)
    for unit, group in paid.items():
        group["yield"] = (
            ratio(group["trailing_cash"], last["close"]) if unit == currency else None
        )
        change = ratio(group["trailing_cash"], group["previous_cash"])
        group["growth"] = change - 1 if change is not None else None
    result["dated_distributions_by_currency"] = paid
    return result


def holdings_summary(rows, other):
    """Summarize imported holdings and optional overlap with another fund."""
    weights = {}
    sectors = {}
    countries = {}
    for row in rows:
        for totals, key in (
            (weights, "id"),
            (sectors, "sector"),
            (countries, "country"),
        ):
            label = row.get(key) or "unknown"
            totals[label] = totals.get(label, 0) + row["weight"]
    result = {
        "covered_weight": sum(weights.values()),
        "sectors": sectors,
        "countries": countries,
        "top_ten_weight": sum(sorted(weights.values(), reverse=True)[:10]),
    }
    if other:
        comparison = {}
        for row in other:
            comparison[row["id"]] = comparison.get(row["id"], 0) + row["weight"]
        result["observed_overlap"] = sum(
            min(weight, comparison.get(key, 0)) for key, weight in weights.items()
        )
        result["comparison_covered_weight"] = sum(comparison.values())
    return result


def context(store, symbol, listing, enabled, compare):
    """Assemble independent research sections with their own freshness states."""
    result = {"symbol": symbol}
    for name, days in (("profiles", 90), ("corporate-actions", 7), ("metrics", 7)):
        result[name] = section(store, name, symbol, days, enabled)
    profile = result["profiles"].get("data") or {}
    result["sessions"] = section(store, "sessions", "AU", 7, enabled)
    earnings = section(store, "earnings", "AU", 1, enabled)
    if earnings.get("data"):
        target = "ASX:" + symbol.removesuffix(".AU")
        earnings["data"] = [
            r
            for r in earnings["data"]
            if target in (r.get("symbol"), (r.get("instrument") or {}).get("symbol"))
        ]
    result["earnings_calendar"] = earnings
    for name, available, days in (
        ("figi", listing.get("isin"), 90),
        ("gleif", profile.get("lei"), 90),
        ("sec", profile.get("cik") and os.getenv("SEC_CONTACT_EMAIL"), 30),
        ("news", listing.get("name"), 7),
        ("trials", "health" in str(profile.get("sector")).lower(), 7),
    ):
        result[name] = (
            section(store, name, symbol, days)
            if available
            else {"status": "missing_mapping_or_configuration"}
        )
    for name in IMPORTS:
        checked, payload = store.cached("import:" + name, symbol)
        result[name] = (
            {"status": "imported", "checked_at": utc_stamp(checked), **payload}
            if checked
            else {"status": "awaiting_import"}
        )
    for name, days in (
        ("ato", 30),
        ("emissions", 90),
        ("abs", 7),
        ("rba", 1),
        ("commodities", 7),
    ):
        if result[name]["status"] == "imported":
            continue
        shared = section(store, name, "AU", days)
        if name in ("ato", "emissions"):
            shared = public_data.entity_candidates(
                shared, [listing.get("name"), profile.get("name")]
            )
        result[name] = shared
    holdings = result["holdings"]
    result["shorted"] = {
        "status": "not_integrated",
        "reason": "Automated caching and API access terms require separate approval.",
    }
    if result["asic"].get("data"):
        bars = store.database.all_history(symbol)
        volumes = [
            b["volume"] for b in bars if b["trading_date"] <= result["asic"]["as_of"]
        ][-20:]
        if len(volumes) == 20:
            result["asic"]["days_to_cover"] = ratio(
                result["asic"]["data"].get("short_shares"), statistics.mean(volumes)
            )
    if holdings.get("data"):
        other = store.cached("import:holdings", compare)[1] if compare else {}
        summary = holdings_summary(holdings["data"], other.get("data"))
        result["holdings_summary"] = {
            **summary,
            "compare": compare,
            "comparison_date": other.get("as_of"),
        }
    return result
