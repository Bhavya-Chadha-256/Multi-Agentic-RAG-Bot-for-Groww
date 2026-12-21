"""Reads for the screens: pulses and reviews from pipeline.db, decisions and actions from app.db.

The app opens pipeline.db read-only (rule 1). Every write goes to app.db under the write lock.
"""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from approvals.model import DeliveryTarget
from pulse.config import load_settings
from pulse.llm.classify import prompt_version
from pulse.store import Store
from pulse.timeutil import Window, window_bounds_utc, window_for_week
from store.files import DbFile, Program, connect

REPO = Path(__file__).resolve().parents[2]
SETTINGS = REPO / "config" / "pulse.yaml"


@dataclass(frozen=True)
class PulseRow:
    id: str
    iso_week: str
    created_at: str
    title: str
    body: str
    word_count: int
    passed: bool
    issues: list[dict]
    top_themes: list[dict]
    quotes: list[dict]
    confusion: dict | None


def pipeline_conn(folder: Path) -> sqlite3.Connection | None:
    try:
        return connect(folder, DbFile.PIPELINE, Program.APP)
    except FileNotFoundError:
        return None


def app_conn(folder: Path) -> sqlite3.Connection:
    return connect(folder, DbFile.APP, Program.APP)


def has_table(conn: sqlite3.Connection, name: str) -> bool:
    return bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone()
    )


def pulse_weeks(conn: sqlite3.Connection) -> list[str]:
    if not has_table(conn, "pulses"):
        return []
    return [row[0] for row in conn.execute("SELECT DISTINCT iso_week FROM pulses ORDER BY iso_week DESC")]


def latest_pulse(conn: sqlite3.Connection, iso_week: str) -> PulseRow | None:
    row = conn.execute(
        "SELECT id, iso_week, created_at, title, body, word_count, passed, validation, top_themes, quotes, "
        "confusion FROM pulses WHERE iso_week = ? ORDER BY created_at DESC, id DESC LIMIT 1",
        (iso_week,),
    ).fetchone()
    if row is None:
        return None
    validation = json.loads(row[7])
    return PulseRow(
        row[0],
        row[1],
        row[2],
        row[3],
        row[4],
        row[5],
        bool(row[6]),
        validation.get("issues", []),
        json.loads(row[8]),
        json.loads(row[9]),
        json.loads(row[10]) if row[10] else None,
    )


def theme_reviews(folder: Path, iso_week: str, theme_id: str, limit: int = 50) -> list[dict]:
    """The week's scrubbed reviews in one theme: ID, date, rating and text. Never the author."""
    path = folder / DbFile.PIPELINE.value
    if not path.exists():
        return []
    store = Store.open_readonly(path)
    try:
        taxonomy = store.latest_taxonomy()
        if taxonomy is None:
            return []
        window = window_for_week(iso_week, 1, "Asia/Kolkata")
        since, until = window_bounds_utc(
            Window(window.latest_week_start, window.end, iso_week, window.timezone)
        )
        reviews = store.reviews_between(since, until, eligible_only=True)
        labels = store.get_classifications(
            [review.review_id for review in reviews], taxonomy.version, prompt_version()
        )
    finally:
        store.conn.close()
    members = [
        review
        for review in reviews
        if labels.get(review.review_id) and labels[review.review_id].theme_id == theme_id
    ]
    return [
        {
            "ID": review.review_id,
            "Date": f"{review.posted_at:%d %b %Y}",
            "Stars": review.rating,
            "Review": review.text,
        }
        for review in members[:limit]
    ]


def delivery_target(read: callable) -> DeliveryTarget | None:
    """Where an approved pulse goes. None until a real Doc ID is set, so nothing points at a placeholder."""
    delivery = load_settings(SETTINGS).delivery
    doc_id = read("DOC_ID") or delivery.doc_id
    recipient = read("PULSE_RECIPIENT") or delivery.recipient
    if not doc_id or doc_id.startswith("<"):
        return None
    return DeliveryTarget(
        doc_id=doc_id,
        doc_title=read("DOC_TITLE") or "Groww review pulse",
        recipient=None if not recipient or recipient.startswith("<") else recipient,
    )


def count_waiting_actions(folder: Path) -> int:
    conn = app_conn(folder)
    try:
        return conn.execute("SELECT COUNT(*) FROM actions WHERE status IN ('pending', 'unknown')").fetchone()[
            0
        ]
    finally:
        conn.close()


def last_weekly_run(folder: Path) -> str:
    conn = pipeline_conn(folder)
    if conn is None or not has_table(conn, "runs"):
        return "none yet"
    row = conn.execute("SELECT status, summary FROM runs ORDER BY created_at DESC LIMIT 1").fetchone()
    conn.close()
    return run_state(row[0], row[1]) if row else "none yet"


def run_state(status: str | None, summary: str | None) -> str:
    """A run that failed before any model answered stopped on the switch or the ledger, not on a fault."""
    if status == "FAILED" and no_model_call(summary):
        return "stopped before its first model call"
    return status or "running"


def no_model_call(summary: str | None) -> bool:
    try:
        detail = json.loads(summary or "{}")
    except json.JSONDecodeError:
        return False
    return not detail.get("served_models") and not detail.get("tokens_total")


def file_age_minutes(path: Path) -> float | None:
    if not path.exists():
        return None
    return (datetime.now(UTC).timestamp() - os.path.getmtime(path)) / 60
