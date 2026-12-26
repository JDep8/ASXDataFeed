"""Optional research backups. Never replace primary cache records or job outcomes."""

import csv
import io
import logging
import math
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from . import public_data
from .warehouse import utc_stamp

G1 = "https://www.rba.gov.au/statistics/tables/csv/g1-data.csv"
DAY = 86400
# Let the five-minute worker take over at the daily boundary without
# withdrawing validated quarterly CPI during the handover.
CPI_RENEWAL_GRACE = 15 * 60


def cpi_from_g1(content, previous):
    """Match ABS quarterly all-groups levels only. Fail closed on a different base."""
    rows = csv.reader(io.StringIO(content.decode("utf-8-sig")))
    headers = {}
    for row in rows:
        if row:
            headers[row[0]] = row
            if row[0] == "Series ID":
                break
    column = headers["Series ID"].index("GCPIAG")
    for field, expected in {
        "Description": "Consumer price index; All groups",
        "Frequency": "Quarterly",
        "Type": "Original",
        "Units": "Index, September 2025 month = 100",
    }.items():
        if headers[field][column] != expected:
            raise ValueError("RBA CPI definition changed")
    observations = {}
    for row in rows:
        if len(row) <= column or not row[column].strip():
            continue
        day = datetime.strptime(row[0], "%d/%m/%Y").date()
        period = f"{day.year}-Q{day.month // 3}"
        value = float(row[column])
        if (
            (day.month, day.day) not in {(3, 31), (6, 30), (9, 30), (12, 31)}
            or not math.isfinite(value)
            or value <= 0
            or period in observations
        ):
            raise ValueError("Invalid RBA quarter")
        observations[period] = row[column]
    last = sorted(observations, reverse=True)[:8]
    indices = [int(p[:4]) * 4 + int(p[-1]) for p in last]
    if len(last) != 8 or indices[0] - indices[-1] != 7:
        raise ValueError("Incomplete quarterly series")
    if previous:
        cached = {r["TIME_PERIOD"]: r["OBS_VALUE"] for r in previous}
        if last[0] < max(cached) or any(
            float(observations[p]) != float(cached[p])
            for p in observations.keys() & cached.keys()
        ):
            raise ValueError("RBA series lags or differs from cached ABS")
    return {
        "provider": "RBA G1",
        "source": G1,
        "series": "GCPIAG",
        "base": "September 2025 = 100",
        "data": [{"TIME_PERIOD": p, "OBS_VALUE": observations[p]} for p in last],
    }


def news_from_eodhd(provider, symbol, today):
    """Preserve the listing and time window. Retain only link metadata."""
    start = today - timedelta(days=29)
    rows = provider._request(
        "news",
        {"s": symbol, "from": start.isoformat(), "to": today.isoformat(), "limit": 20},
    )
    if not isinstance(rows, list):
        raise TypeError("Invalid news payload")
    articles = []
    for row in rows:
        if not isinstance(row.get("symbols"), list) or symbol not in row["symbols"]:
            continue
        when = datetime.fromisoformat(row["date"])
        if when.tzinfo is None or not start <= when.astimezone(UTC).date() <= today:
            continue
        url = urlsplit(row["link"])
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or not isinstance(row.get("title"), str)
        ):
            continue
        articles.append(
            {"title": row["title"], "url": row["link"], "date": row["date"]}
        )
    if rows and not articles:
        raise ValueError("No valid matches in returned news")
    return {
        "provider": "EODHD",
        "source": "https://eodhd.com/",
        "symbol": symbol,
        "from": start.isoformat(),
        "to": today.isoformat(),
        "data": articles,
    }


def refresh_backup(sync, job, error):
    """At most one alternate request per target per day, even across retries."""
    kind, symbol = job["kind"], job["symbol"]
    if kind not in {"research:abs", "research:news"} or not error.startswith(
        ("HTTP 429 ", "HTTP 5")
    ):
        return
    name = kind.split(":")[1]
    store = sync.store
    try:
        checked, _ = store.cached("fallback:" + name, symbol)
        if checked and time.time() - checked < DAY:
            return
        if store.acquire(f"backup:{name}:{symbol}", DAY) is None:
            return
        if name == "abs":
            previous = store.cached(kind, symbol)[1].get("data")
            result = cpi_from_g1(public_data.get(G1).content, previous)
        else:
            result = news_from_eodhd(sync.provider, symbol, datetime.now(UTC).date())
        store.save("fallback:" + name, symbol, result)
        logging.getLogger(__name__).info(
            "Saved %s backup for %s %s (%d records)",
            result["provider"],
            kind,
            symbol,
            len(result["data"]),
        )
    except Exception as exc:  # noqa: BLE001 - isolate errors and never log upstream details
        logging.getLogger(__name__).warning(
            "Backup for %s unavailable (%s)", kind, type(exc).__name__
        )


def current_backup(store, name, symbol, primary_time):
    if name not in ("abs", "news"):
        return None
    checked, payload = store.cached("fallback:" + name, symbol)
    age = time.time() - checked
    grace = CPI_RENEWAL_GRACE if name == "abs" else 0
    if checked <= primary_time or age < 0 or age >= DAY + grace:
        return None
    data = payload.get("data")
    if not isinstance(data, list):
        return None
    if name == "abs":
        if (
            payload.get("provider") != "RBA G1"
            or payload.get("series") != "GCPIAG"
            or len(data) != 8
            or any(
                not isinstance(row, dict)
                or not row.get("TIME_PERIOD")
                or not row.get("OBS_VALUE")
                for row in data
            )
        ):
            return None
        if age >= DAY:
            payload = {**payload, "renewal_due": True}
    elif payload.get("provider") != "EODHD" or payload.get("symbol") != symbol:
        return None
    return {"checked_at": utc_stamp(checked), **payload}
