"""Regression checks for fallback provenance, matching, and primary recovery."""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from asx_data_feed import enrichment, market_sync, public_data
from asx_data_feed import research_backup as backup
from asx_data_feed.dashboard import render_dashboard
from asx_data_feed.db import Database
from asx_data_feed.providers.eodhd import EodhdProvider
from asx_data_feed.warehouse import Warehouse


def g1():
    lines = [
        "Description,Consumer price index; All groups",
        "Frequency,Quarterly",
        "Type,Original",
        'Units,"Index, September 2025 month = 100"',
        "Series ID,GCPIAG",
    ]
    for year in (2025, 2026):
        for month in ("31/03", "30/06", "30/09", "31/12"):
            lines.append(f"{month}/{year},100.2")
    return "\n".join(lines).encode()


@pytest.fixture
def store(tmp_path):
    db = Database(tmp_path / "test.db")
    db.initialize()
    w = Warehouse(db)
    w.initialize()
    return w


def test_abs_fallback_preserves_primary_and_recovers(store, monkeypatch):
    now = 1800000000
    monkeypatch.setattr(backup.time, "time", lambda: now)
    get = Mock(return_value=SimpleNamespace(content=g1()))
    monkeypatch.setattr(backup.public_data, "get", get)
    payload = {
        "status": "ready",
        "data": [{"TIME_PERIOD": "2026-Q3", "OBS_VALUE": "100.20"}],
    }
    store.save("research:abs", "AU", payload)
    now += 8 * backup.DAY
    job = store.enqueue("research:abs", "AU")
    store.finish(job, "HTTP 503 - Service Unavailable")
    sync = SimpleNamespace(store=store)
    for _ in range(2):
        backup.refresh_backup(sync, job, "HTTP 503 - Service Unavailable")
    get.assert_called_once_with(backup.G1)
    assert store.cached("research:abs", "AU")[1] == payload
    result = enrichment.section(store, "abs", "AU", 7)
    assert result["status"] == "failed" and result["fallback"]["provider"] == "RBA G1"
    assert len(result["fallback"]["data"]) == 8
    page = render_dashboard(store, store.database.path)
    assert "ABS<small>RBA G1 backup" in page and "Backup from RBA G1" in page
    assert "ABS<small>Connected" not in page and "HTTP 503" in page
    assert "Next retry:" in page and "Last ABS success:" in page
    assert "CPI through 2026-Q4" in page and "Backup checked:" in page
    now += 3601
    store.save("research:abs", "AU", payload)
    store.finish(job)
    assert "fallback" not in enrichment.section(store, "abs", "AU", 7)
    assert "Backup from RBA G1" not in render_dashboard(store, store.database.path)


@pytest.mark.parametrize(
    "old,new",
    [
        (b"2025 month", b"2022 month"),
        (b"31/03/2026", b"31/12/2025"),
        (b"100.2", b"nan"),
        (b"100.2", b"103.2"),
    ],
)
def test_refuse_changed_g1(old, new):
    with pytest.raises(ValueError):
        backup.cpi_from_g1(
            g1().replace(old, new), [{"TIME_PERIOD": "2026-Q3", "OBS_VALUE": "100.2"}]
        )


def test_news_limits_to_same_listing_window_and_metadata():
    p = Mock()
    row = {
        "symbols": ["BHP.AU"],
        "link": "https://example.org/story",
        "title": "Test",
        "content": "exclude",
        "date": "2026-12-25T00:00:00Z",
    }
    p._request.return_value = [
        row,
        dict(row, symbols=["BHP.US"]),
        dict(row, date="2026-11-25T00:00:00Z"),
        dict(row, link="javascript:void(0)"),
    ]
    data = backup.news_from_eodhd(p, "BHP.AU", date(2026, 12, 26))
    assert data["data"] == [{"title": "Test", "url": row["link"], "date": row["date"]}]
    assert data["from"] == "2026-11-27"


def test_news_empty_quota_and_expiry(store, monkeypatch):
    now = datetime(2026, 12, 26, tzinfo=UTC).timestamp()
    monkeypatch.setattr(backup.time, "time", lambda: now)
    p = EodhdProvider("test")
    p.reserve_request = Mock()
    response = Mock()
    response.read.return_value = b"[]"
    from contextlib import nullcontext

    monkeypatch.setattr(
        "asx_data_feed.providers.eodhd.urlopen", lambda *a, **kw: nullcontext(response)
    )
    job = store.enqueue("research:news", "BHP.AU")
    sync = SimpleNamespace(store=store, provider=p)
    store.finish(job, "HTTP 429 - Too Many Requests")
    backup.refresh_backup(sync, job, "HTTP 429 - Too Many Requests")
    p.reserve_request.assert_called_once_with(5)
    assert backup.current_backup(store, "news", "BHP.AU", 0)["data"] == []
    page = render_dashboard(store, store.database.path)
    assert "0 matches" in page and "GDELT news<small>EODHD backup" in page
    assert "HTTP 429" in page and "GDELT news<small>Connected" not in page
    now += backup.DAY
    assert backup.current_backup(store, "news", "BHP.AU", 0) is None


