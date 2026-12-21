"""Decisions on reply drafts (task 3.12; EdgeCase APR-07, APR-09).

Approve, edit then approve, or reject. Each is one conditional update on a draft that still needs review,
so the first decision wins and a second person is told it is already decided (APR-09). An approved reply
is final: it is never edited again; the question is asked again for a new draft (APR-07). An edit makes a
new version and keeps the old one, with the reason in `edits`.

The edited text and reason must already have passed agents.edits.vet_edit (the redactor and the reply
validator, EdgeCase PII-10, PII-11, APR-08): approvals/ may not import guard/.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from approvals.model import APPROVED, REJECTED, DecisionRefused, audit, now, record_decision

NEEDS_REVIEW, EDITED = "needs_review", "edited"
DRAFT = "draft"
COPIED = (
    "question_id",
    "route",
    "citation_url",
    "footer_date",
    "section",
    "source_id",
    "source_hash",
    "routing_note",
    "flags",
    "explainer_id",
    "cached_from",
    "prompt_versions",
)


@dataclass(frozen=True)
class Edit:
    body: str
    reason: str


def claim(conn: sqlite3.Connection, draft_id: int, status: str) -> None:
    """Move a draft out of needs_review, or refuse if someone decided first."""
    changed = conn.execute(
        "UPDATE drafts SET status = ?, decided_at = ? WHERE id = ? AND status = ?",
        (status, now(), draft_id, NEEDS_REVIEW),
    ).rowcount
    if changed == 0:
        raise DecisionRefused("This draft is already decided.")


def question_of(conn: sqlite3.Connection, draft_id: int) -> int:
    row = conn.execute("SELECT question_id FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    if row is None:
        raise DecisionRefused(f"No draft {draft_id}.")
    return row[0]


def mark_question(conn: sqlite3.Connection, question_id: int, status: str) -> None:
    conn.execute("UPDATE questions SET status = ?, updated_at = ? WHERE id = ?", (status, now(), question_id))


def approve_draft(conn: sqlite3.Connection, draft_id: int) -> None:
    question_id = question_of(conn, draft_id)
    route = conn.execute("SELECT route FROM drafts WHERE id = ?", (draft_id,)).fetchone()[0]
    if route == "handover":  # an account question: the agent writes the reply through Edit (vetted there)
        raise DecisionRefused("Write the reply first: only you can see the investor's account.")
    claim(conn, draft_id, APPROVED)
    record_decision(conn, DRAFT, str(draft_id), APPROVED)
    mark_question(conn, question_id, APPROVED)


def reject_draft(conn: sqlite3.Connection, draft_id: int, reason: str | None = None) -> None:
    question_id = question_of(conn, draft_id)
    claim(conn, draft_id, REJECTED)
    record_decision(conn, DRAFT, str(draft_id), REJECTED, reason)
    mark_question(conn, question_id, REJECTED)


def edit_and_approve(conn: sqlite3.Connection, draft_id: int, edit: Edit) -> int:
    """Save the vetted edit as a new, approved version. Returns the new draft's ID."""
    question_id = question_of(conn, draft_id)
    claim(conn, draft_id, EDITED)
    old = conn.execute(
        f"SELECT version, body, {', '.join(COPIED)} FROM drafts WHERE id = ?", (draft_id,)
    ).fetchone()
    stamp = now()
    columns = ", ".join(COPIED)
    cursor = conn.execute(
        f"INSERT INTO drafts (version, body, {columns}, status, created_at, decided_at) "
        f"VALUES (?, ?, {', '.join('?' for _ in COPIED)}, ?, ?, ?)",
        (old[0] + 1, edit.body, *old[2:], APPROVED, stamp, stamp),
    )
    new_id = int(cursor.lastrowid)
    topic = conn.execute("SELECT topic FROM questions WHERE id = ?", (question_id,)).fetchone()[0]
    conn.execute(
        "INSERT INTO edits (draft_id, topic, before, after, reason, at) VALUES (?, ?, ?, ?, ?, ?)",
        (draft_id, topic, old[1], edit.body, edit.reason, stamp),
    )
    record_decision(conn, DRAFT, str(new_id), APPROVED, edit.reason)
    audit(conn, DRAFT, str(draft_id), "edited", EDITED)
    mark_question(conn, question_id, EDITED)
    return new_id


def draft_history(conn: sqlite3.Connection, question_id: int) -> list[dict]:
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT d.id, d.version, d.body, d.status, d.created_at, d.decided_at, e.reason FROM drafts d "
        "LEFT JOIN edits e ON e.draft_id = d.id WHERE d.question_id = ? ORDER BY d.version",
        (question_id,),
    ).fetchall()
    conn.row_factory = None
    return [dict(row) for row in rows]
