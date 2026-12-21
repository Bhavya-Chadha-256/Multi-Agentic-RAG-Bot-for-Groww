"""Questions, drafts and traces in app.db (tasks 3.10, 3.11; Architecture "Pipeline state").

Only redacted text is stored (rule 4). Every pipeline step appends one trace row, and the Queue screen
builds its timeline from those rows. A question's status follows the stages, so a page refresh or an app
restart shows where it is, and unfinished questions are picked up again (EdgeCase UI-02).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, TypeVar
from zoneinfo import ZoneInfo

from guard.redact import Redaction

IST = ZoneInfo("Asia/Kolkata")
WORKING = ("received", "classifying", "searching", "drafting", "reviewing")
WAITING = "waiting_for_budget"
Result = TypeVar("Result")


class AppStore(Protocol):
    """app.db access: `write` runs a change under the write lock and asks for a push; `read` only reads."""

    def write(self, change: Callable[[sqlite3.Connection], Result]) -> Result: ...

    def read(self, query: Callable[[sqlite3.Connection], Result]) -> Result: ...


def stamp(now: datetime) -> str:
    return now.isoformat(timespec="seconds")


def iso_week(now: datetime) -> str:
    year, week, _ = now.astimezone(IST).isocalendar()
    return f"{year}-W{week:02d}"


def insert_question(  # craftsman-ignore: WARN-PY001
    conn: sqlite3.Connection, redaction: Redaction, origin: str, now: datetime, tag: str | None = None
) -> int:
    """A tagged question (an eval run's) is left out of groups, the pulse, the cache and the edit rate."""
    cursor = conn.execute(
        "INSERT INTO questions (received_at, week, text, pii_types, status, origin, tag, updated_at) "
        "VALUES (?, ?, ?, ?, 'received', ?, ?, ?)",
        (
            stamp(now),
            iso_week(now),
            redaction.text,
            json.dumps(list(redaction.pii_types)),
            origin,
            tag,
            stamp(now),
        ),
    )
    return int(cursor.lastrowid)


def set_status(conn: sqlite3.Connection, question_id: int, status: str, now: datetime) -> None:
    conn.execute(
        "UPDATE questions SET status = ?, updated_at = ? WHERE id = ?", (status, stamp(now), question_id)
    )


def save_route(conn: sqlite3.Connection, question_id: int, values: dict[str, Any]) -> None:
    conn.execute(
        "UPDATE questions SET intent = ?, topic = ?, fund = ?, confidence = ? WHERE id = ?",
        (values["intent"], values["topic"], values["fund"], values["confidence"], question_id),
    )


def save_embedding(conn: sqlite3.Connection, question_id: int, blob: bytes) -> None:
    conn.execute("UPDATE questions SET embedding = ? WHERE id = ?", (blob, question_id))


@dataclass
class TraceStep:
    step: str
    agent: str
    summary: str
    model: str | None = None
    docs: list[str] = field(default_factory=list)
    scores: list[float] = field(default_factory=list)
    tokens: int = 0
    latency_ms: int = 0


def add_trace(conn: sqlite3.Connection, question_id: int, trace: TraceStep, now: datetime) -> None:
    conn.execute(
        "INSERT INTO traces (question_id, step, agent, model, summary, docs_searched, scores, tokens, "
        "latency_ms, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            question_id,
            trace.step,
            trace.agent,
            trace.model,
            trace.summary,
            json.dumps(trace.docs),
            json.dumps(trace.scores),
            trace.tokens,
            trace.latency_ms,
            stamp(now),
        ),
    )


@dataclass
class DraftRecord:
    body: str
    route: str
    flags: list[str] = field(default_factory=list)
    routing_note: dict[str, Any] = field(default_factory=dict)
    citation_url: str | None = None
    footer_date: str | None = None
    section: str | None = None
    source_id: int | None = None
    source_hash: str | None = None
    cached_from: int | None = None
    explainer_id: int | None = None
    prompt_versions: dict[str, str] = field(default_factory=dict)


def insert_draft(conn: sqlite3.Connection, question_id: int, record: DraftRecord, now: datetime) -> int:
    """A new version of the question's draft, waiting for a human (status needs_review)."""
    version = conn.execute(
        "SELECT COALESCE(MAX(version), 0) + 1 FROM drafts WHERE question_id = ?", (question_id,)
    ).fetchone()[0]
    cursor = conn.execute(
        "INSERT INTO drafts (question_id, version, body, route, citation_url, footer_date, section, "
        "source_id, source_hash, routing_note, flags, cached_from, explainer_id, prompt_versions, status, "
        "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'needs_review', ?)",
        (
            question_id,
            version,
            record.body,
            record.route,
            record.citation_url,
            record.footer_date,
            record.section,
            record.source_id,
            record.source_hash,
            json.dumps(record.routing_note),
            json.dumps(record.flags),
            record.cached_from,
            record.explainer_id,
            json.dumps(record.prompt_versions),
            stamp(now),
        ),
    )
    return int(cursor.lastrowid)


def question_row(conn: sqlite3.Connection, question_id: int) -> dict[str, Any] | None:
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
    conn.row_factory = None
    return dict(row) if row else None


def unfinished(conn: sqlite3.Connection, include_waiting: bool = False) -> list[int]:
    """Questions to pick up again after a restart; waiting ones too once the budget allows."""
    statuses = WORKING + ((WAITING,) if include_waiting else ())
    marks = ", ".join("?" for _ in statuses)
    rows = conn.execute(f"SELECT id FROM questions WHERE status IN ({marks}) ORDER BY id", statuses)
    return [row[0] for row in rows.fetchall()]