def test_scheduled_backup_renews_while_abs_is_waiting_then_retires(store, monkeypatch):
    """Stretch the actual retry schedule across a whole day and a recovery."""
    start = now = datetime(2026, 12, 26, 12, tzinfo=UTC).timestamp()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromtimestamp(now, tz)

    monkeypatch.setattr(backup.time, "time", lambda: now)
    monkeypatch.setattr(market_sync, "datetime", Clock)
    monkeypatch.setattr(public_data, "datetime", Clock)
    monkeypatch.setattr(market_sync, "BENCHMARKS", {})
    monkeypatch.setattr(enrichment, "SCHEDULE", {"abs": ("AU", 6 * backup.DAY)})
    sync = market_sync.MarketSync.__new__(market_sync.MarketSync)
    sync.store = store
    sync.settings = SimpleNamespace(quova_api_key="", asx_reference_automation=False)
    sync.refresh_market = Mock()
    calls = []
    primary_up = False

    def response(url, **kwargs):
        calls.append(url)
        req = httpx.Request("GET", url)
        if url == backup.G1:
            return httpx.Response(200, request=req, content=g1())
        assert url == public_data.URLS["abs"]
        if primary_up:
            return httpx.Response(
                200, request=req, text="TIME_PERIOD,OBS_VALUE\n2026-Q4,100.2\n"
            )
        return httpx.Response(
            503,
            request=req,
            text="<p>The ABS website is expected to be back online from 9am 4 January 2027 AEDT.</p>",
        )

    def job_state():
        with store.database.connect() as conn:
            return tuple(
                conn.execute(
                    "SELECT state, attempts, next_at FROM sync_jobs WHERE kind='research:abs'"
                ).fetchone()
            )

    monkeypatch.setattr(httpx, "get", response)
    for hours in [0, 0.5, 1.5, 3.5, 7.5, 15.5, 23.5]:
        now = start + hours * 3600
        sync.worker(seconds=5)
        assert calls.count(backup.G1) == 1
    state = job_state()
    assert state == ("failed", 7, start + 31.5 * 3600)
    page = render_dashboard(store, store.database.path)
    assert 'class="connection-light warn"' in page and "ABS<small>RBA G1 backup" in page
    assert "04 Jan 2027 at 09:00 AEDT" in page
    now = start + backup.DAY + 120
    assert enrichment.section(store, "abs", "AU", 7)["fallback"]["renewal_due"]
    assert "renewal is due" in render_dashboard(store, store.database.path)
    sync.worker(seconds=5)
    assert calls.count(backup.G1) == 2 and calls.count(public_data.URLS["abs"]) == 7
    assert job_state() == state
    result = enrichment.section(store, "abs", "AU", 7)
    assert result["status"] == "failed" and "renewal_due" not in result["fallback"]
    assert len(result["fallback"]["data"]) == 8
    primary_up = True
    now = state[2]
    sync.worker(seconds=5)
    assert job_state() == ("done", 0, 0)
    assert "fallback" not in enrichment.section(store, "abs", "AU", 7)
    assert "ABS<small>Connected" in render_dashboard(store, store.database.path)
    assert calls.count(backup.G1) == 2


def test_unusable_or_expired_backup_never_masks_abs_outage(store, monkeypatch):
    now = 1800000000
    monkeypatch.setattr(backup.time, "time", lambda: now)
    store.finish(store.enqueue("research:abs", "AU"), "HTTP 503 - Service Unavailable")
    store.save(
        "fallback:abs", "AU", {"provider": "RBA G1", "series": "GCPIAG", "data": []}
    )
    assert "ABS<small>1 failed" in render_dashboard(store, store.database.path)
    store.save("fallback:abs", "AU", backup.cpi_from_g1(g1(), []))
    now += backup.DAY + backup.CPI_RENEWAL_GRACE
    assert "ABS<small>1 failed" in render_dashboard(store, store.database.path)
    assert "fallback" not in enrichment.section(store, "abs", "AU", 7)


def test_news_backup_for_one_listing_does_not_hide_other_failures(store):
    for sym in ("BHP.AU", "CSL.AU"):
        store.finish(
            store.enqueue("research:news", sym), "HTTP 429 - Too Many Requests"
        )
    store.save(
        "fallback:news", "BHP.AU", {"provider": "EODHD", "symbol": "BHP.AU", "data": []}
    )
    page = render_dashboard(store, store.database.path)
    assert "GDELT news<small>2 failed" in page and "Backup from EODHD" in page


@pytest.mark.parametrize(
    "notice",
    [
        "unrelated response",
        "9am 30 February 2027 AEDT",
        "9am 4 January 2015 AEDT",
        "9am 4 July 2090 AEDT",
        "<script>bad()</script>",
    ],
)
def test_abs_notice_rejects_invalid_dates_and_untrusted_text(notice):
    r = httpx.Response(
        503, text=f"The ABS website is expected to be back online from {notice}."
    )
    assert public_data._abs_website_notice(r) == ""
