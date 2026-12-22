"""The Needs you view: account questions waiting for the support person's own reply (RTE-16)."""

import sqlite3
from pathlib import Path

from agents.queue import Filters, count_needs_you, list_questions
from store.files import DbFile, Program, connect
from store.migrations import migrate


def database(tmp_path: Path) -> sqlite3.Connection:
    conn = connect(tmp_path, DbFile.APP, Program.APP)
    migrate(conn, DbFile.APP, Program.APP)
    for question_id, route, status in ((1, "handover", "needs_review"), (2, "rag", "needs_review"),
                                       (3, "handover", "approved")):  # fmt: skip
        conn.execute(
            "INSERT INTO questions (id, received_at, week, text, status, updated_at) "
            "VALUES (?, '2026-12-22', '2026-W52', 'q', 'needs_review', '2026-12-22')",
            (question_id,),
        )
        conn.execute(
            "INSERT INTO drafts (question_id, version, body, route, status, created_at) "
            "VALUES (?, 1, 'b', ?, ?, '2026-12-22')",
            (question_id, route, status),
        )
    return conn


def test_only_unanswered_account_questions_need_you(tmp_path: Path) -> None:
    conn = database(tmp_path)
    assert count_needs_you(conn) == 1
    assert [row["id"] for row in list_questions(conn, Filters(needs_you=True))] == [1]
    assert len(list_questions(conn, Filters())) == 3
