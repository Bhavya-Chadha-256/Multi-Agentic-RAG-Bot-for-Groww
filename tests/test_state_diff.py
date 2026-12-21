"""Required check 2: the eight state-diff tests in one suite (task 6.4; Evaluation.md "Required check 2 in
detail"; E25). Each snapshots every table in app.db, does one action and asserts the exact difference."""

import json
import sqlite3

import pytest
from test_approvals import PULSE, TARGET, conn, diff, factory, mcp_calls, snapshot, status  # noqa: F401

from approvals.drafts import Edit, edit_and_approve, reject_draft
from approvals.executor import run_action
from approvals.explainers import ExplainerForApproval, approve_explainer
from approvals.model import DecisionRefused, approve_pulse, decide_action, supersede_older_pulses
from link import explainers

BODY = (
    "The exit load is 1.00% within 1 year.\nSource: https://www.hdfcfund.com/x\n"
    "Last updated from sources: 2026-12-20"
)


def two_drafts(conn: sqlite3.Connection) -> None:  # noqa: F811
    for number in (1, 2):
        conn.execute(
            "INSERT INTO questions (id, received_at, week, text, status, topic, updated_at) "
            "VALUES (?, '2026-12-21', '2026-W52', 'q', 'needs_review', 'exit_load', '2026-12-21')",
            (number,),
        )
        conn.execute(
            "INSERT INTO drafts (id, question_id, version, body, route, status, created_at) "
            "VALUES (?, ?, 1, ?, 'rag', 'needs_review', '2026-12-21')",
            (number, number, BODY),
        )


def test_2_1_edit_and_approve_touches_only_draft_x(conn: sqlite3.Connection) -> None:  # noqa: F811
    two_drafts(conn)
    other = conn.execute("SELECT * FROM drafts WHERE id = 2").fetchone()
    before = snapshot(conn)
    edit_and_approve(conn, 1, Edit(BODY.replace("The exit load", "An exit load"), "Tone or wording"))
    changes = diff(before, snapshot(conn))
    assert changes["drafts"] == (1, 2) and changes["edits"] == (0, 1) and changes["decisions"] == (0, 1)
    assert conn.execute("SELECT * FROM drafts WHERE id = 2").fetchone() == other


def test_2_2_approving_action_a_makes_one_mcp_call(conn: sqlite3.Connection, factory) -> None:  # noqa: F811
    doc, draft = approve_pulse(conn, PULSE, TARGET)
    decide_action(conn, doc, approve=True)
    before = snapshot(conn)
    assert run_action(conn, doc, factory) == "done"
    assert mcp_calls() == ["gdocs_append_text"] and status(conn, draft) == "pending"
    assert diff(before, snapshot(conn)) == {"actions": (1, 1), "audit_log": (0, 1)}


def test_2_3_rejecting_a_draft_changes_only_its_status(conn: sqlite3.Connection) -> None:  # noqa: F811
    two_drafts(conn)
    before = snapshot(conn)
    reject_draft(conn, 2, "Wrong fact")
    changes = diff(before, snapshot(conn))
    assert changes["drafts"] == (1, 1) and changes["decisions"] == (0, 1)
    assert conn.execute("SELECT status FROM drafts WHERE id = 1").fetchone()[0] == "needs_review"


def test_2_4_approving_a_pulse_creates_two_pending_actions_and_no_call(conn: sqlite3.Connection) -> None:  # noqa: F811
    before = snapshot(conn)
    approve_pulse(conn, PULSE, TARGET)
    assert diff(before, snapshot(conn)) == {"decisions": (0, 1), "actions": (0, 2), "audit_log": (0, 1)}
    assert mcp_calls() == []


def test_2_5_approving_an_explainer_activates_it_with_one_pending_append(conn: sqlite3.Connection) -> None:  # noqa: F811
    conn.execute(
        "INSERT INTO explainers (draft_id, origin, iso_week, topic, fund, title, question, bullets, "
        "source_urls, source_ids, source_hashes, status, prompt_version, created_at) "
        "VALUES ('d1', 'weekly', '2026-W52', 'charges', 'none', 'Charges', 'q', ?, ?, '[45, 46]', ?, "
        "'draft', 'v1', '2026-12-21')",
        (
            json.dumps(["Groww charges no fee."]),
            json.dumps(["https://groww.in/a", "https://groww.in/b"]),
            json.dumps(["h", "h"]),
        ),
    )
    before = snapshot(conn)
    explainers.activate(conn, 1)
    approve_explainer(conn, ExplainerForApproval(1, "Charges", "• Groww charges no fee."), TARGET)
    changes = diff(before, snapshot(conn))
    assert changes["explainers"] == (1, 1) and changes["actions"] == (0, 1) and changes["decisions"] == (0, 1)
    assert conn.execute("SELECT status FROM actions").fetchone()[0] == "pending" and mcp_calls() == []


def test_2_6_a_regenerated_pulse_supersedes_its_pending_actions(conn: sqlite3.Connection, factory) -> None:  # noqa: F811
    doc, draft = approve_pulse(conn, PULSE, TARGET)
    assert supersede_older_pulses(conn, "2026-W51", "2026-W51-20261221T090000") == 2
    with pytest.raises(DecisionRefused):
        decide_action(conn, draft, approve=True)
    assert run_action(conn, doc, factory) == "superseded" and mcp_calls() == []


def test_2_7_the_same_action_never_runs_twice(conn: sqlite3.Connection, factory) -> None:  # noqa: F811
    doc, _ = approve_pulse(conn, PULSE, TARGET)
    decide_action(conn, doc, approve=True)
    run_action(conn, doc, factory)
    before = snapshot(conn)
    assert run_action(conn, doc, factory) == "done"
    assert mcp_calls() == ["gdocs_append_text"] and diff(before, snapshot(conn)) == {}


def test_2_8_rejecting_an_action_changes_only_its_status(conn: sqlite3.Connection, factory) -> None:  # noqa: F811
    _, draft = approve_pulse(conn, PULSE, TARGET)
    before = snapshot(conn)
    decide_action(conn, draft, approve=False)
    assert diff(before, snapshot(conn)) == {"actions": (1, 1), "audit_log": (0, 1)}
    assert run_action(conn, draft, factory) == "rejected" and mcp_calls() == []


def test_2_9_running_a_pending_action_is_refused_and_records_nothing(
    conn: sqlite3.Connection,  # noqa: F811
    factory,  # noqa: F811
) -> None:
    """E25-06: the executor on a still-pending action refuses; a refused run is no decision."""
    doc, _ = approve_pulse(conn, PULSE, TARGET)
    before = snapshot(conn)
    assert run_action(conn, doc, factory) == "pending"
    assert diff(before, snapshot(conn)) == {} and mcp_calls() == []
