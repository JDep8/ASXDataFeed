"""Match provider dividend events without conflating coincident distributions."""

from decimal import Decimal, InvalidOperation

FRANKING_FIELDS = (
    "franked_percent",
    "franking_credit_per_share",
    "drp",
    "tax_rate_percent",
    "conduit_foreign_income",
    "type",
)


def event_key(event):
    """Return a comparable ex-date, currency, and declared cash amount."""
    day = event.get("ex_date") or event.get("date")
    currency = event.get("currency")
    try:
        amount = Decimal(str(event.get("amount_per_share")))
    except InvalidOperation:
        return None
    return (
        (day, currency, amount.normalize())
        if day and currency and amount.is_finite()
        else None
    )


def enriched_dividends(past, quova, today):
    """Merge only unambiguous dividend matches and preserve unknown franking."""
    groups = {}
    for event in quova:
        key = event_key(event)
        if key and event.get("status") != "cancelled" and key[0] <= today.isoformat():
            groups.setdefault(key, []).append(event)
    counts = {}
    for event in past:
        key = event_key(event)
        counts[key] = counts.get(key, 0) + 1
    results = []
    for event in past:
        key = event_key(event)
        candidates = groups.get(key, [])
        match = candidates[0] if len(candidates) == 1 and counts[key] == 1 else {}
        results.append(
            {
                **event,
                **{
                    field: match[field]
                    if match.get(field) is not None
                    else event.get(field)
                    for field in FRANKING_FIELDS
                },
            }
        )
    for key, matches in groups.items():
        if (
            key not in counts
            and len(matches) == 1
            and matches[0].get("status") == "paid"
        ):
            results.append({**matches[0], "date": key[0]})
    return sorted(results, key=lambda event: event["date"])
