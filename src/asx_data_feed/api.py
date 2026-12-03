from __future__ import annotations

import hmac
from datetime import date

from fastapi import Depends, FastAPI, Header, HTTPException, Query, status

from .config import Settings
from .db import Database
from .returns import calculate_cagrs


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.validate_api()
    database = Database(settings.database_path)
    database.initialize()
    app = FastAPI(
        title="ASX Data Feed",
        version="0.1.0",
        description="Authenticated, read-only personal ASX end-of-day data service.",
    )
    app.state.settings = settings
    app.state.database = database

    def authenticate(authorization: str | None = Header(default=None)) -> None:
        scheme, _, token = (authorization or "").partition(" ")
        valid = scheme.lower() == "bearer" and hmac.compare_digest(
            token, settings.api_token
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

    @app.get("/v1/returns/{symbol}", dependencies=[Depends(authenticate)])
    def returns(symbol: str) -> dict:
        rows = database.all_history(symbol)
        if not rows:
            raise HTTPException(
                status_code=404, detail="Symbol or price history not found"
            )
        return {"symbol": symbol.upper(), "currency": "AUD", **calculate_cagrs(rows)}

    return app


def app_factory() -> FastAPI:
    return create_app()
