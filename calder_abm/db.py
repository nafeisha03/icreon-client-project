"""SQLite helpers."""

from __future__ import annotations

import sqlite3
import sys
import zlib
from pathlib import Path

from calder_abm.paths import CONFIG, PROJECT, SCHEMA, data_root

# Settings that change who may see a page or what a page offers, not what the build writes.
_NOT_IN_BUILD = {"roles.yaml", "write_back.yaml", "ask.yaml", "today.yaml", "headings.yaml"}


def connect(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = OFF")
    return conn


def init_db(path: Path | str) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    conn = connect(path)
    conn.executescript(SCHEMA.read_text())
    conn.execute(f"PRAGMA user_version = {build_stamp()}")
    return conn


def build_stamp() -> int:
    """A number that changes whenever the schema, the rules code or the rule settings change.

    It is written into every database when it is built (PRAGMA user_version). A database whose number differs
    was built by another version of the tool: its columns may be missing, and its answers are not today's rules.
    """
    crc = 0
    files = [SCHEMA, *sorted((PROJECT / "calder_abm").glob("*.py")), *sorted(CONFIG.glob("*.yaml"))]
    for path in files:
        if path.name in _NOT_IN_BUILD:
            continue
        crc = zlib.crc32(path.name.encode("utf-8"), crc)
        crc = zlib.crc32(path.read_bytes(), crc)
    return (crc & 0x7FFFFFFF) or 1


def is_current(path: Path | str) -> bool:
    """True when the database is there and was built by this version of the schema, the rules and the settings."""
    path = Path(path)
    if not path.exists():
        return False
    try:
        conn = sqlite3.connect(path)
        try:
            stamp = conn.execute("PRAGMA user_version").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    return stamp == build_stamp()


def build_reviews(conn: sqlite3.Connection, cfg: dict | None = None) -> list[str]:
    """The review dates this database is being built for, oldest first.

    The demonstration is built for the dates in config/scenario.yaml. The one account list can have one more,
    the day of the newest record that was added (dashboard/book.py), so a step that needs "the last review
    date" reads it from the build, not from the settings.
    """
    import json

    try:
        row = conn.execute("SELECT review_dates FROM pipeline_runs ORDER BY rowid DESC LIMIT 1").fetchone()
        dates = json.loads(row[0]) if row and row[0] else []
    except (sqlite3.Error, ValueError):
        dates = []
    if dates:
        return [str(day) for day in dates]
    if cfg is None:
        from calder_abm.config_loader import load_all

        cfg = load_all()
    return list(cfg["scenario"]["review_dates"])


def insert_many(conn: sqlite3.Connection, table: str, rows: list[dict]) -> None:
    if not rows:
        return
    columns = list(rows[0].keys())
    placeholders = ", ".join("?" for _ in columns)
    collist = ", ".join(columns)
    sql = f"INSERT INTO {table} ({collist}) VALUES ({placeholders})"
    conn.executemany(sql, [tuple(row[col] for col in columns) for row in rows])


if __name__ == "__main__":
    # python -m calder_abm.db [path]: exit 0 when the database is current, 1 when it is missing or older.
    # start.sh uses this to decide whether to build again.
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else data_root() / "calder_abm.db"
    sys.exit(0 if is_current(target) else 1)
