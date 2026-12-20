"""The approval gate: state-diff tests on app.db with the in-process MCP stub (Implementation tasks
1.10 and 1.11; Evaluation required check 2 and E25; EdgeCase APR-01 to APR-12, WKL-09)."""

import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import stub_mcp
from conftest import stub_factory

from approvals.executor import NotSynced, run_action
from approvals.model import (
    DecisionRefused,
    DeliveryTarget,
    PulseForApproval,
    approve_pulse,
    content_status,
    decide_action,
    reject_item,
    resolve_unknown,
    supersede_older_pulses,
)
from pulse.deliver.mcp_client import load_mcp_config
from store.files import DbFile, Program, connect
from store.migrations import migrate

CONFIG = Path(__file__).parent / "fixtures" / "mcp_capstone_stub.yaml"
TARGET = DeliveryTarget(doc_id="doc0", doc_title="Groww review pulse", recipient="me@example.com")
PULSE = PulseForApproval("2026-W51-20261221T023000", "2026-W51", "Groww Review Pulse", "Body text.", True)


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    stub_mcp.STATE.reset()
    stub_mcp.STATE.docs["doc0"] = "Groww review pulse"
    connection = connect(tmp_path, DbFile.APP, Program.APP)
    migrate(connection, DbFile.APP, Program.APP)
    return connection


@pytest.fixture
def factory():  # noqa: ANN201 - a gateway factory
    return stub_factory(load_mcp_config(CONFIG))


def snapshot(conn: sqlite3.Connection) -> dict[str, set[tuple]]:
    tables = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name != 'sqlite_sequence'"
        )
    ]
    return {table: set(conn.execute(f"SELECT * FROM {table}").fetchall()) for table in tables}  # noqa: S608


def diff(before: dict[str, set[tuple]], after: dict[str, set[tuple]]) -> dict[str, tuple[int, int]]:
    """Per table: (rows removed, rows added). Tables with no change are left out."""
    changes = {}
    for table in after:
        removed, added = before.get(table, set()) - after[table], after[table] - before.get(table, set())
        if removed or added:
            changes[table] = (len(removed), len(added))
    return changes


def status(conn: sqlite3.Connection, action_id: int) -> str:
    return conn.execute("SELECT status FROM actions WHERE id = ?", (action_id,)).fetchone()[0]


def mcp_calls() -> list[str]:
    return [tool for tool, _ in stub_mcp.STATE.calls]


def test_approving_a_pulse_creates_two_pending_actions_and_calls_nothing(
    conn: sqlite3.Connection,
) -> None:  # 2.4
    before = snapshot(conn)
    doc, draft = approve_pulse(conn, PULSE, TARGET)
    assert diff(before, snapshot(conn)) == {"decisions": (0, 1), "actions": (0, 2), "audit_log": (0, 1)}
    assert (status(conn, doc), status(conn, draft)) == ("pending", "pending")
    assert content_status(conn, "pulse", PULSE.pulse_id) == "approved" and mcp_calls() == []


def test_approving_one_action_runs_only_that_action_once(conn: sqlite3.Connection, factory) -> None:  # 2.2
    doc, draft = approve_pulse(conn, PULSE, TARGET)
    decide_action(conn, doc, approve=True)
    before = snapshot(conn)
    assert run_action(conn, doc, factory) == "done"
    assert mcp_calls() == ["gdocs_append_text"] and status(conn, draft) == "pending"
    assert diff(before, snapshot(conn)) == {"actions": (1, 1), "audit_log": (0, 1)}
    result = conn.execute("SELECT result FROM actions WHERE id = ?", (doc,)).fetchone()[0]
    assert '"resource_id": "doc0"' in result


def test_the_same_action_never_runs_twice(conn: sqlite3.Connection, factory) -> None:  # 2.7, APR-01
    doc, _ = approve_pulse(conn, PULSE, TARGET)
    decide_action(conn, doc, approve=True)
    run_action(conn, doc, factory)
    before = snapshot(conn)
    assert run_action(conn, doc, factory) == "done"
    assert mcp_calls() == ["gdocs_append_text"] and diff(before, snapshot(conn)) == {}


def test_a_pending_or_rejected_action_cannot_run(conn: sqlite3.Connection, factory) -> None:  # 2.8
    doc, draft = approve_pulse(conn, PULSE, TARGET)
    assert run_action(conn, doc, factory) == "pending"
    before = snapshot(conn)
    decide_action(conn, draft, approve=False)
    assert diff(before, snapshot(conn)) == {"actions": (1, 1), "audit_log": (0, 1)}
    assert run_action(conn, draft, factory) == "rejected" and mcp_calls() == []


