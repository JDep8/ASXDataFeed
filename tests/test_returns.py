from datetime import date

from asx_data_feed.returns import historical_price_periods


def _row(
    day: date, close: float, adjusted_close: float | None = None, split_ratio: float = 1
) -> dict:
    return {
        "trading_date": day.isoformat(),
        "close": close,
        "adjusted_close": adjusted_close if adjusted_close is not None else close,
        "split_ratio": split_ratio,
    }


def test_historical_closes_and_split_adjustments():
    rows = [
        _row(date(2015, 1, 2), 100, 50),
        _row(date(2018, 1, 2), 121, 65),
        _row(date(2020, 1, 2), 73, 80, split_ratio=2),
        _row(date(2022, 1, 3), 88.5, 105),
        _row(date(2025, 1, 2), 100, 140),
    ]
    result = historical_price_periods(rows)
    ten_year = next(item for item in result["periods"] if item["years"] == 10)
    assert result["latest_close"] == 100
    assert ten_year["available"] is True
    assert ten_year["target_date"] == "2015-01-02"
    assert ten_year["start_close"] == 100
    assert ten_year["split_adjusted_start_close"] == 50
    assert ten_year["end_close"] == 100
    three_year = result["periods"][0]
    assert three_year["target_date"] == "2022-01-02"
    assert three_year["start_date"] == "2022-01-03"
    assert three_year["start_close"] == 88.5
    assert ten_year["start_adjusted_close"] == 50
    assert ten_year["end_adjusted_close"] == 140
    assert "capital_cagr" not in ten_year
    assert "total_return_cagr" not in ten_year


def test_unavailable_periods_are_explicit():
    result = historical_price_periods(
        [_row(date(2024, 1, 2), 100), _row(date(2025, 1, 2), 110)]
    )
    assert all(
        item
        == {
            "years": years,
            "target_date": date(2025 - years, 1, 2).isoformat(),
            "available": False,
        }
        for item, years in zip(result["periods"], (3, 5, 10))
    )
