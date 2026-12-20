"""Approving an explainer's content (task 4.6; ProblemStatement "Explainers feed the RAG").

Approval records the decision and creates one pending Doc append with its text frozen. Appending is a
separate action with its own approval; rejecting the append leaves the explainer active (EdgeCase EXP-06).
Making the explainer active (and retiring an older one) is link/explainers.py's job, called by the app.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from approvals.model import APPEND_DOC, APPROVED, PENDING, DeliveryTarget, now, record_decision

EXPLAINER = "explainer"


@dataclass(frozen=True)
class ExplainerForApproval:
    explainer_id: int
    title: str
    text: str


def approve_explainer(
    conn: sqlite3.Connection, explainer: ExplainerForApproval, target: DeliveryTarget
) -> int:
    """Approve the content and create its pending Doc append. Returns the action ID. No MCP call."""
    item_id = str(explainer.explainer_id)
    record_decision(conn, EXPLAINER, item_id, APPROVED)
    where = {"tool": "gdocs_append_text", "doc_title": target.doc_title, "doc_id": target.doc_id}
    payload = {"doc_id": target.doc_id, "body": f"{explainer.title}\n\n{explainer.text}"}
    conn.execute(
        "INSERT OR IGNORE INTO actions (item_type, item_id, kind, title, target, payload, status, "
        "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            EXPLAINER,
            item_id,
            APPEND_DOC,
            f"Append explainer '{explainer.title}' to Google Doc",
            json.dumps(where),
            json.dumps(payload),
            PENDING,
            now(),
        ),
    )
    row = conn.execute(
        "SELECT id FROM actions WHERE item_type = ? AND item_id = ? AND kind = ?",
        (EXPLAINER, item_id, APPEND_DOC),
    ).fetchone()
    return row[0]
