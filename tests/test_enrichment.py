from dataclasses import replace
from datetime import date

from fastapi.testclient import TestClient
from test_api import TOKEN, _settings

from asx_data_feed.api import create_app
from asx_data_feed.dashboard import render_dashboard
from asx_data_feed.db import Database
from asx_data_feed.enrichment import session_on_or_before
from asx_data_feed.import_research import load
from asx_data_feed.market_sync import MarketSync
from asx_data_feed.models import EodBar
from asx_data_feed.providers.eodhd import ProviderError
from asx_data_feed.warehouse import Warehouse


def test_research_routes_and_cross_currency_valuation(tmp_path):
    settings = replace(
        _settings(tmp_path / "data.db"),
        provider="eodhd",
        managed_ingestion=True,
        quova_api_key="test",
    )
    client = TestClient(create_app(settings))
    store = Warehouse(Database(settings.database_path))
    symbol = "BHP.AU"
    store.save(
        "universe",
        "AU",
        {symbol: {"currency": "AUD"}, "VAS.AU": {"instrument_type": "ETF"}},
    )
    store.database.upsert_bars(
        [EodBar(symbol, date(2025, 1, 3), 40, 43, 39, 42, 41, 500, source="eodhd")]
    )
    url = "/v1/financials/" + symbol
    assert client.get(url).status_code == 401
    client.headers["Authorization"] = "Bearer " + TOKEN
    assert client.get(url + "?period=bad").status_code == 422
    assert client.get(url).json()["statements"]["income"]["status"] == "pending"
    periods = [
        {
            "currency": "USD",
            "fiscalYear": 2024,
            "fiscalPeriod": "FY",
            "periodEnd": "2024-06-30",
            "values": [{"lineItem": "eps_diluted", "value": 2}],
        }
    ]
    store.save(
        "research:annual:income",
        symbol,
        {"data": {"periods": periods}, "status": "ready"},
    )
    assert "pe" not in client.get(url).json()["ratios"]
    store.save("research:fx", "AUDUSD:2025-01-03", {"data": {"rate": 0.5}})
    assert client.get(url).json()["ratios"]["pe"] == 10.5
    assert client.get("/v1/financials/VAS.AU").json()["status"] == "fund"
    load(
        store,
        [
            {
                "kind": "holdings",
                "symbol": "VAS.AU",
                "source": "https://example.org",
                "as_of": "2024-01-01",
                "data": [{"id": "one", "weight": 0.4}],
            }
        ],
    )
    research = client.get("/v1/research/VAS.AU?compare=VAS.AU").json()
    assert research["holdings_summary"]["observed_overlap"] == 0.4
    store.save(
        "research:sessions",
        "AU",
        {"data": {"sessions": [{"date": "2025-12-24"}, {"date": "2025-12-29"}]}},
    )
    assert session_on_or_before(store, date(2025, 12, 26)) == date(2025, 12, 24)


def test_unexpected_provider_failure_does_not_stop_worker(monkeypatch):
    from datetime import UTC, datetime

    class WorkerClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 6, 12, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr("asx_data_feed.market_sync.datetime", WorkerClock)

    class Store:
        def __init__(self):
            self.jobs = [
                {"kind": "research:figi", "symbol": "BAD.AU"},
                {"kind": "research:gleif", "symbol": "GOOD.AU"},
            ]
            self.finished = []

        def claim(self):
            return self.jobs.pop(0) if self.jobs else None

        def finish(self, job, error=None, *, quota=False):
            self.finished.append((job["kind"], error))

        def save(self, *args):
            pass

        def cached(self, *args):
            return 0, {}

        def enqueue(self, *args):
            pass

    sync = MarketSync.__new__(MarketSync)
    sync.settings = type(
        "Settings", (), {"quova_api_key": "", "asx_reference_automation": False}
    )()
    sync.store = Store()
    sync.refresh_market = lambda *_args, **_kwargs: None
    attempts = []

    def run(job, _today):
        attempts.append(job["kind"])
        if job["symbol"] == "BAD.AU":
            raise RuntimeError("simulated source outage")

    sync.run_job = run
    sync.worker(seconds=1)
    assert attempts == ["research:figi", "research:gleif"]
    assert "Unexpected provider failure (RuntimeError)" in sync.store.finished[0][1]
    assert sync.store.finished[1] == ("research:gleif", None)


def test_dashboard_shows_source_checks_and_isolated_failures(tmp_path):
    database = Database(tmp_path / "status.db")
    database.initialize()
    store = Warehouse(database)
    store.initialize()
    store.save("research:abs", "AU", {"data": [{"TIME_PERIOD": "2026-Q3"}]})
    job = store.enqueue("research:gleif", "BHP.AU")
    store.finish(job, "upstream unavailable")

    page = render_dashboard(store, database.path)
    assert "Research sources" in page
    assert "Connections at a glance" in page
    assert "ABS<small>Connected</small>" in page
    assert "GLEIF<small>1 failed</small>" in page
    assert "ABS" in page and "Connected" in page
    assert "GLEIF" in page and "1 failed" in page
    assert "Shorted" in page and "Not integrated" in page


def test_eodhd_quota_outage_does_not_block_worker_startup(monkeypatch):
    class Provider:
        def __init__(self, *_args, **_kwargs):
            pass

        def _request(self, *_args, **_kwargs):
            raise ProviderError("simulated EODHD outage")

    class Store:
        def __init__(self):
            self.saved = []
            self.database = None

        def save(self, *args):
            self.saved.append(args)

    monkeypatch.setattr("asx_data_feed.market_sync.EodhdProvider", Provider)
    store = Store()
    sync = MarketSync(
        type(
            "Settings",
            (),
            {"eodhd_api_token": "x", "eodhd_base_url": "https://example.org"},
        )(),
        store,
    )
    assert sync.daily_limit == 0
    assert store.saved[0][0:2] == ("provider_status", "eodhd")
    assert store.saved[0][2]["ok"] is False
