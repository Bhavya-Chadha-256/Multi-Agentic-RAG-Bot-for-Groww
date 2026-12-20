"""Content decisions and external actions (Architecture section 8; Implementation task 1.10).

A content decision (approve or reject a pulse, explainer or reply) is a row in `decisions`.
Approving a pulse creates its external actions as `pending`, each with a payload frozen at that
moment. Approving an action is a separate human decision; running it is the executor's job.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

PENDING, APPROVED, REJECTED, SUPERSEDED = "pending", "approved", "rejected", "superseded"
RUNNING, DONE, FAILED, UNKNOWN = "running", "done", "failed", "unknown"
APPEND_DOC, CREATE_DRAFT = "append_doc", "create_draft"


class DecisionRefused(Exception):
    """The item is not in a state that allows this decision."""


@dataclass(frozen=True)
class PulseForApproval:
    pulse_id: str
    iso_week: str
    title: str
    body: str
    passed: bool


@dataclass(frozen=True)
class DeliveryTarget:
    doc_id: str
    doc_title: str
    recipient: str | None

    @property
    def doc_url(self) -> str:
        return f"https://docs.google.com/document/d/{self.doc_id}/edit"


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def audit(
    conn: sqlite3.Connection,
    item_type: str,
    item_id: str,
    event: str,
    status: str,
    action_id: int | None = None,
) -> None:
    """Record a decision or a run: item, action, status and time, never content."""
    conn.execute(
        "INSERT INTO audit_log (item_type, item_id, action_id, event, status, at) VALUES (?, ?, ?, ?, ?, ?)",
        (item_type, item_id, action_id, event, status, now()),
    )


def content_status(conn: sqlite3.Connection, item_type: str, item_id: str) -> str:
    """The latest decision on an item, or pending when nobody has decided yet."""
    row = conn.execute(
        "SELECT decision FROM decisions WHERE item_type = ? AND item_id = ? ORDER BY id DESC LIMIT 1",
        (item_type, item_id),
    ).fetchone()
    return row[0] if row else PENDING


def record_decision(
    conn: sqlite3.Connection, item_type: str, item_id: str, decision: str, reason: str | None = None
) -> None:
    if content_status(conn, item_type, item_id) != PENDING:
        raise DecisionRefused(f"{item_type} {item_id} is already decided")  # EdgeCase APR-09
    conn.execute(
        "INSERT INTO decisions (item_type, item_id, decision, reason, at) VALUES (?, ?, ?, ?, ?)",
        (item_type, item_id, decision, reason, now()),
    )
    audit(conn, item_type, item_id, "decision", decision)


def pulse_actions(pulse: PulseForApproval, target: DeliveryTarget) -> list[tuple[str, str, dict, dict]]:
    """(kind, title, target, payload) for each action an approved pulse creates."""
    week = pulse.iso_week
    actions = [
        (
            APPEND_DOC,
            f"Append weekly pulse {week} to Google Doc",
            {"tool": "gdocs_append_text", "doc_title": target.doc_title, "doc_id": target.doc_id},
            {"doc_id": target.doc_id, "body": f"{pulse.title}\n\n{pulse.body}"},
        )
    ]
    if target.recipient:  # EdgeCase APR-11: no recipient, no draft action
        subject = f"Groww review pulse: {week}"
        actions.append(
            (
                CREATE_DRAFT,
                f"Create Gmail draft of weekly pulse {week}",
                {"tool": "gmail_create_draft", "recipient": target.recipient, "subject": subject},
                {
                    "recipient": target.recipient,
                    "subject": subject,
                    "text": f"{pulse.body}\n\nThe running Doc: {target.doc_url}",
                },
            )
        )
    return actions


def approve_pulse(conn: sqlite3.Connection, pulse: PulseForApproval, target: DeliveryTarget) -> list[int]:
    """Approve the pulse's content and create its external actions as pending. No MCP call."""
    if not pulse.passed:
        raise DecisionRefused("a pulse that failed validation cannot be approved")
    with conn:
        record_decision(conn, "pulse", pulse.pulse_id, APPROVED)
        for kind, title, where, payload in pulse_actions(pulse, target):
            conn.execute(
                "INSERT OR IGNORE INTO actions (item_type, item_id, kind, title, target, payload, status, "
                "created_at) VALUES ('pulse', ?, ?, ?, ?, ?, ?, ?)",  # UNIQUE: created once (APR-05)
                (pulse.pulse_id, kind, title, json.dumps(where), json.dumps(payload), PENDING, now()),
            )
        rows = conn.execute(
            "SELECT id FROM actions WHERE item_type = 'pulse' AND item_id = ? ORDER BY id", (pulse.pulse_id,)
        ).fetchall()
    return [row[0] for row in rows]


