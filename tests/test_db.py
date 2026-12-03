from datetime import date

from asx_data_feed.db import Database
from asx_data_feed.models import EodBar


def _bar(close: float) -> EodBar:
    return EodBar(
        "CBA.AU",
        date(2025, 1, 2),
        close,
        close,
        close,
        close,
        close,
        100,
        source="test",
    )


def test_upsert_is_idempotent(tmp_path):
    database = Database(tmp_path / "prices.db")
    database.initialize()
    database.upsert_bars([_bar(100)])
    database.upsert_bars([_bar(101)])
    assert database.latest_bar("cba.au")["close"] == 101
    assert database.list_symbols()[0]["price_count"] == 1
