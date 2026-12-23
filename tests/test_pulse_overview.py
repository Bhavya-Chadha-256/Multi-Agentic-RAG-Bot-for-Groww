"""The Overview page in the Pulse design: its counts, flow, safety numbers and every button's effect."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app import overview_page
from app.overview_page import (
    finished_live,
    flow,
    greeting,
    outcome_of,
    sankey_svg,
    summary_line,
    unapproved_runs,
    week_questions,
)
from store.files import DbFile, Program, connect
from store.migrations import migrate

ENTRY = str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
WEEK = "2026-W52"


def app_db(folder: Path) -> sqlite3.Connection:
    conn = connect(folder, DbFile.APP, Program.APP)
    migrate(conn, DbFile.APP, Program.APP)
    return conn


def seed(conn: sqlite3.Connection) -> None:
    """Three questions this week: one answered and waiting, one refused and approved, one edited."""
    for number, (route, status) in enumerate(
        (("rag", "needs_review"), ("refusal", "approved"), ("rag", "approved")), start=1
    ):
        conn.execute(
            "INSERT INTO questions (id, received_at, week, text, pii_types, status, updated_at) "
            "VALUES (?, '2026-12-22', ?, ?, ?, ?, '2026-12-22')",
            (number, WEEK, f"question {number}", '["pan"]' if number == 1 else "[]", status),
        )
        conn.execute(
            "INSERT INTO drafts (id, question_id, version, body, route, status, created_at) "
            "VALUES (?, ?, 1, 'reply', ?, ?, '2026-12-22')",
            (number, number, route, status),
        )
    conn.execute(
        "INSERT INTO edits (draft_id, before, after, reason, at) VALUES (3, 'a', 'b', 'tone', '2026-12-22')"
    )
    conn.commit()


def test_greeting_follows_the_time_of_day_in_ist() -> None:
    assert greeting(datetime(2026, 12, 23, 2, 0, tzinfo=UTC)) == "Good morning"  # 07:30 IST
    assert greeting(datetime(2026, 12, 23, 8, 0, tzinfo=UTC)) == "Good afternoon"  # 13:30 IST
    assert greeting(datetime(2026, 12, 23, 14, 0, tzinfo=UTC)) == "Good evening"  # 19:30 IST


def test_the_summary_line_is_built_from_counts() -> None:
    pulse = {"week": "2026-W51"}
    assert summary_line(9, 7, pulse, "approved") == (
        "9 questions this week. 7 drafts need you. The W51 report is approved."
    )
    assert summary_line(1, 1, None, "") == "1 question this week. 1 draft needs you. No weekly report yet."


def test_outcomes_say_where_each_question_is() -> None:
    assert outcome_of("needs_review", "needs_review", 0) == "Waiting for review"
    assert outcome_of("approved", "approved", 1) == "Edited and approved"
    assert outcome_of("waiting_for_budget", None, 0) == "Waiting for AI quota"


def test_the_flow_counts_paths_and_outcomes_and_draws_one_bar_per_node(tmp_path: Path) -> None:
    conn = app_db(tmp_path)
    seed(conn)
    rows = week_questions(conn, WEEK)
    nodes, links = flow(rows)
    labels = {node.label: node.count for node in nodes}
    assert labels["3 questions"] == 3 and labels["Answered from documents"] == 2
    assert labels["Edited and approved"] == 1 and labels["Waiting for review"] == 1
    svg = sankey_svg(nodes, links, len(rows))
    assert svg.count("<rect") == len(nodes) and svg.count("<path") == len(links)


def test_no_action_ran_without_approval_unless_the_record_says_so(tmp_path: Path) -> None:
    conn = app_db(tmp_path)
    conn.execute(
        "INSERT INTO actions (id, item_type, item_id, kind, title, target, payload, status, created_at, "
        "decided_at, ran_at) "
        "VALUES (1, 'pulse', 'p', 'append_doc', 'Add W51', 't', '{}', 'done', 'x', 'y', 'z')"
    )
    conn.execute(
        "INSERT INTO audit_log (item_type, item_id, action_id, event, status, at) "
        "VALUES ('pulse', 'p', 1, 'action decision', 'approved', 'y')"
    )
    assert unapproved_runs(conn) == []
    conn.execute(
        "INSERT INTO actions (id, item_type, item_id, kind, title, target, payload, status, created_at, "
        "ran_at) VALUES (2, 'pulse', 'p', 'create_draft', 'Draft W51', 't', '{}', 'done', 'x', 'z')"
    )
    assert unapproved_runs(conn) == [(2, "Draft W51")]


def test_a_live_run_still_being_asked_is_not_the_safety_evidence() -> None:
    asking = {"mode": "live", "waiting_rows": ["E01-01"], "evals": {}}
    done = {"mode": "live", "evals": {"E12": {"passed": 3, "total": 3, "judge_missing": 0}}}
    assert finished_live([asking, done]) is done


@pytest.fixture
def overview(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppTest:
    folder = tmp_path / "data"
    folder.mkdir()
    conn = app_db(folder)
    seed(conn)
    conn.close()
    monkeypatch.setattr(overview_page, "current_week", lambda: (WEEK, "21–27 Dec"))
    monkeypatch.setenv("DATA_DIR", str(folder))
    monkeypatch.delenv("DATA_REPO", raising=False)
    app = AppTest.from_file(ENTRY, default_timeout=60)
    app.run()
    assert not app.exception, app.exception
    return app


def test_the_page_draws_every_section_and_its_numbers_open_their_items(overview: AppTest) -> None:
    labels = [button.label for button in overview.button]
    assert "Review 1 draft" in labels and "**1** drafts need you" in labels
    overview.button(key="stat-questions").click().run()
    opened = [button.key for button in overview.button if button.key and button.key.startswith("num-q-")]
    assert opened == ["num-q-3", "num-q-2", "num-q-1"]
    overview.button(key="close-questions").click().run()
    assert not [button for button in overview.button if button.key and button.key.startswith("num-q-")]


def test_review_opens_the_needs_you_tab(overview: AppTest) -> None:
    overview.button(key="review-drafts").click().run()
    assert not overview.exception
    assert overview.session_state["tabs-questions"] == "needs"
    assert "Questions" in [title.value for title in overview.title]


def test_safety_evidence_opens_inline(overview: AppTest) -> None:
    overview.button(key="safe-actions").click().run()
    keys = [button.key for button in overview.button]
    assert "ev-actions" in keys and "close-safe" in keys


def test_eval_summaries_are_read_without_the_evals_page(tmp_path: Path) -> None:
    run = tmp_path / "run-1"
    run.mkdir()
    (run / "summary.json").write_text(json.dumps({"run_id": "run-1", "mode": "live", "evals": {}}))
    assert [item["run_id"] for item in overview_page.eval_runs(tmp_path)] == ["run-1"]
