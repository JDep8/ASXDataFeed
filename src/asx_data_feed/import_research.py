"""Import approved, matched disclosures into the read-only API from a JSON array."""

import argparse
import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from .config import Settings
from .db import Database
from .enrichment import IMPORTS
from .warehouse import Warehouse


def load(store, records):
    universe = store.cached("universe", "AU")[1]
    for record in records:
        kind, symbol, data = record["kind"], record["symbol"], record["data"]
        source = urlparse(record["source"])
        if (
            kind not in IMPORTS
            or symbol not in universe
            or source.scheme != "https"
            or not source.hostname
            or source.username
            or source.query
        ):
            raise ValueError("Invalid kind, listing or public source URL")
        if date.fromisoformat(record["as_of"]) > date.today():
            raise ValueError("Future disclosure")
        json.dumps(data, allow_nan=False)
        if kind == "holdings" and (
            not isinstance(data, list)
            or not data
            or any(
                not isinstance(r["id"], str)
                or not r["id"]
                or not 0 <= r["weight"] <= 1
                or any(
                    r.get(k) is not None and not isinstance(r[k], str)
                    for k in ("sector", "country")
                )
                for r in data
            )
            or sum(r["weight"] for r in data) > 1.005
        ):
            raise ValueError(
                "Expected long-only holdings with identifiers and fractional weights"
            )
        if kind == "abn" and not re.fullmatch("[0-9]{11}", data["abn"]):
            raise ValueError("Expected verified 11-digit ABN")
        if kind == "asic" and not (
            isinstance(data["short_shares"], int) and data["short_shares"] >= 0
        ):
            raise ValueError("Expected number of shares short")
    for record in records:
        key = "import:" + record["kind"]
        symbol = record["symbol"]
        payload = {k: record[k] for k in ("source", "as_of", "data")}
        store.save(key + ":" + payload["as_of"], symbol, payload)
        if store.cached(key, symbol)[1].get("as_of", "") <= payload["as_of"]:
            store.save(key, symbol, payload)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    store = Warehouse(Database(Settings.from_env().database_path))
    load(store, json.loads(args.file.read_text(encoding="utf-8-sig")))
