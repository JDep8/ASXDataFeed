"""Calculate date-based historical reference prices from stored daily bars."""

from __future__ import annotations

import math
from datetime import date


def _anniversary(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year - years)
    except ValueError:
        return value.replace(year=value.year - years, day=28)


def historical_price_periods(
    rows: list[dict], periods: tuple[int, ...] = (3, 5, 10)
) -> dict:
    """Return available price reference points for each requested anniversary."""
    if not rows:
        raise ValueError("no price history available")
    ordered = sorted(rows, key=lambda row: row["trading_date"])
    end_row = ordered[-1]
    end_date = date.fromisoformat(end_row["trading_date"])
    results: list[dict] = []
    for years in periods:
        target = _anniversary(end_date, years)
        period = {"years": years, "target_date": target.isoformat()}
        candidates = [
            row for row in ordered if date.fromisoformat(row["trading_date"]) >= target
        ]
        if not candidates:
            results.append({**period, "available": False})
            continue
        start_row = candidates[0]
        start_date = date.fromisoformat(start_row["trading_date"])
        if (start_date - target).days > 10:
            results.append({**period, "available": False})
            continue
        interval = [
            row
            for row in ordered
            if start_date <= date.fromisoformat(row["trading_date"]) <= end_date
        ]
        if start_date >= end_date or float(start_row["close"]) <= 0:
            results.append({**period, "available": False})
            continue
        subsequent_split_factor = math.prod(
            float(row.get("split_ratio") or 1) for row in interval[1:]
        )
        split_adjusted_start = float(start_row["close"]) / subsequent_split_factor
        results.append(
            {
                **period,
                "available": True,
                "start_date": start_date.isoformat(),
                "start_close": float(start_row["close"]),
                "split_adjusted_start_close": split_adjusted_start,
                "end_date": end_date.isoformat(),
                "end_close": float(end_row["close"]),
                "start_adjusted_close": start_row.get("adjusted_close")
                or start_row["close"],
                "end_adjusted_close": end_row.get("adjusted_close") or end_row["close"],
            }
        )
    return {
        "as_of": end_date.isoformat(),
        "latest_close": float(end_row["close"]),
        "periods": results,
    }
