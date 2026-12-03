from datetime import date

from asx_data_feed.db import Database
from asx_data_feed.demo import seed_demo_database
from asx_data_feed.returns import calculate_cagrs


def _availability(database: Database, symbol: str) -> list[bool]:
    result = calculate_cagrs(database.all_history(symbol))
    return [period["available"] for period in result["periods"]]


def test_demo_histories_cover_all_cagr_availability_scenarios(tmp_path):
    database = Database(tmp_path / "demo.db")
    database.initialize()
    counts = seed_demo_database(database, date(2026, 12, 3))

    assert set(counts) == {"LONG.AU", "MID8.AU", "MID4.AU", "NEW.AU"}
    assert _availability(database, "LONG.AU") == [True, True, True]
    assert _availability(database, "MID8.AU") == [True, True, False]
    assert _availability(database, "MID4.AU") == [True, False, False]
    assert _availability(database, "NEW.AU") == [False, False, False]
