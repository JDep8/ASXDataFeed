import json
from datetime import date

import pytest

from asx_data_feed.config import Settings
from asx_data_feed.ingestion import build_provider
from asx_data_feed.providers.eodhd import EodhdProvider
from asx_data_feed.providers.simulated import SimulatedProvider


def test_simulated_provider_is_deterministic_and_weekdays_only():
    provider = SimulatedProvider()
    first = provider.fetch_eod("BHP.AU", date(2025, 1, 1), date(2025, 1, 7))
    second = provider.fetch_eod("BHP.AU", date(2025, 1, 1), date(2025, 1, 7))
    assert first == second
    assert all(bar.date.weekday() < 5 for bar in first)
    assert all(bar.source == "simulated" for bar in first)


def test_eodhd_requires_token(tmp_path):
    settings = Settings(
        api_token="x" * 24,
        database_path=tmp_path / "db",
        provider="eodhd",
        symbols=("BHP.AU",),
        host="127.0.0.1",
        port=8000,
        log_level="INFO",
        eodhd_api_token=None,
        eodhd_base_url="https://eodhd.com/api",
    )
    with pytest.raises(ValueError, match="EODHD_API_TOKEN"):
        build_provider(settings)


def test_eodhd_maps_prices_and_split_ratios(monkeypatch):
    prices = [
        {
            "date": "2025-01-02",
            "open": 49,
            "high": 51,
            "low": 48,
            "close": 50,
            "adjusted_close": 45,
            "volume": 1234,
        }
    ]
    splits = [{"date": "2025-01-02", "split": "3.000000/2.000000"}]

    class Response:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return json.dumps(self.payload).encode()

    def fake_urlopen(request, timeout):
        return Response(splits if "/splits/" in request.full_url else prices)

    monkeypatch.setattr("asx_data_feed.providers.eodhd.urlopen", fake_urlopen)
    bars = EodhdProvider("secret").fetch_eod(
        "BHP.AU", date(2025, 1, 2), date(2025, 1, 2)
    )
    assert len(bars) == 1
    assert bars[0].split_ratio == 1.5
    assert bars[0].adjusted_close == 45
