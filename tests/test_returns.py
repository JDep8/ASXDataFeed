from datetime import date

import pytest

from asx_data_feed.returns import calculate_cagrs


def _row(
    day: date, close: float, adjusted_close: float | None = None, split_ratio: float = 1
) -> dict:
    return {
        "trading_date": day.isoformat(),
        "close": close,
        "adjusted_close": adjusted_close if adjusted_close is not None else close,
        "split_ratio": split_ratio,
    }


def test_capital_and_total_return_cagr():
    rows = [
        _row(date(2015, 1, 2), 100, 50),
        _row(date(2018, 1, 2), 121, 65),
        _row(date(2020, 1, 2), 73, 80, split_ratio=2),
        _row(date(2022, 1, 3), 88.5, 105),
        _row(date(2025, 1, 2), 100, 140),
    ]
    result = calculate_cagrs(rows)
    ten_year = next(item for item in result["periods"] if item["years"] == 10)
    assert ten_year["available"] is True
    assert ten_year["capital_cagr"] == pytest.approx(2**0.1 - 1, rel=0.002)
    assert ten_year["total_return_cagr"] > ten_year["capital_cagr"]


def test_unavailable_periods_are_explicit():
    result = calculate_cagrs([_row(date(2024, 1, 2), 100), _row(date(2025, 1, 2), 110)])
    assert all(
        item == {"years": years, "available": False}
        for item, years in zip(result["periods"], (3, 5, 10))
    )
