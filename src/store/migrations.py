"""Numbered schema migrations. Each program migrates only the file it owns.

Migrations only add tables and columns; they never rename or drop (EdgeCase DAT-05).
The tables the analyser creates in pipeline.db (reviews, classifications and so on) are
left to its own Store and are not repeated here.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from store.files import DbFile, Program, require_writer

VERSION_TABLE = (
    "CREATE TABLE IF NOT EXISTS schema_version "
    "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
)

APP_001_HEARTBEATS = """
CREATE TABLE IF NOT EXISTS heartbeats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    written_at TEXT NOT NULL,
    note TEXT NOT NULL
)
"""

MIGRATIONS: dict[DbFile, tuple[str, ...]] = {
    DbFile.APP: (APP_001_HEARTBEATS,),
    DbFile.PIPELINE: (),
}


class SchemaTooNew(Exception):
    """The file was migrated by newer code than the code now reading it."""


def current_version(conn: sqlite3.Connection) -> int:
    """Return the highest migration applied, or 0 for a file that has none."""
    has_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'"
    ).fetchone()
    if not has_table:
        return 0
    return conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()[0]


def known_version(db_file: DbFile) -> int:
    return len(MIGRATIONS[db_file])


def check_schema(conn: sqlite3.Connection, db_file: DbFile) -> None:
    """Refuse a file whose schema is newer than this code knows."""
    found = current_version(conn)
    if found > known_version(db_file):
        raise SchemaTooNew(
            f"{db_file.value} is at schema {found}; this code knows up to {known_version(db_file)}"
        )


def migrate(conn: sqlite3.Connection, db_file: DbFile, program: Program) -> list[int]:
    """Apply every pending migration in order and return the versions applied."""
    require_writer(db_file, program)
    check_schema(conn, db_file)
    conn.execute(VERSION_TABLE)
    start = current_version(conn)
    applied = []
    for version, statement in enumerate(MIGRATIONS[db_file], start=1):
        if version <= start:
            continue
        conn.execute(statement)
        conn.execute(
            "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
            (version, datetime.now(UTC).isoformat()),
        )
        applied.append(version)
    conn.commit()
    return applied
