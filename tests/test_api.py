from datetime import date

from fastapi.testclient import TestClient

from asx_data_feed.api import create_app
from asx_data_feed.config import Settings
from asx_data_feed.db import Database
from asx_data_feed.providers.simulated import SimulatedProvider

TOKEN = "test-token-that-is-long-enough-for-validation"


def _settings(path):
    return Settings(
        api_token=TOKEN,
        database_path=path,
        provider="simulated",
        symbols=("BHP.AU",),
        host="127.0.0.1",
        port=8000,
        log_level="INFO",
        eodhd_api_token=None,
        eodhd_base_url="https://eodhd.com/api",
    )


def test_authenticated_read_only_api(tmp_path):
    settings = _settings(tmp_path / "test.db")
    database = Database(settings.database_path)
    database.initialize()
    database.upsert_bars(
        SimulatedProvider().fetch_eod("BHP.AU", date(2014, 1, 1), date(2025, 1, 3))
    )
    client = TestClient(create_app(settings))
    assert client.get("/health").status_code == 200
    assert client.get("/v1/symbols").status_code == 401
    headers = {"Authorization": f"Bearer {TOKEN}"}
    symbols = client.get("/v1/symbols", headers=headers)
    assert symbols.status_code == 200
    assert symbols.json()["items"][0]["symbol"] == "BHP.AU"
    latest = client.get("/v1/prices/BHP.AU/latest", headers=headers)
    assert latest.status_code == 200
    assert latest.json()["trading_date"] == "2025-01-03"
    returns = client.get("/v1/returns/BHP.AU", headers=headers)
    assert returns.status_code == 200
    assert [item["years"] for item in returns.json()["periods"]] == [3, 5, 10]
    assert all(item["available"] for item in returns.json()["periods"])
    assert client.post("/v1/symbols", headers=headers).status_code == 405


def test_history_validation_and_not_found(tmp_path):
    client = TestClient(create_app(_settings(tmp_path / "empty.db")))
    headers = {"Authorization": f"Bearer {TOKEN}"}
    assert client.get("/v1/prices/NOPE.AU/latest", headers=headers).status_code == 404
    response = client.get(
        "/v1/prices/BHP.AU/history?start=2025-01-02&end=2025-01-01", headers=headers
    )
    assert response.status_code == 422
