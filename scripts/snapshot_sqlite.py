"""Create a no-overwrite, integrity-checked SQLite migration snapshot."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path


def _table_counts(connection: sqlite3.Connection) -> dict[str, int]:
    names = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    counts: dict[str, int] = {}
    for (name,) in names:
        quoted = '"' + name.replace('"', '""') + '"'
        counts[name] = int(connection.execute(f"SELECT count(*) FROM {quoted}").fetchone()[0])
    return counts


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def create_snapshot(source_path: Path, target_path: Path) -> Path:
    source_path = source_path.resolve()
    target_path = target_path.resolve()
    manifest_path = target_path.with_suffix(target_path.suffix + ".manifest.json")
    if not source_path.is_file():
        raise FileNotFoundError(f"SQLite source does not exist: {source_path}")
    if source_path == target_path:
        raise ValueError("Snapshot destination must differ from the source")
    if target_path.exists() or manifest_path.exists():
        raise FileExistsError("Snapshot or manifest already exists; refusing to overwrite")

    target_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = target_path.with_name(target_path.name + ".partial")
    if temporary_path.exists():
        raise FileExistsError(f"Temporary snapshot already exists: {temporary_path}")

    try:
        source_uri = f"{source_path.as_uri()}?mode=ro"
        with closing(sqlite3.connect(source_uri, uri=True, timeout=30)) as source, closing(
            sqlite3.connect(temporary_path, timeout=30)
        ) as destination:
            source.backup(destination, pages=256, sleep=0.1)
            integrity = destination.execute("PRAGMA quick_check").fetchone()[0]
            if integrity != "ok":
                raise RuntimeError(f"Snapshot integrity check failed: {integrity}")
            counts = _table_counts(destination)
        temporary_path.replace(target_path)
        manifest = {
            "created_at_utc": datetime.now(UTC).isoformat(),
            "source_file_name": source_path.name,
            "snapshot_file_name": target_path.name,
            "snapshot_bytes": target_path.stat().st_size,
            "sha256": _sha256(target_path),
            "integrity_check": "ok",
            "table_row_counts": counts,
        }
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return target_path
    except Exception:
        temporary_path.unlink(missing_ok=True)
        target_path.unlink(missing_ok=True)
        manifest_path.unlink(missing_ok=True)
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Live SQLite database path")
    parser.add_argument("destination", type=Path, help="New snapshot path")
    args = parser.parse_args()
    snapshot = create_snapshot(args.source, args.destination)
    manifest = snapshot.with_suffix(snapshot.suffix + ".manifest.json")
    print(f"Verified snapshot: {snapshot}")
    print(f"Manifest: {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
