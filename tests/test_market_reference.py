from datetime import date

from asx_data_feed.db import Database
from asx_data_feed.dividends import enriched_dividends
from asx_data_feed.models import EodBar
from asx_data_feed.warehouse import Warehouse


def bar(symbol, day):
    return EodBar(
        symbol, date.fromisoformat(day), 10, 10, 10, 10, 10, 0, source="eodhd"
    )


def test_dated_alias_history_ignores_reused_ticker_and_merger_successor(tmp_path):
    database = Database(tmp_path / "market.db")
    database.initialize()
    database.upsert_bars(
        [
            bar("OLD.AU", "2020-01-01"),
            bar("NEW.AU", "2021-02-01"),
            bar("OLD.AU", "2025-01-01"),
            bar("BUY.AU", "2025-01-01"),
        ]
    )
    database.save_listing_events(
        [
            {
                "kind": "rename",
                "symbol": "OLD.AU",
                "successor": "NEW.AU",
                "effective_date": "2021-01-01",
                "source": "https://www.asx.com.au/rename",
            },
            {
                "kind": "merger",
                "symbol": "NEW.AU",
                "successor": "BUY.AU",
                "effective_date": "2022-01-01",
                "source": "https://www.asx.com.au/merger",
            },
        ]
    )
    database.mark_inactive("NEW.AU")
    assert [r["symbol"] for r in database.linked_history("OLD.AU")] == ["OLD.AU"]
    assert [
        r["symbol"] for r in database.linked_history("OLD.AU", as_of=date(2020, 1, 1))
    ] == ["OLD.AU", "NEW.AU"]
    assert [r["symbol"] for r in database.linked_history("NEW.AU")] == [
        "OLD.AU",
        "NEW.AU",
    ]
    assert [r["symbol"] for r in database.linked_history("BUY.AU")] == ["BUY.AU"]


def test_quova_recent_merge_preserves_historical_credit(tmp_path):
    store = Warehouse(Database(tmp_path / "market.db"))
    store.initialize()
    today = date(2026, 12, 4)
    first = {
        "ex_date": "2020-01-01",
        "currency": "AUD",
        "amount_per_share": 1,
        "status": "paid",
        "type": "ordinary",
        "franking_credit_per_share": 0.4,
    }
    store.merge_quova_history("AFI.AU", [first], today, historical=True)
    store.merge_quova_history(
        "AFI.AU",
        [{**first, "franking_credit_per_share": None}],
        today,
        historical=False,
    )
    _, saved = store.cached("quova_history", "AFI.AU")
    assert saved["complete"]
    assert (
        enriched_dividends([], saved["events"], today)[0]["franking_credit_per_share"]
        == 0.4
    )


def test_lic_notice_survives_report_refresh(tmp_path):
    database = Database(tmp_path / "market.db")
    database.initialize()
    database.upsert_bars([bar("AFI.AU", "2026-10-01"), bar("MXT.AU", "2026-10-01")])
    database.save_lic_report(
        {"AFI.AU"}, date(2026, 10, 1), "https://www.asx.com.au/report"
    )
    database.save_classification_notice(
        "MXT.AU", "LIT", date(2026, 11, 1), "https://www.asx.com.au/notice"
    )
    database.save_lic_report(
        {"AFI.AU"}, date(2026, 12, 1), "https://www.asx.com.au/report"
    )
    types = {r["symbol"]: r["instrument_type"] for r in database.list_symbols()}
    assert types == {"AFI.AU": "LIC", "MXT.AU": "LIT"}


def test_archive_keeps_valid_bars_and_reports_rejected_dates(monkeypatch):
    from asx_data_feed.providers.eodhd import EodhdProvider

    provider = EodhdProvider("test-only")
    prices = [
        {"date": "2020-01-02", "open": 0, "high": 5, "low": 0, "close": 5},
        {"date": "2020-01-03", "open": 5, "high": 6, "low": 5, "close": 6},
    ]
    monkeypatch.setattr(
        provider,
        "_fetch",
        lambda endpoint, *_: (
            prices if endpoint == "eod" else [{"date": "2020-01-03", "split": "0/1"}]
        ),
    )
    rejected = []
    rows = provider.fetch_eod(
        "OLD.AU", date(2020, 1, 1), date(2020, 1, 4), rejected_dates=rejected
    )
    assert [b.date for b in rows] == [date(2020, 1, 3)]
    assert rejected == ["split:2020-01-03", "2020-01-02"]


def test_confirmed_unused_quova_credits_are_available_again(tmp_path):
    import pytest

    from asx_data_feed.warehouse import QuotaUnavailable

    store = Warehouse(Database(tmp_path / "credits.db"))
    store.initialize()
    day = store.reserve("quova", "2026-12", 10, 10, 10)
    assert day is not None
    with pytest.raises(QuotaUnavailable):
        store.reserve("quova", "2026-12", 1, 10, 10)
    store.release_quova_credits("2026-12", day, 7)
    assert store.reserve("quova", "2026-12", 7, 10, 10) == day
    with pytest.raises(QuotaUnavailable):
        store.reserve("quova", "2026-12", 1, 10, 10)


def test_worker_can_skip_quota_limited_history_without_skipping_other_jobs(tmp_path):
    store = Warehouse(Database(tmp_path / "jobs.db"))
    store.initialize()
    store.enqueue("quova_history", "BHP.AU")
    store.enqueue("archived_history", "OLD.AU")
    assert store.claim(exclude_kind="quova_history")["kind"] == "archived_history"
    assert store.claim(exclude_kind="quova_history") is None
    assert store.claim("quova_history")["kind"] == "quova_history"


def test_quova_isin_lookup_uses_canonical_ticker_for_storage(monkeypatch):
    import io
    import json
    from urllib.parse import parse_qs, urlsplit

    from asx_data_feed.providers import quova

    def response(request, **_kwargs):
        assert parse_qs(urlsplit(request.full_url).query)["symbols"] == [
            "isin:AU000000BHP4"
        ]
        payload = {
            "data": [
                {
                    "instrument": {"symbol": "ASX:BHP"},
                    "dividends": [
                        {"exDate": "2025-01-01", "au": {"frankingCredit": 0.4}}
                    ],
                }
            ],
            "meta": {"credits": 1},
        }
        return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(quova, "urlopen", response)
    usage = []
    events = quova.fetch_announced_dividends(
        "test-only",
        ("BHP.AU",),
        date(2026, 12, 7),
        identifiers={"BHP.AU": "isin:AU000000BHP4"},
        usage=usage,
    )
    assert events["BHP.AU"][0]["franking_credit_per_share"] == 0.4
    assert usage == [1]
