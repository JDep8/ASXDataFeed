"""Command-line entry points for serving, ingestion, maintenance, and backups."""

from __future__ import annotations

import argparse
import json
import logging
import secrets
import sqlite3
from datetime import date, datetime
from pathlib import Path

import uvicorn

from .asx_reference import code_changes, lic_symbols
from .config import Settings
from .db import Database
from .demo import seed_demo_database
from .ingestion import build_provider, daily_window, default_history_start, ingest
from .market_sync import MarketSync, sydney_now
from .warehouse import Warehouse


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
    subparsers.add_parser("backup", help="Save a verified SQLite backup")
    reference = subparsers.add_parser(
        "import-listing-reference",
        help="Import verified corporate actions and classification notices",
    )
    reference.add_argument("path", type=Path)
    codes = subparsers.add_parser(
        "import-asx-code-changes", help="Import a locally obtained ASX code-change page"
    )
    codes.add_argument("path", type=Path)
    lic_report = subparsers.add_parser(
        "import-lic-report", help="Import a locally obtained ASX LIC workbook"
    )
    lic_report.add_argument("path", type=Path)
    lic_report.add_argument("--period", type=date.fromisoformat, required=True)
    lic_report.add_argument("--source", required=True)
    subparsers.add_parser(
        "sync-worker", help="Run the market refresh and history queue"
    )
    refresh = subparsers.add_parser("sync-market", help="Refresh the whole ASX session")
    refresh.add_argument("--date", type=date.fromisoformat)
    subparsers.add_parser(
        "generate-token", help="Print a cryptographically secure API token"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Parse a command, load settings, and execute the selected operation."""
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
    if args.command == "import-listing-reference":
        payload = json.loads(args.path.read_text(encoding="utf-8-sig"))
        events = payload.get("events", [])
        classifications = payload.get("classifications", [])
        database.save_listing_events(events)
        for item in classifications:
            database.save_classification_notice(
                item["symbol"],
                item["type"],
                date.fromisoformat(item["effective_date"]),
                item["source"],
            )
        print(
            json.dumps({"events": len(events), "classifications": len(classifications)})
        )
        return 0
    if args.command == "import-asx-code-changes":
        events = code_changes(
            args.path.read_text(encoding="utf-8-sig", errors="replace")
        )
        database.save_listing_events(events)
        print(json.dumps({"events": len(events)}))
        return 0
    if args.command == "import-lic-report":
        if not args.source.startswith("https://"):
            raise SystemExit("--source must be an HTTPS URL for the workbook")
        period = args.period.replace(day=1)
        if period > sydney_now().date():
            raise SystemExit("--period cannot be in the future")
        symbols = lic_symbols(args.path.read_bytes())
        database.save_lic_report(symbols, period, args.source)
        print(json.dumps({"period": period.isoformat(), "lics": len(symbols)}))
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
    if args.command == "backup":
        warehouse = Warehouse(database)
        warehouse.initialize()
        folder = database.path.parent / "backups"
        folder.mkdir(exist_ok=True)
        target = folder / f"{database.path.stem}-{datetime.now():%Y%m%d-%H%M%S}.db"
        temporary = target.with_suffix(".tmp")
        with database.connect() as source, sqlite3.connect(temporary) as backup:
            source.backup(backup)
            if backup.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("Database backup failed integrity check")
        backup.close()
        temporary.replace(target)
        warehouse.save("backup", "local", {"file": target.name})
        for expired in sorted(folder.glob(f"{database.path.stem}-*.db"), reverse=True)[
            4:
        ]:
            expired.unlink()
        print(f"Verified backup: {target.name}")
        return 0
    if args.command in {"sync-worker", "sync-market"} or (
        args.command == "ingest-daily" and settings.managed_ingestion
    ):
        if settings.provider != "eodhd":
            raise SystemExit("Managed market refresh requires ASX_PROVIDER=eodhd")
        database.validate_source("eodhd")
        warehouse = Warehouse(database)
        warehouse.initialize()
        sync = MarketSync(settings, warehouse)
        if args.command == "sync-worker":
            sync.worker()
        else:
            sync.refresh_market(sydney_now(), force=getattr(args, "date", None))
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
