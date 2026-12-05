from dataclasses import replace
from datetime import date

import pytest
from fastapi.testclient import TestClient
from test_api import TOKEN, _settings

from asx_data_feed.api import create_app
from asx_data_feed.db import Database
from asx_data_feed.models import EodBar
from asx_data_feed.warehouse import QuotaUnavailable, Warehouse


def test_short_daily_range_still_requests_reference_history(tmp_path):
    store = Warehouse(Database(tmp_path / "queue.db"))
    store.initialize()
    state = store.history_state("BHP.AU", date(2026, 11, 1), True, "2026-12-04")
    assert state["status"] == "partial"
    assert store.claim()["start"] <= "2016-12-04"


def test_retry_older_session_when_latest_is_current(tmp_path, monkeypatch):
    from datetime import datetime

    from asx_data_feed.market_sync import MarketSync

    sync = MarketSync.__new__(MarketSync)
    sync.database = Database(tmp_path / "sessions.db")
    sync.store = Warehouse(sync.database)
    sync.store.initialize()
    sync.store.save("latest_session", "AU", {"date": "2026-12-04"})
    sync.store.save("session", "2026-12-03", {"status": "retry"})
    with sync.database.connect() as conn:
        conn.execute("UPDATE sync_cache SET checked_at=0 WHERE kind='session'")
    monkeypatch.setattr(sync, "universe", dict)
    attempted = []
    monkeypatch.setattr(
        sync, "load_session", lambda day, listings: attempted.append(day)
    )
    sync.refresh_market(datetime(2026, 12, 4, 20))
    assert attempted == [date(2026, 12, 3)]


def test_jobs_deduplicate_and_keep_wider_request(tmp_path):
    database = Database(tmp_path / "queue.db")
    database.initialize()
    store = Warehouse(database)
    store.initialize()
    initial = store.enqueue("history", "BHP.AU", "2015-01-01")
    claim = store.claim()
    assert claim["id"] == initial["id"]
    assert not store.claim()
    assert store.enqueue("history", "BHP.AU", "2010-01-01")["id"] == initial["id"]
    store.finish(claim)
    assert store.claim()["start"] == "2010-01-01"
    lease = store.acquire("market", 600)
    assert lease and store.acquire("market", 600) is None
    store.release("market", lease)
    assert store.acquire("market", 600)


def test_quota_is_reserved_before_contacting_provider(tmp_path):
    store = Warehouse(Database(tmp_path / "quota.db"))
    store.initialize()
    store.reconcile("eodhd", "2026-12-05", 899)
    store.reserve("eodhd", "2026-12-05", 100, 1000, 300)
    with pytest.raises(QuotaUnavailable):
        store.reserve("eodhd", "2026-12-05", 2, 1000, 300)
    store.reserve("quova", "2026-12", 1, 2, 10)


def test_real_api_serves_partial_history_and_future_dividend(tmp_path):
    settings = replace(
        _settings(tmp_path / "market.db"),
        provider="eodhd",
        managed_ingestion=True,
        quova_api_key="test-only",
    )
    db = Database(settings.database_path)
    db.initialize()
    db.upsert_bars(
        [EodBar("BHP.AU", date(2025, 1, 3), 40, 43, 39, 42, 41, 500, source="eodhd")]
    )
    store = Warehouse(db)
    store.initialize()
    store.save("coverage", "BHP.AU", {"start": "2025-01-03", "through": "2025-01-03"})
    store.save(
        "quova",
        "BHP.AU",
        {
            "events": [
                {
                    "ex_date": "2099-03-01",
                    "payment_date": "2099-03-13",
                    "amount_per_share": 3,
                    "currency": "AUD",
                    "status": "confirmed",
                    "franked_percent": 100,
                    "franking_credit_per_share": 1.28,
                }
            ]
        },
    )
    with TestClient(create_app(settings)) as client:
        headers = {"Authorization": f"Bearer {TOKEN}"}
        route = "/v1/returns/BHP.AU?start=2010-01-01"
        first = client.get(route, headers=headers)
        second = client.get(route, headers=headers)
        assert first.status_code == second.status_code == 200
        snapshot = first.json()
        assert snapshot["latest_close"] == 42
        assert snapshot["history"]["status"] == "partial"
        assert snapshot["history"]["job_id"] == second.json()["history"]["job_id"]
        assert snapshot["dividends"]["expected"]["items"][0]["franked_percent"] == 100
        assert (
            client.get(
                "/dashboard", headers={"Host": "api.dailybars.com.au"}
            ).status_code
            == 404
        )
