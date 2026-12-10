import json
import sqlite3

import pytest

from scripts.restore_sqlite_snapshot import restore_snapshot
from scripts.snapshot_sqlite import create_snapshot


def test_snapshot_is_consistent_and_manifested(tmp_path):
    source = tmp_path / "source.db"
    target = tmp_path / "migration.db"
    with sqlite3.connect(source) as connection:
        connection.execute("CREATE TABLE prices (symbol TEXT NOT NULL)")
        connection.executemany(
            "INSERT INTO prices VALUES (?)", [("BHP.AU",), ("CBA.AU",)]
        )

    assert create_snapshot(source, target) == target.resolve()
    with sqlite3.connect(target) as connection:
        assert connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert connection.execute("SELECT count(*) FROM prices").fetchone()[0] == 2

    manifest = json.loads(target.with_suffix(".db.manifest.json").read_text())
    assert manifest["integrity_check"] == "ok"
    assert manifest["table_row_counts"] == {"prices": 2}
    assert len(manifest["sha256"]) == 64
    with sqlite3.connect(source) as connection:
        assert connection.execute("SELECT count(*) FROM prices").fetchone()[0] == 2


def test_snapshot_refuses_to_overwrite_existing_files(tmp_path):
    source = tmp_path / "source.db"
    target = tmp_path / "migration.db"
    sqlite3.connect(source).close()
    target.write_bytes(b"keep")

    with pytest.raises(FileExistsError):
        create_snapshot(source, target)
    assert target.read_bytes() == b"keep"


def test_restore_verifies_manifest_and_refuses_to_overwrite(tmp_path):
    source = tmp_path / "source.db"
    snapshot = tmp_path / "migration.db"
    restored = tmp_path / "restored.db"
    with sqlite3.connect(source) as connection:
        connection.execute("CREATE TABLE prices (symbol TEXT NOT NULL)")
        connection.execute("INSERT INTO prices VALUES ('BHP.AU')")
    create_snapshot(source, snapshot)

    assert restore_snapshot(snapshot, restored) == restored.resolve()
    with sqlite3.connect(restored) as connection:
        assert connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert connection.execute("SELECT count(*) FROM prices").fetchone()[0] == 1
    with pytest.raises(FileExistsError):
        restore_snapshot(snapshot, restored)


def test_restore_rejects_snapshot_hash_mismatch(tmp_path):
    source = tmp_path / "source.db"
    snapshot = tmp_path / "migration.db"
    with sqlite3.connect(source) as connection:
        connection.execute("CREATE TABLE prices (symbol TEXT NOT NULL)")
        connection.execute("INSERT INTO prices VALUES ('BHP.AU')")
    create_snapshot(source, snapshot)
    with snapshot.open("ab") as handle:
        handle.write(b"corrupt")

    with pytest.raises(ValueError, match="SHA-256"):
        restore_snapshot(snapshot, tmp_path / "restored.db")
