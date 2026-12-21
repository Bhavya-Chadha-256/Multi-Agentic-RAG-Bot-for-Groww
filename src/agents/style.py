"""Learning from human edits (task 5.5; ProblemStatement "Learning from human edits"; EdgeCase INJ-08).

The drafter gets up to 2 recent edited replies on the same topic, each under 120 tokens, as style examples
only: facts must come from the passages. Edits tagged "Wrong fact" are never used (they are listed on the
Sources screen for checking). Staff-typed text is untrusted: an edit the injection detector flags is skipped,
and examples enter the prompt only inside a JSON field (rule 7).
"""

from __future__ import annotations

import re
import sqlite3
from datetime import date, timedelta

from guard.injection import detect

MAX_EXAMPLES = 2
MAX_CHARS = 480  # about 120 tokens
WRONG_FACT = "Wrong fact"
META = re.compile(r"^\s*(?:Source:|Last updated from sources:).*$", re.IGNORECASE | re.MULTILINE)


def answer_only(body: str) -> str:
    return META.sub("", body).strip()


def style_examples(conn: sqlite3.Connection, topic: str) -> list[str]:
    """The newest usable edited replies on the topic, answer text only."""
    rows = conn.execute(
        "SELECT e.after FROM edits e LEFT JOIN drafts d ON d.id = e.draft_id WHERE e.topic = ? "
        "AND e.reason != ? AND COALESCE(d.route, '') != 'handover' ORDER BY e.id DESC LIMIT 20",
        (topic, WRONG_FACT),
    ).fetchall()
    examples = []
    for (after,) in rows:
        text = answer_only(after)
        if text and len(text) <= MAX_CHARS and not detect(text).flagged:
            examples.append(text)
        if len(examples) == MAX_EXAMPLES:
            break
    return examples


def wrong_fact_edits(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT e.draft_id, e.topic, e.before, e.after, e.at, d.source_id FROM edits e "
        "LEFT JOIN drafts d ON d.id = e.draft_id WHERE e.reason = ? ORDER BY e.id DESC",
        (WRONG_FACT,),
    ).fetchall()
    keys = ("draft_id", "topic", "before", "after", "at", "source_id")
    return [dict(zip(keys, row, strict=True)) for row in rows]


def weekly_edit_rate(conn: sqlite3.Connection, weeks: int = 8, today: date | None = None) -> list[dict]:
    """Per ISO week: the share of approved drafts that were edited first (it should fall over time)."""
    since = ((today or date.today()) - timedelta(weeks=weeks)).isoformat()
    rows = conn.execute(
        "SELECT q.week, SUM(q.status = 'edited'), SUM(q.status IN ('approved', 'edited')) FROM questions q "
        "WHERE q.tag IS NULL AND q.received_at >= ? AND COALESCE(q.intent, '') != 'account_specific' "
        "GROUP BY q.week ORDER BY q.week",  # the agent writes every account reply, so those never count
        (since,),
    ).fetchall()
    return [
        {
            "week": week,
            "edited": edited,
            "approved": total,
            "rate": round(edited / total, 3) if total else 0.0,
        }
        for week, edited, total in rows
    ]
