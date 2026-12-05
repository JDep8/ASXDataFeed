"""Authenticated HTTP routes and response assembly for DailyBars."""

from __future__ import annotations

import hmac
from datetime import date, timedelta

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, JSONResponse

from . import enrichment
from .config import Settings
from .dashboard import render_dashboard
from .db import Database
from .demo import DEMO_SYMBOL_NAMES
from .market_sync import freshness, sydney_now
from .providers.eodhd import EodhdProvider, ProviderError
from .providers.simulated import SimulatedProvider
from .returns import historical_price_periods
from .warehouse import Warehouse


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the API, initialize storage, and install authentication and routes."""
    settings = settings or Settings.from_env()
    settings.validate_api()
    database = Database(settings.database_path)
    database.initialize()
    database.validate_source(settings.provider)
    warehouse = None
    if settings.provider == "eodhd" and settings.managed_ingestion:
        warehouse = Warehouse(database)
        warehouse.initialize()
    app = FastAPI(
        title="ASX Data Feed",
        version="0.1.0",
        description="Authenticated, read-only personal ASX end-of-day data service.",
    )
    app.state.settings = settings
    app.state.database = database

    access_keys = (
        jwt.PyJWKClient(
            f"{settings.cloudflare_access_issuer}/cdn-cgi/access/certs", timeout=4
        )
        if settings.cloudflare_access_issuer
        else None
    )

    def access_identity(assertion: str | None, audience: str) -> dict | None:
        if access_keys is None or not assertion or not audience:
            return None
        try:
            key = access_keys.get_signing_key_from_jwt(assertion)
            return jwt.decode(
                assertion,
                key.key,
                algorithms=["RS256"],
                issuer=settings.cloudflare_access_issuer,
                audience=audience,
                options={"require": ["iss", "aud", "exp"]},
            )
        except jwt.PyJWTError:
            return None

    def authenticate(
        authorization: str | None = Header(default=None),
        cf_access_jwt_assertion: str | None = Header(default=None),
    ) -> None:
        if access_identity(
            cf_access_jwt_assertion, settings.cloudflare_access_audience
        ):
            return
        scheme, _, token = (authorization or "").partition(" ")
        valid = scheme.lower() == "bearer" and hmac.compare_digest(
            token.encode("utf-8"), settings.api_token.encode("utf-8")
        )
        if not valid:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    @app.get("/health", include_in_schema=False)
    def health() -> dict:
        return {"status": "ok", "version": app.version}

    @app.get("/v1/symbols", dependencies=[Depends(authenticate)])
    def symbols() -> dict:
        return {"items": database.list_symbols()}

    @app.get("/v1/prices/{symbol}/latest", dependencies=[Depends(authenticate)])
    def latest(symbol: str) -> dict:
        row = database.latest_bar(symbol)
        if not row:
            raise HTTPException(
                status_code=404, detail="Symbol or price history not found"
            )
        return row

    @app.get("/v1/prices/{symbol}/history", dependencies=[Depends(authenticate)])
    def history(
        symbol: str,
        start: date | None = None,
        end: date | None = None,
        limit: int = Query(default=1000, ge=1, le=5000),
    ) -> dict:
        if start and end and end < start:
            raise HTTPException(status_code=422, detail="end must be on or after start")
        items = database.history(symbol, start, end, limit)
        if not items:
            raise HTTPException(
                status_code=404, detail="Symbol or price history not found"
            )
        return {"symbol": symbol.upper(), "items": items}

    @app.get("/dashboard", include_in_schema=False)
    def dashboard(request: Request) -> HTMLResponse:
        local = (
            request.client is not None
            and request.client.host in {"127.0.0.1", "::1"}
            and request.url.hostname in {"127.0.0.1", "localhost", "::1"}
            and "cf-ray" not in request.headers
        )
        if not local:
            identity = access_identity(
                request.headers.get("cf-access-jwt-assertion"),
                settings.cloudflare_dashboard_audience,
            )
            if not identity or not identity.get("email"):
                raise HTTPException(status_code=404)
        return HTMLResponse(
            render_dashboard(
                warehouse, database.path, quova_limit=settings.quova_monthly_credits
            ),
            headers={"Cache-Control": "no-store"},
        )

    def research_listing(symbol):
        if warehouse is None:
            raise HTTPException(503, "Managed research unavailable")
        symbol = symbol.upper()
        listing = warehouse.cached("universe", "AU")[1].get(symbol)
        if not listing:
            raise HTTPException(404, "Unknown listing")
        return symbol, listing

    @app.get("/v1/financials/{symbol}", dependencies=[Depends(authenticate)])
    def financials(
        symbol: str,
        period: str = Query("annual", pattern="^(annual|half|ttm|quarterly)$"),
    ):
        ticker, listing = research_listing(symbol)
        return enrichment.fundamentals(
            warehouse, ticker, listing, period, bool(settings.quova_api_key)
        )

    @app.get("/v1/research/{symbol}", dependencies=[Depends(authenticate)])
    def research(symbol: str, compare: str | None = None):
        ticker, listing = research_listing(symbol)
        other = research_listing(compare)[0] if compare else None
        return enrichment.context(
            warehouse, ticker, listing, bool(settings.quova_api_key), other
        )

    @app.get("/v1/refresh-status", dependencies=[Depends(authenticate)])
    def refresh_status() -> dict:
        if warehouse is None:
            return {"managed_ingestion": False}
        _, session = warehouse.cached("latest_session", "AU")
        with database.connect() as connection:
            jobs = connection.execute(
                "SELECT kind,state,count(*) AS count FROM sync_jobs GROUP BY kind,state"
            ).fetchall()
            quota = connection.execute(
                "SELECT provider,period,calls FROM request_quota ORDER BY period DESC LIMIT 6"
            ).fetchall()
        return {
            "managed_ingestion": True,
            "latest_market_session": session or None,
            "coverage": enrichment.coverage(warehouse),
            "jobs": [dict(row) for row in jobs],
            "quota": [dict(row) for row in quota],
        }

    @app.get("/v1/returns/{symbol}", dependencies=[Depends(authenticate)])
    def returns(
        symbol: str,
        start: date | None = None,
        include_delayed_quote: bool = Query(default=False),
    ):
        today = sydney_now().date() if warehouse else date.today()
        if start and start > today:
            raise HTTPException(
                status_code=422, detail="start must be today or earlier"
            )
        ticker = symbol.upper()
        rows = database.all_history(ticker)
        listing = (
            warehouse.cached("universe", "AU")[1].get(ticker) if warehouse else None
        )
        if not rows:
            if warehouse and listing:
                state = warehouse.history_state(ticker, start, False)
                return JSONResponse(
                    status_code=202, content={"symbol": ticker, "history": state}
                )
            raise HTTPException(
                status_code=404, detail="Symbol or price history not found"
            )
        metadata = database.symbol_metadata(ticker)
        listing = listing or metadata.get("listing")
        quote = rows[-1]
        source = quote["source"]
        name = (listing or {}).get("name") or metadata.get("name")
        if not name and source == "simulated":
            name = DEMO_SYMBOL_NAMES.get(ticker)
        past_dividends = [
            {
                "date": bar["trading_date"],
                "amount_per_share": bar["dividend"],
                "source": bar["source"],
            }
            for bar in rows
            if bar["dividend"] > 0 and bar["trading_date"] <= today.isoformat()
        ]
        if source == "eodhd":
            past_dividends = database.dividend_history(ticker)
            if warehouse:
                checked, saved = warehouse.cached("dividends", ticker)
                if checked:
                    past_dividends = saved["events"]
        forecast_end = today + timedelta(days=365)
        expected_dividends = None
        if settings.provider == "simulated" and source == "simulated":
            simulated_bars = SimulatedProvider().fetch_eod(
                ticker, today + timedelta(days=1), forecast_end
            )
            expected_dividends = {
                "source": "simulated",
                "through": forecast_end.isoformat(),
                "items": [
                    {"date": bar.date.isoformat(), "amount_per_share": bar.dividend}
                    for bar in simulated_bars
                    if bar.dividend > 0
                ],
            }
        if warehouse:
            quova_checked, quova = warehouse.cached("quova", ticker)
            if quova_checked:
                quova_events = quova["events"]
                expected_dividends = {
                    "source": "quova",
                    "items": [
                        event
                        for event in quova_events
                        if event.get("payment_date")
                        and event["payment_date"] >= today.isoformat()
                        and event["status"] in {"announced", "confirmed"}
                    ],
                }
                details = {
                    (
                        event["ex_date"],
                        event["currency"],
                        event["amount_per_share"],
                    ): event
                    for event in quova_events
                    if event["status"] != "cancelled"
                }
                past_dividends = [
                    {
                        **event,
                        **{
                            field: details.get(
                                (
                                    event["date"],
                                    event["currency"],
                                    event["amount_per_share"],
                                ),
                                {},
                            ).get(field)
                            for field in (
                                "franked_percent",
                                "franking_credit_per_share",
                                "drp",
                                "tax_rate_percent",
                                "conduit_foreign_income",
                                "type",
                            )
                        },
                    }
                    for event in past_dividends
                ]
        result = {
            "symbol": ticker,
            "symbol_name": name,
            "listing": listing,
            "splits": [
                {"date": bar["trading_date"], "ratio": bar["split_ratio"]}
                for bar in rows
                if bar["split_ratio"] != 1
            ],
            "exchange": metadata.get("exchange"),
            "currency": (listing or {}).get("currency")
            or metadata.get("currency")
            or "AUD",
            "active": bool(metadata["active"]) if "active" in metadata else None,
            "symbol_updated_at": metadata.get("updated_at"),
            "latest_price_ingested_at": quote["ingested_at"],
            "latest_price_age_days": (
                today - date.fromisoformat(quote["trading_date"])
            ).days,
            "data_source": source,
            "first_price_date": rows[0]["trading_date"],
            "price_count": len(rows),
            "latest_quote": quote,
            "dividends": {
                "past": past_dividends,
                "expected": expected_dividends,
            },
            **historical_price_periods(rows),
        }
        if warehouse:
            result["freshness"] = freshness(
                warehouse, ticker, include_delayed_quote, bool(settings.quova_api_key)
            )
            result["freshness"]["upcoming_dividends"] = result["freshness"].pop(
                "quova", {"status": "not_configured"}
            )
            _, bulk = warehouse.cached("bulk_details", result["as_of"])
            result["market_snapshot"] = bulk.get(ticker)
            result["analytics"] = enrichment.analytics(
                rows, past_dividends, result["currency"], today
            )
            result["attribution"] = {"quova": "https://quova.io/"}
            session = warehouse.cached("latest_session", "AU")[1].get("date")
            result["behind_latest_session"] = (
                result["as_of"] < session if session else None
            )
        if include_delayed_quote:
            result["delayed_quote"] = None
            if warehouse:
                result["delayed_quote"] = (
                    warehouse.cached("delayed_quote", ticker)[1] or None
                )
            elif source == "eodhd" and settings.eodhd_api_token:
                provider = EodhdProvider(
                    settings.eodhd_api_token, settings.eodhd_base_url, timeout=8
                )
                try:
                    result["delayed_quote"] = provider.fetch_delayed_quote(ticker)
                except ProviderError:
                    result["delayed_quote_error"] = (
                        "Delayed quote unavailable from EODHD"
                    )
        if start is not None:
            first_date, last_date = start.isoformat(), today.isoformat()
            items = [
                row for row in rows if first_date <= row["trading_date"] <= last_date
            ]
            result["history"] = {
                "start": first_date,
                "end": last_date,
                "count": len(items),
                "items": items,
            }
        if warehouse:
            available = bool(result["history"]["items"]) if start else bool(rows)
            state = warehouse.history_state(ticker, start, available, result["as_of"])
            if start:
                result["history"].update(state)
            else:
                result["reference_history"] = state
            for period in result["periods"]:
                if not period["available"]:
                    period["status"] = (
                        "insufficient_history"
                        if state["status"] == "complete"
                        else state["status"]
                    )
        return result

    return app


def app_factory() -> FastAPI:
    """Build the environment-configured application for the ASGI server."""
    return create_app()
