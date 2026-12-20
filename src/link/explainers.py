"""The explainer lifecycle in app.db (tasks 4.5 to 4.8; ProblemStatement "Explainers feed the RAG").

States: draft, active, rejected, retired, and needs_review, which is derived on read and never stored: an
active explainer needs review when a source it cites has changed since it was written (EdgeCase EXP-04),
so the freshness job never writes to app.db.

- The app copies new weekly drafts from pipeline.db on load, keyed by draft ID (EXP-11).
- Activating an explainer retires the older active one on the same topic and fund (EXP-05).
- The RAG uses an explainer only when active, not needing review, on the question's topic, covering its
  fund or general, and close enough to the question (EXP-07).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

import numpy as np

from link.explainer import ExplainerDraft, explainer_row
from rag.canonical import Lookup, changed, find_active, record_reuse  # noqa: F401  (used by the app)

DRAFT, ACTIVE, REJECTED, RETIRED, NEEDS_REVIEW = "draft", "active", "rejected", "retired", "needs_review"
COLUMNS = (
    "draft_id",
    "iso_week",
    "topic",
    "fund",
    "title",
    "question",
    "bullets",
    "source_urls",
    "source_ids",
    "source_hashes",
    "prompt_version",
    "created_at",
)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def rows(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, args).fetchall()]
    finally:
        conn.row_factory = None


def decode(row: dict[str, Any]) -> dict[str, Any]:
    for key in ("bullets", "source_urls", "source_ids", "source_hashes"):
        row[key] = json.loads(row[key])
    return row


def shown_status(row: dict[str, Any], hashes: Mapping[int, str]) -> str:
    """The stored status, except an active explainer whose source changed shows as needs_review."""
    return NEEDS_REVIEW if row["status"] == ACTIVE and changed(row, hashes) else row["status"]


def insert(conn: sqlite3.Connection, values: dict[str, Any], origin: str, embedding: bytes) -> int | None:
    marks = ", ".join("?" for _ in COLUMNS)
    cursor = conn.execute(
        f"INSERT OR IGNORE INTO explainers ({', '.join(COLUMNS)}, origin, embedding, status) "
        f"VALUES ({marks}, ?, ?, ?)",
        (*(values[key] for key in COLUMNS), origin, embedding, DRAFT),
    )
    return int(cursor.lastrowid) if cursor.rowcount else None


def copy_new_drafts(
    app: sqlite3.Connection, pipeline: sqlite3.Connection, embed: Callable[[str], np.ndarray]
) -> int:
    """Copy weekly explainer drafts the app has not seen yet (Architecture "Data that crosses ...")."""
    have = {row[0] for row in app.execute("SELECT draft_id FROM explainers")}
    fresh = [
        row
        for row in rows(pipeline, "SELECT * FROM explainer_drafts ORDER BY created_at")
        if row["id"] not in have
    ]
    for row in fresh:
        values = {**row, "draft_id": row["id"]}
        insert(app, values, "weekly", np.asarray(embed(row["question"]), dtype=np.float32).tobytes())
    return len(fresh)


def existing_for(conn: sqlite3.Connection, topic: str, fund: str) -> dict[str, Any] | None:
    """A draft or active explainer already on this topic and fund (EdgeCase EXP-10)."""
    found = rows(
        conn,
        "SELECT * FROM explainers WHERE topic = ? AND fund = ? AND status IN ('draft', 'active') "
        "ORDER BY id DESC LIMIT 1",
        (topic, fund),
    )
    return decode(found[0]) if found else None


def save_button_draft(conn: sqlite3.Connection, draft: ExplainerDraft, embedding: np.ndarray) -> int:
    values = explainer_row(draft, now())
    insert(conn, values, "button", np.asarray(embedding, dtype=np.float32).tobytes())
    return conn.execute("SELECT id FROM explainers WHERE draft_id = ?", (values["draft_id"],)).fetchone()[0]


def activate(conn: sqlite3.Connection, explainer_id: int) -> None:
    """Make a draft active and retire the older active explainer on the same topic and fund (EXP-05)."""
    row = conn.execute("SELECT topic, fund, status FROM explainers WHERE id = ?", (explainer_id,)).fetchone()
    if row is None or row[2] not in (DRAFT, ACTIVE):
        raise ValueError("Only a draft can be approved.")
    conn.execute(
        "UPDATE explainers SET status = ? WHERE topic = ? AND fund = ? AND status = ? AND id != ?",
        (RETIRED, row[0], row[1], ACTIVE, explainer_id),
    )
    conn.execute(
        "UPDATE explainers SET status = ?, decided_at = ? WHERE id = ?", (ACTIVE, now(), explainer_id)
    )


def reapprove(conn: sqlite3.Connection, explainer_id: int, hashes: Mapping[int, str]) -> None:
    """After a source change, a human confirms the explainer: its source hashes are brought up to date."""
    row = decode(rows(conn, "SELECT * FROM explainers WHERE id = ?", (explainer_id,))[0])
    current = [hashes.get(int(source_id), "") for source_id in row["source_ids"]]
    conn.execute(
        "UPDATE explainers SET source_hashes = ?, decided_at = ? WHERE id = ?",
        (json.dumps(current), now(), explainer_id),
    )


def reject(conn: sqlite3.Connection, explainer_id: int) -> None:
    conn.execute(
        "UPDATE explainers SET status = ?, decided_at = ? WHERE id = ? AND status = ?",
        (REJECTED, now(), explainer_id, DRAFT),
    )


def list_explainers(conn: sqlite3.Connection, hashes: Mapping[int, str]) -> list[dict[str, Any]]:
    found = [decode(row) for row in rows(conn, "SELECT * FROM explainers ORDER BY id DESC")]
    for row in found:
        row["shown_status"] = shown_status(row, hashes)
    return found


def doc_text(row: dict[str, Any]) -> str:
    """The explainer as appended to the Doc: bullets, then its two official links."""
    bullets = "\n".join(f"• {bullet}" for bullet in row["bullets"])
    return f"{bullets}\nSources: {row['source_urls'][0]} ; {row['source_urls'][1]}"
