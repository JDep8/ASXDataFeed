"""Exercise scheduler, durable billing holds and read-only dashboard."""

import io
import time
from datetime import date
from types import SimpleNamespace
from urllib.error import HTTPError

import httpx
import pytest

from asx_data_feed import enrichment
from asx_data_feed.dashboard import render_dashboard
from asx_data_feed.db import Database
from asx_data_feed.market_sync import MarketSync
from asx_data_feed.providers import quova
from asx_data_feed.warehouse import Warehouse


@pytest.fixture
def store(tmp_path):
    db = Database(tmp_path / "health.db")
    db.initialize()
    warehouse = Warehouse(db)
    warehouse.initialize()
    return warehouse


def test_research_schedule_survives_retry_and_rolls_forward(store, monkeypatch):
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    store.save("research:abs", "AU", {"data": ["old"]})
    enrichment.schedule_research(store)
    assert store.claim("research:abs") is None
    for name, symbol in [
        ("news", "BHP.AU"),
        ("trials", "CSL.AU"),
        ("rba", "AU"),
        ("commodities", "AU"),
    ]:
        job = store.claim("research:" + name)
        assert job["symbol"] == symbol
        store.save(job["kind"], symbol, {"data": []})
        store.finish(job)
    now += 86400
    enrichment.schedule_research(store)
    assert store.claim("research:rba")
    assert store.claim("research:news")
    assert not store.claim("research:trials")
    now += 5 * 86400
    enrichment.schedule_research(store)
    job = store.claim("research:abs")
    store.finish(job, "HTTP 503 - Service Unavailable <test>")
    enrichment.schedule_research(store)
    assert not store.claim("research:abs")
    page = render_dashboard(store, store.database.path)
    assert "HTTP 503 - Service Unavailable &lt;test&gt;" in page
    assert "Next retry:" in page and "Last success:" in page
    assert store.cached("research:abs", "AU")[1]["data"] == ["old"]
    now += 1801
    job = store.claim("research:abs")
    store.save(job["kind"], "AU", {"data": ["new"]})
    store.finish(job)
    page = render_dashboard(store, store.database.path)
    assert "HTTP 503" not in page and "Next refresh:" in page


def test_recover_legacy_402_after_restart(store, monkeypatch):
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    store.save(
        "provider_status", "quova", {"ok": False, "error": "Quova returned HTTP 402"}
    )
    store.save("quova", "BHP.AU", {"events": []})
    calls = []

    def account(url, **kwargs):
        assert url.endswith("/v1/usage")
        calls.append(url)
        if len(calls) == 1:
            return httpx.Response(
                402, json={"code": "trial_ended", "detail": "private"}
            )
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json={"data": {"creditsRemaining": 2000}},
        )

    monkeypatch.setattr(httpx, "get", account)
    assert not quova.account_available(store, "test")
    store = Warehouse(store.database)
    for name in [
        "quova",
        "quova_history",
        "research:sessions",
        "research:annual:income",
        "research:profiles",
        "research:earnings",
    ]:
        store.enqueue(name, "AU")
        assert store.claim(name) is None
    store.enqueue("research:abs", "AU")
    assert store.claim()["kind"] == "research:abs"
    page = render_dashboard(store, store.database.path)
    assert "Free trial ended" in page and "private" not in page
    assert "Next free account check" in page
    now += 3599
    assert not quova.account_available(store, "test")
    assert len(calls) == 1
    now += 2
    assert quova.account_available(store, "test")
    assert store.claim("quova_history")
    assert store.claim("research:sessions")
    assert quova.account_available(store, "test")
    assert len(calls) == 2


@pytest.mark.parametrize(
    "job", ["quova", "quova_history", "research:profiles", "research:sessions"]
)
def test_live_402_blocks_other_quova_jobs_and_releases_credit(store, monkeypatch, job):
    sync = MarketSync.__new__(MarketSync)
    sync.store = store
    sync.settings = SimpleNamespace(
        quova_api_key="test", quova_monthly_credits=2000, asx_reference_automation=False
    )

    def rejected(*a, **kw):
        raise HTTPError(
            "https://api.quova.io/",
            402,
            "billing",
            {},
            io.BytesIO(b'{"code":"trial_ended"}'),
        )

    monkeypatch.setattr(quova, "urlopen", rejected)
    monkeypatch.setattr(
        httpx,
        "request",
        lambda *a, **kw: httpx.Response(402, json={"code": "trial_ended"}),
    )
    store.save("provider_status", "quova", {"ok": True})
    with pytest.raises(quova.AccountPaused):
        sync.run_job({"kind": job, "symbol": "BHP.AU"}, date.today())
    state = store.cached("provider_status", "quova")[1]
    assert state["paused"] and state["last_success"] and state["code"] == "trial_ended"
    store.enqueue("quova_history", "BHP.AU")
    assert store.claim() is None
    with store.database.connect() as conn:
        assert (
            conn.execute("SELECT sum(calls) FROM quova_daily_credits").fetchone()[0]
            == 0
        )


def test_probe_failure_leaves_account_paused(store, monkeypatch):
    store.save(
        "provider_status", "quova", {"ok": False, "error": "Quova returned HTTP 402"}
    )

    def timeout(*a, **kw):
        raise httpx.ReadTimeout("private")

    monkeypatch.setattr(httpx, "get", timeout)
    assert not quova.account_available(store, "test")
    page = render_dashboard(store, store.database.path)
    assert "ReadTimeout" in page and "private" not in page


def test_dashboard_uses_check_time_instead_of_worker_completion(store, monkeypatch):
    from asx_data_feed.dashboard import _timestamp

    start = time.time()
    monkeypatch.setattr(time, "time", lambda: start)
    store.save("provider_status", "eodhd", {"ok": True})
    monkeypatch.setattr(time, "time", lambda: start + 120)
    store.save("worker", "local", {"ok": True})
    page = render_dashboard(store, store.database.path)
    assert "Next check (estimate): " + _timestamp(start + 300) in page
