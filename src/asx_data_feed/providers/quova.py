"""Fetch and normalize announced distribution events for requested symbols."""

from __future__ import annotations

import json
import logging
import time
from datetime import date, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import httpx

from .eodhd import ProviderError

# A billing hold applies to the whole account, including calendar and financials.
BILLING_REASONS = {
    "trial_ended": "Free trial ended. Select a plan in Quova billing.",
    "trial_credits_exhausted": "Trial credits exhausted. Select a plan in Quova billing.",
    "credits_exhausted": "Plan credits exhausted.",
    "spend_cap_reached": "Account spending cap reached.",
    "payment_failed": "Payment failed. Review Quova billing.",
    "no_active_plan": "No active Quova plan.",
}
PROBE_INTERVAL = 3600


class AccountPaused(ProviderError):
    """Only retain allowlisted codes, never upstream text, links or account IDs."""

    def __init__(self, body):
        try:
            code = json.loads(body).get("code")
        except (ValueError, AttributeError):
            code = None
        self.code = (
            code
            if isinstance(code, str) and code in BILLING_REASONS
            else "payment_required"
        )
        super().__init__(
            "Quova HTTP 402 - " + BILLING_REASONS.get(self.code, "Check Quova billing.")
        )


def pause(store, error=None):
    store.save(
        "provider_status",
        "quova",
        {
            "ok": False,
            "paused": True,
            "code": error.code if error else "zero_balance",
            "error": str(error) if error else "Quova reports no credits remaining.",
            "next_probe": time.time() + PROBE_INTERVAL,
        },
    )
    logging.getLogger(__name__).warning(
        "Quova data jobs paused (%s)", error.code if error else "zero_balance"
    )


def account_available(store, key):
    """Recover a persisted hold via the free usage endpoint, never a paid data request."""
    _, state = store.cached("provider_status", "quova")
    held = state.get("paused") or state.get("error") == "Quova returned HTTP 402"
    checked, _ = store.cached("quova_usage", "account")
    if held and time.time() < state.get("next_probe", 0):
        return False
    if not held and time.time() < checked + 6 * PROBE_INTERVAL:
        return True
    if store.acquire("quova-account-probe", PROBE_INTERVAL) is None:
        return not held
    try:
        response = httpx.get(
            "https://api.quova.io/v1/usage",
            headers={"Authorization": "Bearer " + key},
            timeout=10,
        )
        if response.status_code == 402:
            pause(store, AccountPaused(response.content))
            return False
        response.raise_for_status()
        data = response.json()["data"]
        if not isinstance(data, dict) or "creditsRemaining" not in data:
            raise ValueError
        remaining = data["creditsRemaining"]
        if remaining is not None and (type(remaining) is not int or remaining < 0):
            raise ValueError
        store.save(
            "quova_usage",
            "account",
            {
                "remaining": remaining,
                "used": data.get("creditsUsed"),
                "from": data.get("from"),
                "to": data.get("to"),
            },
        )
        if remaining == 0:
            pause(store)
            return False
    except (httpx.HTTPError, ValueError, KeyError, TypeError, ProviderError) as exc:
        if not held:
            return True
        status = getattr(getattr(exc, "response", None), "status_code", None)
        reason = f"Account check failed ({status or type(exc).__name__})"
        store.save(
            "provider_status",
            "quova",
            {
                **state,
                "ok": False,
                "paused": True,
                "probe_error": reason,
                "next_probe": time.time() + PROBE_INTERVAL,
            },
        )
        return False
    if not held:
        return True
    # The last dividend success stays visible until a new data call succeeds.
    store.save("provider_status", "quova", {"recovering": True})
    with store.database.connect() as conn:
        conn.execute("""UPDATE sync_jobs SET next_at=0 WHERE kind='research:sessions'
                        AND state='failed' AND error LIKE '%402%'""")
    store.enqueue("quova", "BHP.AU")
    logging.getLogger(__name__).info("Quova account available, resuming data jobs")
    return True


def fetch_announced_dividends(
    key: str,
    symbols: tuple[str, ...],
    today: date,
    *,
    start: date | None = None,
    usage: list[int] | None = None,
    failures: dict[str, str] | None = None,
    identifiers: dict[str, str] | None = None,
) -> dict[str, list[dict]]:
    """Fetch upcoming and recently announced per-symbol distribution events."""
    names = {f"ASX:{symbol.removesuffix('.AU')}": symbol for symbol in symbols}
    requested = {
        (identifiers or {}).get(symbol, canonical): symbol
        for canonical, symbol in names.items()
    }
    returned_names = {key.upper(): value for key, value in (names | requested).items()}
    query = urlencode(
        {
            "symbols": ",".join(requested),
            "from": (start or today - timedelta(days=180)).isoformat(),
            "to": (today if start else today + timedelta(days=365)).isoformat(),
        }
    )
    request = Request(
        f"https://api.quova.io/v1/dividends?{query}",
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
    )
    try:
        with urlopen(request, timeout=45 if start else 15) as response:
            payload = json.load(response)
    except HTTPError as exc:
        if exc.code == 402:
            raise AccountPaused(exc.read(8192)) from None
        raise ProviderError(f"Quova returned HTTP {exc.code}") from None
    except TimeoutError:
        raise ProviderError("Quova request timed out") from None
    except URLError as exc:
        raise ProviderError(
            f"Quova connection failed ({type(exc.reason).__name__})"
        ) from None
    except ValueError:
        raise ProviderError("Quova returned invalid JSON") from None

    credits = (payload.get("meta") or {}).get("credits")
    if usage is not None and type(credits) is int and credits >= 0:
        usage.append(credits)
    if failures is not None:
        for error in payload.get("errors") or ():
            symbol = returned_names.get(str(error.get("symbol", "")).upper())
            if symbol and isinstance(error.get("code"), str):
                failures[symbol] = error["code"]
    results = {}
    for listing in payload.get("data", []):
        instrument = listing.get("instrument") or {}
        symbol = returned_names.get(str(listing.get("symbol", "")).upper())
        symbol = symbol or returned_names.get(str(instrument.get("symbol", "")).upper())
        if not symbol:
            continue
        events = []
        for item in listing.get("dividends", []):
            au = item.get("au") or {}
            events.append(
                {
                    "ex_date": item.get("exDate"),
                    "record_date": item.get("recordDate"),
                    "declared_date": item.get("declaredDate"),
                    "payment_date": item.get("payDate"),
                    "amount_per_share": item.get("amount"),
                    "currency": item.get("currency"),
                    "status": item.get("status"),
                    "type": item.get("type"),
                    "franked_percent": au.get("frankedPct"),
                    "franking_credit_per_share": au.get("frankingCredit"),
                    "source": "quova",
                    "drp": item.get("drp"),
                    "tax_rate_percent": au.get("taxRatePct"),
                    "conduit_foreign_income": au.get("conduitForeignIncome"),
                }
            )
        results[symbol] = events
    return results
