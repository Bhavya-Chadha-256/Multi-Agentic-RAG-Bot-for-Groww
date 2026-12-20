"""The change log (task 5.7): launches and fixes, so a comparison can show them as signal, not proof.

Staff-typed text is an entry point: the app redacts it before saving (EdgeCase PII-11), and it reaches a
prompt only inside a JSON field and only when the injection detector passes it (INJ-08).
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime


def add_change(conn: sqlite3.Connection, day: date, title: str, theme_id: str | None) -> None:
    conn.execute(
        "INSERT INTO change_log (day, title, theme_id, created_at) VALUES (?, ?, ?, ?)",
        (day.isoformat(), title.strip(), theme_id, datetime.now(UTC).isoformat(timespec="seconds")),
    )


def changes_between(conn: sqlite3.Connection, start: date, end: date) -> list[dict]:
    rows = conn.execute(
        "SELECT day, title, theme_id FROM change_log WHERE day BETWEEN ? AND ? ORDER BY day",
        (start.isoformat(), end.isoformat()),
    ).fetchall()
    return [{"day": day, "title": title, "theme_id": theme_id} for day, title, theme_id in rows]


def all_changes(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT day, title, theme_id FROM change_log ORDER BY day DESC").fetchall()
    return [{"Date": day, "What changed": title, "Theme": theme_id or ""} for day, title, theme_id in rows]
