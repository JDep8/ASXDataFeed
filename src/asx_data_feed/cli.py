from __future__ import annotations

import argparse
import json
import logging
import secrets
from datetime import date

import uvicorn

from .config import Settings
from .db import Database
from .demo import seed_demo_database
from .ingestion import build_provider, daily_window, default_history_start, ingest


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="asx-data-feed")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("init-db", help="Create or upgrade the local database")
    history = subparsers.add_parser("ingest-history", help="Load historical EOD data")
    history.add_argument("--years", type=int, default=11)
    history.add_argument("--end", type=date.fromisoformat, default=date.today())
    daily = subparsers.add_parser("ingest-daily", help="Load missing daily EOD data")
    daily.add_argument("--date", type=date.fromisoformat, default=date.today())
    demo = subparsers.add_parser(
        "seed-demo", help="Create four synthetic listing-age test scenarios"
    )
    demo.add_argument("--date", type=date.fromisoformat, default=date.today())
    subparsers.add_parser("serve", help="Run the API server")
    subparsers.add_parser(
        "generate-token", help="Print a cryptographically secure API token"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "generate-token":
        print(secrets.token_urlsafe(48))
        return 0
    settings = Settings.from_env()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    database = Database(settings.database_path)
    database.initialize()
    if args.command == "init-db":
        print(f"Initialized {database.path}")
        return 0
    if args.command == "seed-demo":
        if settings.provider != "simulated":
            raise SystemExit("seed-demo requires ASX_PROVIDER=simulated")
        counts = seed_demo_database(database, args.date)
        print(json.dumps({"provider": "simulated", "rows": counts}, indent=2))
        return 0
    if args.command == "serve":
        settings.validate_api()
        uvicorn.run(
            "asx_data_feed.api:app_factory",
            factory=True,
            host=settings.host,
            port=settings.port,
            log_level=settings.log_level.lower(),
        )
        return 0
    provider = build_provider(settings)
    if args.command == "ingest-history":
        if args.years < 1 or args.years > 30:
            raise SystemExit("--years must be between 1 and 30")
        counts = ingest(
            database,
            provider,
            settings.symbols,
            default_history_start(args.end, args.years),
            args.end,
        )
    elif settings.provider == "eodhd":
        # EODHD recalculates historical adjusted closes after corporate actions.
        # Refresh the full return window so stored total-return data stays coherent.
        counts = ingest(
            database,
            provider,
            settings.symbols,
            default_history_start(args.date, 11),
            args.date,
        )
    else:
        counts = {}
        for symbol in settings.symbols:
            start, end = daily_window(database, symbol, args.date)
            counts.update(ingest(database, provider, (symbol,), start, end))
    print(json.dumps({"provider": settings.provider, "rows": counts}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
