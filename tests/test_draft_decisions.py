"""Draft decisions and human edits (task 3.12; EdgeCase APR-07 to APR-09, PII-10, PII-11)."""

import sqlite3
from pathlib import Path

import pytest

from agents.edits import vet_edit
from approvals.drafts import Edit, approve_draft, draft_history, edit_and_approve, reject_draft
from approvals.model import DecisionRefused
from guard.reply import Supporting
from store.files import DbFile, Program, connect
from store.migrations import migrate

URL = "https://www.hdfcfund.com/mutual-funds/hdfc-mid-cap-fund/direct"
SOURCE = Supporting(URL, "Exit load of 1.00% if redeemed within 1 year from the date of allotment.")
BODY = f"The exit load is 1.00% within 1 year.\nSource: {URL}\nLast updated from sources: 2026-12-20"


def database(tmp_path: Path) -> sqlite3.Connection:
    conn = connect(tmp_path, DbFile.APP, Program.APP)
    migrate(conn, DbFile.APP, Program.APP)
    for question_id in (1, 2):
        conn.execute(
            "INSERT INTO questions (id, received_at, week, text, status, topic, updated_at) "
            "VALUES (?, '2026-12-21', '2026-W52', 'q', 'needs_review', 'exit_load', '2026-12-21')",
            (question_id,),
        )
        conn.execute(
            "INSERT INTO drafts (id, question_id, version, body, route, status, created_at) "
            "VALUES (?, ?, 1, ?, 'rag', 'needs_review', '2026-12-21')",
            (question_id, question_id, BODY),
        )
    return conn


def snapshot(conn: sqlite3.Connection) -> dict:
    return {
        "drafts": conn.execute("SELECT id, version, body, status FROM drafts ORDER BY id").fetchall(),
        "questions": conn.execute("SELECT id, status FROM questions ORDER BY id").fetchall(),
    }


def test_approving_changes_only_that_draft_and_its_question(tmp_path: Path) -> None:
    conn = database(tmp_path)
    before = snapshot(conn)
    approve_draft(conn, 1)
    after = snapshot(conn)
    assert after["drafts"][1] == before["drafts"][1] and after["questions"][1] == before["questions"][1]
    assert after["drafts"][0][3] == "approved" and after["questions"][0][1] == "approved"


def test_rejecting_changes_only_that_draft(tmp_path: Path) -> None:
    conn = database(tmp_path)
    before = snapshot(conn)
    reject_draft(conn, 2, "Wrong fact")
    after = snapshot(conn)
    assert after["drafts"][0] == before["drafts"][0]
    assert after["drafts"][1][3] == "rejected"


def test_editing_makes_a_new_version_and_keeps_the_history(tmp_path: Path) -> None:
    conn = database(tmp_path)
    before = snapshot(conn)
    new_body = BODY.replace("The exit load", "An exit load")
    new_id = edit_and_approve(conn, 1, Edit(new_body, "Tone or wording"))
    history = draft_history(conn, 1)
    assert [(row["version"], row["status"]) for row in history] == [(1, "edited"), (2, "approved")]
    assert history[0]["reason"] == "Tone or wording" and history[1]["body"] == new_body
    assert snapshot(conn)["drafts"][1] == before["drafts"][1]
    assert conn.execute("SELECT COUNT(*) FROM edits").fetchone()[0] == 1 and new_id > 2


def test_apr_07_an_approved_reply_is_final(tmp_path: Path) -> None:
    conn = database(tmp_path)
    approve_draft(conn, 1)
    with pytest.raises(DecisionRefused):
        edit_and_approve(conn, 1, Edit(BODY, "Other"))


def test_apr_09_the_second_decision_is_told_already_decided(tmp_path: Path) -> None:
    conn = database(tmp_path)
    approve_draft(conn, 1)
    with pytest.raises(DecisionRefused, match="already decided"):
        reject_draft(conn, 1)


@pytest.mark.parametrize(
    "case",
    [
        ("One. Two. Three. Four sentences now.", "sentences"),
        ("The exit load is 1.00% within 1 year.\nSource: https://example.com/x", "not on an official domain"),
        ("You should invest; the exit load is 1.00%.", "Advice wording"),
        ("The exit load is 2.00% within 1 year.", "not in the source"),
        ("The exit load is 1.00% within 1 year.", "exactly one is needed"),
    ],
)
def test_apr_08_a_human_edit_that_breaks_a_rule_is_blocked(case: tuple[str, str]) -> None:
    text, problem = case
    body = text if "Source:" in text or "exactly one" in problem else f"{text}\nSource: {URL}"
    check = vet_edit(body, "Other", "rag", [SOURCE])
    assert not check.ok and any(problem in item for item in check.problems)


def test_pii_10_and_pii_11_personal_data_in_an_edit_or_reason_blocks_until_accepted() -> None:
    check = vet_edit(
        BODY.replace("1 year.", "1 year. Call 9870123456."), "Asked by ABCDE1234F", "rag", [SOURCE]
    )
    assert check.redacted and not check.ok
    assert "[phone]" in check.body and "[pan]" in check.reason
    accepted = vet_edit(check.body, check.reason, "rag", [SOURCE])
    assert not accepted.redacted


def test_a_clean_edit_passes() -> None:
    assert vet_edit(BODY, "Tone or wording", "rag", [SOURCE]).ok
