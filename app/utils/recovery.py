"""Versioned tenant schema and isolated SQLite recovery drill."""
import argparse
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


def migrate(db):
    db.execute("CREATE TABLE IF NOT EXISTS schema_versions (version INTEGER PRIMARY KEY)")
    row = db.execute("SELECT MAX(version) AS current_version FROM schema_versions").fetchone()
    version = row["current_version"] or 0
    if version > 1:
        raise RuntimeError("Unsupported tenant schema")
    if version < 1:
        db.execute("CREATE INDEX IF NOT EXISTS benchmark_created ON benchmarks(created)")
        db.execute("INSERT INTO schema_versions(version) VALUES (1) ON CONFLICT DO NOTHING")


def backup(source, target):
    source, target = Path(source).resolve(strict=True), Path(target)
    if not source.is_file() or source.stat().st_size == 0:
        raise ValueError("Expected a populated SQLite database")
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        snapshot = Path(folder) / "snapshot"
        with closing(sqlite3.connect(source.as_uri()+"?mode=ro", uri=True)) as live:
            with closing(sqlite3.connect(snapshot)) as copy:
                live.backup(copy)
        snapshot.chmod(0o600)
        with closing(sqlite3.connect(snapshot.as_uri()+"?mode=ro", uri=True)) as copy:
            with closing(sqlite3.connect(str(Path(folder)/"restore"))) as restored:
                copy.backup(restored)
                if restored.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("Recovery integrity check failed")
                if restored.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Broken references")
                tables = restored.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                if not tables:
                    raise ValueError("Missing schema")
                for (name,) in tables:
                    query = 'SELECT COUNT(*) FROM "' + name.replace('"', '""') + '"'
                    if copy.execute(query).fetchone() != restored.execute(query).fetchone():
                        raise ValueError("Recovery count mismatch")
        os.link(snapshot, target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("target")
    args = parser.parse_args()
    backup(args.source, args.target)
    print("SQLite snapshot restored and checked in isolation")
