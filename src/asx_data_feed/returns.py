from __future__ import annotations

import math
from datetime import date


def _anniversary(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year - years)
    except ValueError:
        return value.replace(year=value.year - years, day=28)


def calculate_cagrs(rows: list[dict], periods: tuple[int, ...] = (3, 5, 10)) -> dict:
    if not rows:
        raise ValueError("no price history available")
    ordered = sorted(rows, key=lambda row: row["trading_date"])
    end_row = ordered[-1]
    end_date = date.fromisoformat(end_row["trading_date"])
    results: list[dict] = []
    for years in periods:
        target = _anniversary(end_date, years)
        candidates = [
            row for row in ordered if date.fromisoformat(row["trading_date"]) >= target
        ]
        if not candidates:
            results.append({"years": years, "available": False})
            continue
        start_row = candidates[0]
        start_date = date.fromisoformat(start_row["trading_date"])
        if (start_date - target).days > 10:
            results.append({"years": years, "available": False})
            continue
        interval = [
            row
            for row in ordered
            if start_date <= date.fromisoformat(row["trading_date"]) <= end_date
        ]
        elapsed_years = (end_date - start_date).days / 365.2425
        if elapsed_years <= 0 or float(start_row["close"]) <= 0:
            results.append({"years": years, "available": False})
            continue
        subsequent_split_factor = math.prod(
            float(row.get("split_ratio") or 1) for row in interval[1:]
        )
        split_adjusted_start = float(start_row["close"]) / subsequent_split_factor
        capital_multiple = float(end_row["close"]) / split_adjusted_start
        total_multiple = float(
            end_row.get("adjusted_close") or end_row["close"]
        ) / float(start_row.get("adjusted_close") or start_row["close"])
        results.append(
            {
                "years": years,
                "available": True,
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "capital_cagr": math.pow(capital_multiple, 1 / elapsed_years) - 1,
                "total_return_cagr": math.pow(total_multiple, 1 / elapsed_years) - 1,
            }
        )
    return {"as_of": end_date.isoformat(), "periods": results}
