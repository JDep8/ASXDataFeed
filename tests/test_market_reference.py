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
