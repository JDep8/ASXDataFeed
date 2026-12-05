from datetime import date

import pytest

from asx_data_feed.db import Database
from asx_data_feed.ingestion import ingest
from asx_data_feed.providers.eodhd import EodhdProvider
from asx_data_feed.providers.simulated import SimulatedProvider


def test_real_provider_stores_cash_dividend_currency_and_rejects_mixed_data(
    tmp_path, monkeypatch
):
    day = date(2025, 3, 10)
    payloads = {
        "eod": [
            {
                "date": day.isoformat(),
                "open": 38,
                "high": 40,
                "low": 37,
                "close": 39,
                "adjusted_close": 35,
                "volume": 2000,
            }
        ],
        "splits": [],
        "div": [
            {
                "date": day.isoformat(),
                "paymentDate": "2025-03-27",
                "unadjustedValue": 0.5,
                "value": 0.25,
                "currency": "USD",
            }
        ],
    }
    provider = EodhdProvider("test-only")
    monkeypatch.setattr(provider, "_fetch", lambda endpoint, *_: payloads[endpoint])
    monkeypatch.setattr(
        provider,
        "_request",
        lambda *_: [
            {
                "Code": "BHP",
                "Name": "BHP Group",
                "Exchange": "AU",
                "Currency": "AUD",
                "Country": "Australia",
                "Type": "Common Stock",
                "Isin": "AU000000BHP4",
            },
        ],
    )
    database = Database(tmp_path / "real.db")
    database.initialize()

    assert ingest(database, provider, ("BHP.AU",), day, day) == {"BHP.AU": 1}
    assert database.latest_bar("BHP.AU")["source"] == "eodhd"
    assert database.symbol_metadata("BHP.AU")["listing"]["isin"] == "AU000000BHP4"
    assert database.dividend_history("BHP.AU") == [
        {
            "date": "2025-03-10",
            "payment_date": "2025-03-27",
            "amount_per_share": 0.5,
            "split_adjusted_amount_per_share": 0.25,
            "currency": "USD",
            "source": "eodhd",
            "declaration_date": None,
            "record_date": None,
            "period": None,
        }
    ]
    with pytest.raises(ValueError, match="separate database"):
        database.upsert_bars(SimulatedProvider().fetch_eod("BHP.AU", day, day))
    assert database.latest_bar("BHP.AU")["close"] == 39


def test_delayed_quote_only_returns_documented_quote_fields(monkeypatch):
    provider = EodhdProvider("test-only")
    calls = []

    def request(path):
        calls.append(path)
        return {
            "code": "BHP.AU",
            "timestamp": 1780000000,
            "close": 42.0,
            "previousClose": 41.0,
            "change": 1.0,
            "change_p": 2.439,
            "unexpected_field": "excluded",
        }

    monkeypatch.setattr(provider, "_request", request)
    quote = provider.fetch_delayed_quote("bhp.au")

    assert calls == ["real-time/BHP.AU"]
    assert quote["delayed"] is True
    assert quote["source"] == "eodhd"
    assert quote["timestamp"] == 1780000000
    assert quote["previousClose"] == 41.0
    assert "unexpected_field" not in quote
