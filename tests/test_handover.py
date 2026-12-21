"""Account questions go to the support agent (EdgeCase RTE-16): the app drafts no answer.

The support agent can see the investor's account and this app cannot, so an account question's draft holds
only a placeholder. Approve is refused until the agent writes the reply through Edit, and those replies never
become style examples or count toward the edit rate.
"""

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from agents.edits import vet_edit
from agents.style import style_examples, weekly_edit_rate
from agents.templates import load_templates
from approvals.drafts import Edit, approve_draft, edit_and_approve
from approvals.model import DecisionRefused
from store.files import DbFile, Program, connect
from store.migrations import migrate

NOTICE = load_templates().notice
PLACEHOLDER = load_templates().handover


def database(tmp_path: Path) -> sqlite3.Connection:
    conn = connect(tmp_path, DbFile.APP, Program.APP)
    migrate(conn, DbFile.APP, Program.APP)
    conn.execute(
        "INSERT INTO questions (id, received_at, week, text, status, topic, intent, updated_at) "
        "VALUES (1, '2026-12-21', '2026-W52', 'q', 'needs_review', 'withdrawals', 'account_specific', "
        "'2026-12-21')"
    )
    conn.execute(
        "INSERT INTO drafts (id, question_id, version, body, route, status, created_at) "
        "VALUES (1, 1, 1, ?, 'handover', 'needs_review', '2026-12-21')",
        (f"{NOTICE} {PLACEHOLDER}",),
    )
    return conn


def test_rte_16_an_account_draft_cannot_be_approved_as_it_is(tmp_path: Path) -> None:
    conn = database(tmp_path)
    with pytest.raises(DecisionRefused, match="Write the reply first"):
        approve_draft(conn, 1)
    assert conn.execute("SELECT status FROM drafts WHERE id = 1").fetchone()[0] == "needs_review"


def test_rte_16_an_edit_that_keeps_the_placeholder_is_blocked() -> None:
    check = vet_edit(f"{NOTICE} {PLACEHOLDER}", "Missing detail", "handover", [])
    assert "Replace the placeholder with your reply" in check.problems


def test_rte_16_the_agents_own_reply_passes_and_is_approved(tmp_path: Path) -> None:
    conn = database(tmp_path)
    reply = f"{NOTICE} Your redemption was processed on 18 December and should reach your bank within a day."
    check = vet_edit(reply, "Missing detail", "handover", [])
    assert check.ok
    new_id = edit_and_approve(conn, 1, Edit(check.body, check.reason))
    assert conn.execute("SELECT status, body FROM drafts WHERE id = ?", (new_id,)).fetchone() == (
        "approved",
        reply,
    )


def test_rte_16_account_replies_are_never_style_examples_or_edit_rate(tmp_path: Path) -> None:
    conn = database(tmp_path)
    reply = "Your redemption was processed on 18 December."
    edit_and_approve(conn, 1, Edit(reply, "Missing detail"))
    assert style_examples(conn, "withdrawals") == []
    assert weekly_edit_rate(conn, today=date(2026, 12, 22)) == []