def test_a_draft_action_creates_a_draft_and_sends_nothing(conn: sqlite3.Connection, factory) -> None:
    _, draft = approve_pulse(conn, PULSE, TARGET)
    decide_action(conn, draft, approve=True)
    assert run_action(conn, draft, factory) == "done"
    assert mcp_calls() == ["create_gmail_draft"] and len(stub_mcp.STATE.drafts) == 1
    sent = stub_mcp.STATE.calls[0][1]
    assert sent["recipient"] == "me@example.com" and "docs.google.com/document/d/doc0" in sent["body"]


def test_a_regenerated_pulse_supersedes_the_old_pending_actions(
    conn: sqlite3.Connection, factory
) -> None:  # 2.6
    doc, draft = approve_pulse(conn, PULSE, TARGET)
    decide_action(conn, doc, approve=True)
    assert supersede_older_pulses(conn, "2026-W51", "2026-W51-20261221T090000") == 1
    assert status(conn, draft) == "superseded" and status(conn, doc) == "approved"
    with pytest.raises(DecisionRefused):
        decide_action(conn, draft, approve=True)
    assert run_action(conn, draft, factory) == "superseded" and mcp_calls() == []


def test_a_definite_failure_can_be_retried_without_a_new_approval(conn: sqlite3.Connection, factory) -> None:
    doc, _ = approve_pulse(conn, PULSE, TARGET)
    decide_action(conn, doc, approve=True)
    stub_mcp.STATE.fail_next = {"gdocs_append_text"}
    assert run_action(conn, doc, factory) == "failed"  # APR-04
    assert "invalid_grant" in conn.execute("SELECT error FROM actions WHERE id = ?", (doc,)).fetchone()[0]
    assert run_action(conn, doc, factory) == "done" and mcp_calls() == ["gdocs_append_text"] * 2


def test_a_timeout_is_outcome_unknown_and_waits_for_a_human(
    conn: sqlite3.Connection,
) -> None:  # APR-02, APR-03
    @asynccontextmanager
    async def slow() -> AsyncIterator[None]:
        raise TimeoutError("read timed out")
        yield

    doc, _ = approve_pulse(conn, PULSE, TARGET)
    decide_action(conn, doc, approve=True)
    assert run_action(conn, doc, slow) == "unknown"
    assert run_action(conn, doc, slow) == "unknown"  # never retried automatically
    assert resolve_unknown(conn, doc, happened=True) == "done"
    with pytest.raises(DecisionRefused):
        resolve_unknown(conn, doc, happened=False)


def test_nothing_runs_while_app_db_is_unsynced(conn: sqlite3.Connection, factory) -> None:  # APR-12
    doc, _ = approve_pulse(conn, PULSE, TARGET)
    decide_action(conn, doc, approve=True)
    before = snapshot(conn)
    with pytest.raises(NotSynced):
        run_action(conn, doc, factory, unsynced=True)
    assert diff(before, snapshot(conn)) == {} and mcp_calls() == []


def test_no_recipient_means_no_draft_action(conn: sqlite3.Connection) -> None:  # APR-11
    ids = approve_pulse(conn, PULSE, DeliveryTarget("doc0", "Doc", None))
    kinds = [row[0] for row in conn.execute("SELECT kind FROM actions")]
    assert len(ids) == 1 and kinds == ["append_doc"]


def test_a_failed_pulse_cannot_be_approved_and_a_decision_is_final(conn: sqlite3.Connection) -> None:
    with pytest.raises(DecisionRefused, match="failed validation"):
        approve_pulse(conn, PulseForApproval("2026-W51-x", "2026-W51", "T", "B", False), TARGET)
    reject_item(conn, "pulse", PULSE.pulse_id)
    with pytest.raises(DecisionRefused, match="already decided"):  # APR-09
        approve_pulse(conn, PULSE, TARGET)
    assert conn.execute("SELECT COUNT(*) FROM actions").fetchone()[0] == 0


def test_rejecting_one_item_changes_nothing_else(conn: sqlite3.Connection) -> None:  # APR-10
    approve_pulse(conn, PULSE, TARGET)
    before = snapshot(conn)
    reject_item(conn, "pulse", "2026-W50-other")
    assert diff(before, snapshot(conn)) == {"decisions": (0, 1), "audit_log": (0, 1)}
