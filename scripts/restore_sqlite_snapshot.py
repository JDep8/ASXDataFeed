"""Verify and restore a no-overwrite SQLite migration snapshot."""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from scripts.snapshot_sqlite import _sha256, _table_counts


def restore_snapshot(snapshot_path: Path, destination_path: Path) -> Path:
    snapshot_path = snapshot_path.resolve()
    destination_path = destination_path.resolve()
    manifest_path = snapshot_path.with_suffix(snapshot_path.suffix + ".manifest.json")
    if not snapshot_path.is_file() or not manifest_path.is_file():
        raise FileNotFoundError("Snapshot and its manifest must both exist")
    if snapshot_path == destination_path:
        raise ValueError("Restore destination must differ from the snapshot")
    if destination_path.exists():
        raise FileExistsError("Restore destination already exists; refusing to overwrite")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if _sha256(snapshot_path) != manifest.get("sha256"):
        raise ValueError("Snapshot SHA-256 does not match its manifest")
    with closing(
        sqlite3.connect(f"{snapshot_path.as_uri()}?mode=ro", uri=True)
    ) as db:
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("Snapshot failed SQLite integrity check")
        if _table_counts(db) != manifest.get("table_row_counts"):
            raise ValueError("Snapshot table row counts do not match its manifest")

    destination_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = destination_path.with_name(destination_path.name + ".partial")
    if temporary_path.exists():
        raise FileExistsError(f"Temporary restore file already exists: {temporary_path}")
    try:
        shutil.copyfile(snapshot_path, temporary_path)
        if _sha256(temporary_path) != manifest["sha256"]:
            raise ValueError("Copied snapshot SHA-256 verification failed")
        with closing(
            sqlite3.connect(f"{temporary_path.as_uri()}?mode=ro", uri=True)
        ) as db:
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("Restored copy failed SQLite integrity check")
        temporary_path.replace(destination_path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise
    return destination_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(f"Restored verified snapshot to: {restore_snapshot(args.snapshot, args.destination)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