def reject_item(conn: sqlite3.Connection, item_type: str, item_id: str, reason: str | None = None) -> None:
    with conn:
        record_decision(conn, item_type, item_id, REJECTED, reason)


def supersede_older_pulses(conn: sqlite3.Connection, iso_week: str, latest_pulse_id: str) -> int:
    """A regenerated pulse makes the older pulse's pending actions superseded (EdgeCase WKL-09)."""
    with conn:
        rows = conn.execute(
            "SELECT id, item_id FROM actions WHERE item_type = 'pulse' AND item_id LIKE ? AND item_id != ? "
            "AND status = ?",
            (f"{iso_week}-%", latest_pulse_id, PENDING),
        ).fetchall()
        for action_id, item_id in rows:
            conn.execute("UPDATE actions SET status = ? WHERE id = ?", (SUPERSEDED, action_id))
            audit(conn, "pulse", item_id, "superseded", SUPERSEDED, action_id)
    return len(rows)


def decide_action(conn: sqlite3.Connection, action_id: int, approve: bool) -> str:
    """Approve or reject one pending action. Approving does not run it."""
    status = APPROVED if approve else REJECTED
    with conn:
        changed = conn.execute(
            "UPDATE actions SET status = ?, decided_at = ? WHERE id = ? AND status = ?",
            (status, now(), action_id, PENDING),
        ).rowcount
        if not changed:
            raise DecisionRefused(f"action {action_id} is not pending")
        item_type, item_id = conn.execute(
            "SELECT item_type, item_id FROM actions WHERE id = ?", (action_id,)
        ).fetchone()
        audit(conn, item_type, item_id, "action decision", status, action_id)
    return status


def resolve_unknown(conn: sqlite3.Connection, action_id: int, happened: bool) -> str:
    """After a human checked Google: mark an outcome-unknown action done, or release it for retry."""
    status = DONE if happened else FAILED
    with conn:
        changed = conn.execute(
            "UPDATE actions SET status = ?, error = ? WHERE id = ? AND status = ?",
            (status, None if happened else "released for retry after a human check", action_id, UNKNOWN),
        ).rowcount
        if not changed:
            raise DecisionRefused(f"action {action_id} is not waiting for a check")
        item_type, item_id = conn.execute(
            "SELECT item_type, item_id FROM actions WHERE id = ?", (action_id,)
        ).fetchone()
        audit(conn, item_type, item_id, "human check", status, action_id)
    return status


def list_actions(conn: sqlite3.Connection, statuses: tuple[str, ...]) -> list[dict]:
    marks = ", ".join("?" for _ in statuses)
    rows = conn.execute(
        f"SELECT id, item_type, item_id, kind, title, target, payload, status, result, error, created_at, "
        f"ran_at FROM actions WHERE status IN ({marks}) ORDER BY id DESC",
        statuses,
    ).fetchall()
    names = (
        "id",
        "item_type",
        "item_id",
        "kind",
        "title",
        "target",
        "payload",
        "status",
        "result",
        "error",
        "created_at",
        "ran_at",
    )
    actions = [dict(zip(names, row, strict=True)) for row in rows]
    for action in actions:
        action["target"] = json.loads(action["target"])
        action["payload"] = json.loads(action["payload"])
        action["result"] = json.loads(action["result"]) if action["result"] else None
    return actions
