"""What the Question queue screen shows (task 3.13): the filtered list and one question's detail.

Read-only queries on app.db. The screen holds no logic; it shows what these return.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any

LATEST_DRAFT = "(SELECT MAX(version) FROM drafts WHERE question_id = q.id)"


@dataclass(frozen=True)
class Filters:
    status: str = "all"
    intent: str = "all"
    topic: str = "all"
    fund: str = "all"
    flagged_only: bool = False
    week: str = "all"


def rows(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, args).fetchall()]
    finally:
        conn.row_factory = None


def where_clause(filters: Filters) -> tuple[str, list[Any]]:
    parts, args = ["q.tag IS NULL"], []
    for column in ("status", "intent", "topic", "fund", "week"):
        value = getattr(filters, column)
        if value != "all":
            parts.append(f"q.{column} = ?")
            args.append(value)
    if filters.flagged_only:
        parts.append("d.flags != '[]'")
    return " AND ".join(parts), args


def list_questions(conn: sqlite3.Connection, filters: Filters, limit: int = 200) -> list[dict[str, Any]]:
    where, args = where_clause(filters)
    found = rows(
        conn,
        f"SELECT q.id, q.received_at, q.week, q.text, q.pii_types, q.intent, q.topic, q.fund, q.status, "
        f"d.flags FROM questions q LEFT JOIN drafts d ON d.question_id = q.id AND d.version = {LATEST_DRAFT} "
        f"WHERE {where} ORDER BY q.id DESC LIMIT ?",
        (*args, limit),
    )
    for row in found:
        row["flags"] = json.loads(row["flags"] or "[]")
        row["pii_types"] = json.loads(row["pii_types"] or "[]")
    return found


def filter_options(conn: sqlite3.Connection) -> dict[str, list[str]]:
    options = {}
    for column in ("status", "intent", "topic", "fund", "week"):
        values = conn.execute(
            f"SELECT DISTINCT {column} FROM questions WHERE {column} IS NOT NULL ORDER BY 1"
        )
        options[column] = ["all", *(row[0] for row in values.fetchall())]
    return options


def question_detail(conn: sqlite3.Connection, question_id: int) -> dict[str, Any] | None:
    question = rows(
        conn,
        "SELECT id, received_at, text, pii_types, intent, topic, fund, status FROM questions WHERE id = ?",
        (question_id,),
    )
    if not question:
        return None
    detail = question[0]
    detail["pii_types"] = json.loads(detail["pii_types"] or "[]")
    drafts = rows(conn, "SELECT * FROM drafts WHERE question_id = ? ORDER BY version", (question_id,))
    for draft in drafts:
        for key in ("flags", "routing_note", "prompt_versions"):
            draft[key] = json.loads(draft[key] or ("[]" if key == "flags" else "{}"))
    detail["drafts"] = drafts
    detail["draft"] = drafts[-1] if drafts else None
    detail["traces"] = rows(
        conn,
        "SELECT step, agent, model, summary, docs_searched, scores, tokens, "
        "latency_ms, at FROM traces WHERE question_id = ? ORDER BY id",
        (question_id,),
    )
    return detail


def cited_by(conn: sqlite3.Connection) -> dict[int, int]:
    """How many approved replies cite each source (task 3.14)."""
    found = conn.execute(
        "SELECT source_id, COUNT(*) FROM drafts "
        "WHERE status = 'approved' AND source_id IS NOT NULL GROUP BY 1"
    )
    return dict(found.fetchall())
