"""The only code that calls MCP (rule 2; Architecture section 8; Implementation task 1.11).

`run_action` takes an action ID and nothing else from the caller. It:
1. claims the action with one conditional update (approved, or failed for a retry -> running),
   so two clicks can never run it twice;
2. makes exactly one MCP call with the stored payload;
3. stores the result, or the error, or `unknown` when the call timed out, and writes the audit row.
An action is never retried automatically. It refuses to run while app.db has unsynced changes.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Any

from approvals.model import APPROVED, DONE, FAILED, RUNNING, UNKNOWN, audit, now
from pulse.deliver.mcp_client import ToolCallFailed, WorkspaceGateway, run_with_gateway

GatewayFactory = Callable[[], AbstractAsyncContextManager[WorkspaceGateway]]
TIMEOUT_WORDS = ("timeout", "timed out", "readtimeout", "cancelled")


class NotSynced(Exception):
    """app.db has changes the data repo does not have yet (EdgeCase APR-12)."""


def looks_like_timeout(error: Exception) -> bool:
    """A timeout means the write may have happened (EdgeCase APR-03)."""
    text = f"{type(error).__name__} {error}".lower()
    cause = error.__cause__
    while cause is not None:
        text += f" {type(cause).__name__} {cause}".lower()
        cause = cause.__cause__
    return any(word in text for word in TIMEOUT_WORDS)


def claim(conn: sqlite3.Connection, action_id: int) -> dict | None:
    with conn:
        changed = conn.execute(
            "UPDATE actions SET status = ? WHERE id = ? AND status IN (?, ?)",
            (RUNNING, action_id, APPROVED, FAILED),
        ).rowcount
    if not changed:
        return None
    row = conn.execute(
        "SELECT item_type, item_id, kind, payload FROM actions WHERE id = ?", (action_id,)
    ).fetchone()
    return {"item_type": row[0], "item_id": row[1], "kind": row[2], "payload": json.loads(row[3])}


def finish(
    conn: sqlite3.Connection,
    action_id: int,
    action: dict,
    status: str,
    *,
    result: dict | None = None,
    error: str | None = None,
) -> str:
    with conn:
        conn.execute(
            "UPDATE actions SET status = ?, result = ?, error = ?, ran_at = ? WHERE id = ?",
            (status, json.dumps(result) if result else None, error, now(), action_id),
        )
        audit(conn, action["item_type"], action["item_id"], "run", status, action_id)
    return status


def run_action(
    conn: sqlite3.Connection, action_id: int, gateway_factory: GatewayFactory, *, unsynced: bool = False
) -> str:
    """Run one approved action once. Returns its status afterwards."""
    if unsynced:
        raise NotSynced("Some changes are not saved to the data repo yet; try again once they are.")
    action = claim(conn, action_id)
    if action is None:
        row = conn.execute("SELECT status FROM actions WHERE id = ?", (action_id,)).fetchone()
        return row[0] if row else "missing"
    fields: dict[str, Any] = {name: str(value) for name, value in action["payload"].items()}

    async def call(gateway: WorkspaceGateway) -> Any:
        return await gateway.call(action["kind"], **fields)

    try:
        outcome = run_with_gateway(gateway_factory, call)
    except ToolCallFailed as error:
        status = UNKNOWN if looks_like_timeout(error) else FAILED
        return finish(conn, action_id, action, status, error=str(error)[:500])
    return finish(
        conn, action_id, action, DONE, result={"resource_id": outcome.resource_id, "url": outcome.url}
    )
