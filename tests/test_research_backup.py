"""Regression checks for fallback provenance, matching, and primary recovery."""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from asx_data_feed import enrichment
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
    assert "ABS<small>1 failed" in page and "Backup from RBA G1" in page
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
    assert "0 matches" in page and "GDELT news<small>1 failed" in page
    now += backup.DAY
    assert backup.current_backup(store, "news", "BHP.AU", 0) is None
